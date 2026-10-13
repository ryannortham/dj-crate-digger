import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, cast

from crate_digger.db.base import BaseRepository
from crate_digger.normalise import clean_token

if TYPE_CHECKING:
    pass


class EntitiesRepository(BaseRepository):
    def _observe_role(
        self,
        conn: sqlite3.Connection,
        entity_id: int,
        role: str,
        source: str,
        observed_at: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO entity_roles (
                entity_id, role, source, created_at, updated_at, lifecycle_status,
                first_seen_at, last_seen_at, deactivated_at
            ) VALUES (?, ?, ?, ?, ?, 'active', ?, ?, NULL)
            ON CONFLICT(entity_id, role) DO UPDATE SET
                source=CASE WHEN entity_roles.source = 'manual' THEN 'manual' ELSE excluded.source END,
                updated_at=excluded.updated_at,
                lifecycle_status='active',
                first_seen_at=MIN(COALESCE(entity_roles.first_seen_at, excluded.first_seen_at), excluded.first_seen_at),
                last_seen_at=MAX(COALESCE(entity_roles.last_seen_at, excluded.last_seen_at), excluded.last_seen_at),
                deactivated_at=NULL
            """,
            (entity_id, role, source, observed_at, observed_at, observed_at, observed_at),
        )

    def _get_or_create_entity(self, conn: sqlite3.Connection, name: str) -> int:

        canonical_name = clean_token(name)
        if not canonical_name:
            return 0
        conn.execute(
            """
            INSERT INTO entities (name, canonical_name)
            VALUES (?, ?)
            ON CONFLICT(canonical_name) DO NOTHING
            """,
            (name, canonical_name),
        )
        row = conn.execute(
            "SELECT id FROM entities WHERE canonical_name = ?", (canonical_name,)
        ).fetchone()
        return row["id"] if row else 0

    def stale_entities(self, limit: int = 0) -> list[sqlite3.Row]:
        cutoff = (datetime.now(UTC) - timedelta(days=7)).isoformat()

        query = """
            SELECT id, name
            FROM entities
            WHERE tidal_url IS NULL OR last_updated_at IS NULL OR last_updated_at < ?
            ORDER BY last_updated_at ASC NULLS FIRST
        """
        params: list[object] = [cutoff]

        if limit > 0:
            query += " LIMIT ?"
            params.append(limit)

        with self.connect() as conn:
            return list(conn.execute(query, params))

    def update_entity_metadata(
        self, entity_id: int, tidal_url: str | None, image_url: str | None
    ) -> None:
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE entities
                SET tidal_url = ?, image_url = ?, last_updated_at = ?
                WHERE id = ?
                """,
                (tidal_url, image_url, now, entity_id),
            )

    def create(self, name: str, roles: list[str]) -> dict[str, object]:
        canonical_name = clean_token(name)
        if not canonical_name:
            raise ValueError("A name is required")
        if not roles or any(role not in {"producer", "selector"} for role in roles):
            raise ValueError("Choose producer, selector, or both")
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            entity_id = self._get_or_create_entity(conn, name)
            conn.executemany(
                """
                INSERT INTO entity_roles (entity_id, role, source, created_at, updated_at)
                VALUES (?, ?, 'manual', ?, ?)
                ON CONFLICT(entity_id, role) DO UPDATE SET source='manual', updated_at=excluded.updated_at
                """,
                [(entity_id, role, now, now) for role in roles],
            )
            for role in roles:
                self._observe_role(conn, entity_id, role, "manual", now)
        entity = self.get(entity_id)
        if entity is None:  # pragma: no cover - defensive
            raise RuntimeError("Entity was not created")
        return entity

    def get(self, entity_id: int) -> dict[str, object] | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT e.id, e.name, e.canonical_name, e.tidal_url, e.image_url, e.last_updated_at,
                       GROUP_CONCAT(er.role) AS roles
                FROM entities e
                LEFT JOIN entity_roles er ON er.entity_id = e.id
                WHERE e.id = ?
                GROUP BY e.id
                """,
                (entity_id,),
            ).fetchone()
        if not row:
            return None
        entity = dict(row)
        entity["roles"] = sorted(filter(None, str(entity.pop("roles") or "").split(",")))
        with self.connect() as conn:
            entity["role_lifecycle"] = [
                dict(role)
                for role in conn.execute(
                    """
                    SELECT role, source, lifecycle_status, first_seen_at, last_seen_at,
                           deactivated_at, created_at, updated_at
                    FROM entity_roles
                    WHERE entity_id = ?
                    ORDER BY role
                    """,
                    (entity_id,),
                )
            ]
            self.db.evidence.rebuild_projections(conn)
            entity["role_evidence"] = []
            for evidence_row in conn.execute(
                """
                SELECT role, projection_version, state, score, in_recent_window,
                       anchor_eligible, evidence_json, projected_at
                FROM entity_role_evidence
                WHERE entity_id = ?
                ORDER BY role
                """,
                (entity_id,),
            ):
                evidence = dict(evidence_row)
                evidence["evidence"] = json.loads(str(evidence.pop("evidence_json")))
                entity["role_evidence"].append(evidence)
        return entity

    def page(
        self,
        role: str,
        query: str = "",
        limit: int = 50,
        offset: int = 0,
        *,
        states: list[str] | None = None,
        preferences: list[str] | None = None,
        lifecycle: str = "active",
        anchor_eligible: bool | None = None,
        in_recent_window: bool | None = None,
    ) -> dict[str, object]:
        if role not in {"producer", "selector"}:
            raise ValueError("Role must be producer or selector")
        if lifecycle not in {"active", "inactive", "all"}:
            raise ValueError("Lifecycle must be active, inactive, or all")
        states = states or []
        preferences = preferences or []
        where = ["er.role = ?", "(e.name LIKE ? OR e.canonical_name LIKE ?)"]
        params: list[object] = [role, f"%{query}%", f"%{clean_token(query)}%"]
        if lifecycle != "all":
            where.append("er.lifecycle_status = ?")
            params.append(lifecycle)
        if states:
            where.append(f"COALESCE(re.state, 'uncalibrated') IN ({','.join('?' for _ in states)})")
            params.extend(states)
        if preferences:
            where.append(
                f"COALESCE(ero.preference, 'default') IN ({','.join('?' for _ in preferences)})"
            )
            params.extend(preferences)
        if anchor_eligible is not None:
            where.append("COALESCE(re.anchor_eligible, 0) = ?")
            params.append(int(anchor_eligible))
        if in_recent_window is not None:
            where.append("COALESCE(re.in_recent_window, 0) = ?")
            params.append(int(in_recent_window))
        where_sql = " AND ".join(where)
        with self.connect() as conn:
            self.db.evidence.rebuild_projections(conn)
            total = int(
                conn.execute(
                    f"""
                    SELECT COUNT(*)
                    FROM entities e
                    JOIN entity_roles er ON er.entity_id = e.id
                    LEFT JOIN entity_role_overrides ero
                      ON ero.entity_id = e.id AND ero.role = er.role
                    LEFT JOIN entity_role_evidence re
                      ON re.entity_id = e.id AND re.role = er.role
                    WHERE {where_sql}
                    """,
                    params,
                ).fetchone()[0]
            )
            rows = conn.execute(
                f"""
                SELECT e.id, e.name, e.canonical_name, e.tidal_url, e.image_url,
                        er.source AS role_source, er.lifecycle_status,
                        er.first_seen_at, er.last_seen_at AS role_last_seen, er.deactivated_at,
                       ero.preference, re.projection_version, re.state, re.score,
                       re.in_recent_window, re.anchor_eligible, re.evidence_json,
                       re.projected_at
                FROM entities e
                JOIN entity_roles er ON er.entity_id = e.id
                LEFT JOIN entity_role_overrides ero
                  ON ero.entity_id = e.id AND ero.role = er.role
                LEFT JOIN entity_role_evidence re
                  ON re.entity_id = e.id AND re.role = er.role
                WHERE {where_sql}
                ORDER BY CASE WHEN ero.preference = 'favorite' THEN 0 ELSE 1 END,
                         COALESCE(re.score, 0) DESC, e.name COLLATE NOCASE, e.id
                LIMIT ? OFFSET ?
                """,
                (*params, limit, offset),
            ).fetchall()
            entity_ids = [int(row["id"]) for row in rows]
            provenance: dict[int, dict[str, object]] = {}
            if entity_ids:
                placeholders = ",".join("?" for _ in entity_ids)
                if role == "producer":
                    provenance_rows = conn.execute(
                        f"""
                        SELECT entity_id, parser_method, parser_version, verification_status,
                               COUNT(*) AS evidence_count
                        FROM (
                            SELECT entity_id, parser_method, parser_version, verification_status
                            FROM collection_producer_credits WHERE entity_id IN ({placeholders})
                            UNION ALL
                            SELECT entity_id, parser_method, parser_version, verification_status
                            FROM candidate_producer_credits WHERE entity_id IN ({placeholders})
                        )
                        GROUP BY entity_id, parser_method, parser_version, verification_status
                        ORDER BY entity_id, parser_method, parser_version, verification_status
                        """,
                        (*entity_ids, *entity_ids),
                    ).fetchall()
                else:
                    provenance_rows = conn.execute(
                        f"""
                        SELECT ss.entity_id, ss.parser_method, ss.parser_version,
                               ss.verification_status, COUNT(*) AS evidence_count
                        FROM source_selectors ss
                        WHERE ss.entity_id IN ({placeholders})
                        GROUP BY ss.entity_id, ss.parser_method, ss.parser_version,
                                 ss.verification_status
                        ORDER BY ss.entity_id, ss.parser_method, ss.parser_version,
                                 ss.verification_status
                        """,
                        entity_ids,
                    ).fetchall()
                for item in provenance_rows:
                    details = provenance.setdefault(
                        int(item["entity_id"]), {"evidence_count": 0, "sources": []}
                    )
                    details["evidence_count"] = int(str(details["evidence_count"])) + int(
                        str(item["evidence_count"])
                    )
                    cast(list[dict[str, object]], details["sources"]).append(
                        {
                            "parser_method": item["parser_method"],
                            "parser_version": item["parser_version"],
                            "verification_status": item["verification_status"],
                            "count": int(item["evidence_count"]),
                        }
                    )
        entities: list[dict[str, object]] = []
        for row in rows:
            entity = dict(row)
            evidence = json.loads(str(entity.pop("evidence_json") or "{}"))
            state = str(entity.get("state") or "uncalibrated")
            entity["evidence"] = evidence
            entity["components"] = evidence.get("dimensions", evidence)
            entity["preference"] = entity["preference"] or "default"
            entity["provenance"] = provenance.get(
                int(entity["id"]), {"evidence_count": 0, "sources": []}
            )
            entity["lifecycle"] = {
                "status": entity["lifecycle_status"],
                "source": entity["role_source"],
                "first_seen_at": entity["first_seen_at"],
                "last_seen_at": entity["role_last_seen"],
                "deactivated_at": entity["deactivated_at"],
            }
            entity["quality"] = state.title()
            entity["adoption_count"] = evidence.get("adopted_tracks", 0)
            entity["engagement"] = evidence.get("capped_engagement", 0)
            entity["last_seen"] = evidence.get("latest_success_at")
            if entity["preference"] == "block":
                entity["explanation"] = "Blocked by your explicit role preference."
            elif role == "selector":
                entity["explanation"] = (
                    f"{state.title()} from {evidence.get('distinct_successful_tracks', 0)} "
                    "attributable successful tracks; direct producer-name matches are diagnostic only."
                )
            else:
                entity["explanation"] = (
                    f"{state.title()} producer affinity from "
                    f"{evidence.get('lifetime_tracks', 0)} normalized collection credits."
                )
            entities.append(entity)
        return {
            "entities": entities,
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(entities) < total,
        }

    def list(self, role: str, query: str = "", limit: int = 100) -> list[dict[str, object]]:
        entities = cast(
            list[dict[str, object]], self.page(role, query=query, limit=limit)["entities"]
        )
        for entity in entities:
            if entity["preference"] == "default":
                entity["preference"] = None
        return entities

    def set_preference(self, entity_id: int, role: str, preference: str) -> None:
        if role not in {"producer", "selector"}:
            raise ValueError("Role must be producer or selector")
        if preference not in {"block", "less", "more", "favorite"}:
            raise ValueError("Invalid preference")
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            entity = conn.execute("SELECT 1 FROM entities WHERE id = ?", (entity_id,)).fetchone()
            if not entity:
                raise ValueError("Entity not found")
            conn.execute(
                "INSERT OR IGNORE INTO entity_roles (entity_id, role, source, created_at, updated_at) VALUES (?, ?, 'manual', ?, ?)",
                (entity_id, role, now, now),
            )
            self._observe_role(conn, entity_id, role, "manual", now)
            conn.execute(
                """
                INSERT INTO entity_role_overrides (entity_id, role, preference, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(entity_id, role) DO UPDATE SET preference=excluded.preference, updated_at=excluded.updated_at
                """,
                (entity_id, role, preference, now),
            )
            self.db.evidence.rebuild_projections(conn, projected_at=now)

    def clear_preference(self, entity_id: int, role: str) -> None:
        with self.connect() as conn:
            entity = conn.execute("SELECT 1 FROM entities WHERE id = ?", (entity_id,)).fetchone()
            if not entity:
                raise ValueError("Entity not found")
            conn.execute(
                "DELETE FROM entity_role_overrides WHERE entity_id = ? AND role = ?",
                (entity_id, role),
            )
            self.db.evidence.rebuild_projections(conn)

    def blocked_names(self, role: str) -> set[str]:
        if role not in {"producer", "selector"}:
            raise ValueError("Role must be producer or selector")
        with self.connect() as conn:
            return {
                str(row["canonical_name"])
                for row in conn.execute(
                    """
                    SELECT e.canonical_name
                    FROM entity_role_overrides ero
                    JOIN entities e ON e.id = ero.entity_id
                    WHERE ero.role = ? AND ero.preference = 'block'
                    """,
                    (role,),
                )
            }

    def set_role_lifecycle(self, entity_id: int, role: str, status: str) -> None:
        if role not in {"producer", "selector"} or status not in {"active", "inactive"}:
            raise ValueError("Invalid role lifecycle")
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            cursor = conn.execute(
                """
                UPDATE entity_roles
                SET lifecycle_status = ?, updated_at = ?,
                    deactivated_at = CASE WHEN ? = 'inactive' THEN ? ELSE NULL END
                WHERE entity_id = ? AND role = ?
                """,
                (status, now, status, now, entity_id, role),
            )
            if cursor.rowcount == 0:
                raise ValueError("Entity role not found")
