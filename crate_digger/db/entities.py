import sqlite3
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from crate_digger.db.base import BaseRepository
from crate_digger.normalise import clean_token

if TYPE_CHECKING:
    pass


class EntitiesRepository(BaseRepository):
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
        return entity

    def list(self, role: str, query: str = "", limit: int = 100) -> list[dict[str, object]]:
        if role not in {"producer", "selector"}:
            raise ValueError("Role must be producer or selector")
        count_sql = (
            "SELECT COUNT(DISTINCT ca.candidate_id) FROM candidate_artists ca WHERE ca.entity_id = e.id"
            if role == "producer"
            else "SELECT COUNT(DISTINCT ds.discovery_id) FROM discovery_selectors ds WHERE ds.entity_id = e.id"
        )
        feedback_sql = (
            "SELECT COALESCE(SUM(f.direction), 0) FROM feedback_events f "
            "JOIN candidate_artists ca ON ca.candidate_id = f.candidate_id WHERE ca.entity_id = e.id"
            if role == "producer"
            else "SELECT COALESCE(SUM(f.direction), 0) FROM feedback_events f "
            "JOIN discoveries d ON d.candidate_id = f.candidate_id "
            "JOIN discovery_selectors ds ON ds.discovery_id = d.id WHERE ds.entity_id = e.id"
        )
        adoption_sql = (
            "SELECT COUNT(DISTINCT m.candidate_id) FROM candidate_collection_matches m "
            "JOIN candidate_artists ca ON ca.candidate_id = m.candidate_id WHERE ca.entity_id = e.id"
            if role == "producer"
            else "SELECT COUNT(DISTINCT m.candidate_id) FROM candidate_collection_matches m "
            "JOIN discoveries d ON d.candidate_id = m.candidate_id "
            "JOIN discovery_selectors ds ON ds.discovery_id = d.id WHERE ds.entity_id = e.id"
        )
        collection_signal_sql = (
            "SELECT COALESCE(SUM(r.play_count) + SUM(r.rating), 0) FROM candidate_collection_matches m "
            "JOIN candidate_artists ca ON ca.candidate_id = m.candidate_id "
            "JOIN rekordbox_tracks r ON r.canonical_key = m.canonical_key WHERE ca.entity_id = e.id"
            if role == "producer"
            else "SELECT COALESCE(SUM(MIN(r.play_count, 10) + r.rating * 5), 0) FROM candidate_collection_matches m "
            "JOIN discoveries d ON d.candidate_id = m.candidate_id "
            "JOIN discovery_selectors ds ON ds.discovery_id = d.id "
            "JOIN rekordbox_tracks r ON r.canonical_key = m.canonical_key WHERE ds.entity_id = e.id"
        )
        producer_join = "LEFT JOIN artist_scores collection ON collection.canonical_artist = e.canonical_name"
        collection_score = "COALESCE(collection.priority_score, 0)"
        collection_tracks = "COALESCE(collection.lifetime_track_count, 0)"
        direct_selector_engagement = "MIN(COALESCE(collection.lifetime_total_plays, 0), 10) + COALESCE(collection.lifetime_rated_tracks, 0) * 5"
        last_seen_sql = (
            "SELECT MAX(d.discovered_at) FROM discoveries d "
            "JOIN discovery_selectors ds ON ds.discovery_id = d.id WHERE ds.entity_id = e.id"
            if role == "selector"
            else "NULL"
        )
        order_by = (
            f"({adoption_sql}) DESC, {collection_score} DESC, e.name COLLATE NOCASE"
            if role == "producer"
            else (
                f"({adoption_sql}) DESC, ({collection_signal_sql}) DESC, {direct_selector_engagement} DESC, ({feedback_sql}) DESC, "
                f"({last_seen_sql}) DESC, e.name COLLATE NOCASE"
            )
        )
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT e.id, e.name, e.canonical_name, e.tidal_url, e.image_url,
                       ero.preference, ({count_sql}) AS evidence_count, ({feedback_sql}) AS feedback,
                       ({adoption_sql}) AS adoption_count, ({collection_signal_sql}) AS collection_signal,
                       {collection_score} AS collection_affinity, {collection_tracks} AS collection_tracks,
                       {direct_selector_engagement} AS direct_collection_engagement,
                       ({last_seen_sql}) AS last_seen
                FROM entities e
                JOIN entity_roles er ON er.entity_id = e.id AND er.role = ?
                LEFT JOIN entity_role_overrides ero ON ero.entity_id = e.id AND ero.role = ?
                {producer_join}
                WHERE e.name LIKE ? OR e.canonical_name LIKE ?
                ORDER BY CASE WHEN ero.preference = 'favorite' THEN 0 ELSE 1 END,
                         {order_by}
                LIMIT ?
                """,
                (role, role, f"%{query}%", f"%{clean_token(query)}%", limit),
            ).fetchall()
        entities = []
        for row in rows:
            entity = dict(row)
            evidence = int(entity["evidence_count"])
            preference = entity["preference"]
            feedback = int(entity["feedback"])
            adopted = int(entity["adoption_count"])
            collection_tracks = int(entity["collection_tracks"])
            engagement = int(entity["collection_signal"])
            direct_engagement = int(entity["direct_collection_engagement"])
            if preference == "block":
                quality, explanation = "Blocked", "You chose not to use this role."
            elif preference in {"more", "favorite"}:
                quality, explanation = "Chosen more often", "You explicitly want more from this role."
            elif role == "selector" and adopted > 0 and engagement >= 5:
                quality = "Strong match"
                explanation = (
                    f"{adopted} discovered track{'s' if adopted != 1 else ''} reached Rekordbox; "
                    f"you played or rated them." 
                )
            elif role == "selector" and adopted > 0:
                quality = "Promising"
                explanation = (
                    f"{adopted} discovered track{'s' if adopted != 1 else ''} reached Rekordbox; "
                    "still learning from your listening."
                )
            elif role == "selector" and collection_tracks > 0 and direct_engagement > 0:
                quality = "Strong match" if direct_engagement >= 10 else "In your collection"
                explanation = (
                    f"You have {collection_tracks} track{'s' if collection_tracks != 1 else ''} from this selector "
                    "in Rekordbox and have played or rated them."
                )
            elif role == "selector" and collection_tracks > 0:
                quality = "In your collection"
                explanation = f"You have {collection_tracks} track{'s' if collection_tracks != 1 else ''} from this selector in Rekordbox."
            elif adopted > 0:
                quality = "Strong collection match" if adopted >= 3 else "In your collection"
                explanation = f"{adopted} discovered track{'s' if adopted != 1 else ''} later reached Rekordbox."
            elif role == "producer" and collection_tracks > 0:
                quality = "In your collection"
                explanation = (
                    f"You already have {collection_tracks} track"
                    f"{'s' if collection_tracks != 1 else ''} from this producer in Rekordbox."
                )
            elif evidence == 0:
                quality, explanation = "Still learning", "Not enough reviewed tracks yet."
            elif feedback > 0:
                quality, explanation = "Working well", "Your review feedback for this role is positive."
            elif feedback < 0:
                quality, explanation = "Less aligned", "Your review feedback for this role has been negative."
            else:
                quality = "Still learning"
                explanation = "No discovered tracks from this role have reached Rekordbox yet."
            entity["quality"] = quality
            entity["explanation"] = explanation
            entity["adoption_count"] = adopted
            entity["engagement"] = engagement
            entity["direct_collection_engagement"] = direct_engagement
            # Discovery coverage is not selector quality and should not be displayed as evidence.
            if role == "selector":
                entity["evidence_count"] = 0
            entity["last_seen"] = entity.get("last_seen")
            entities.append(entity)
        return entities

    def set_preference(self, entity_id: int, role: str, preference: str) -> None:
        if role not in {"producer", "selector"}:
            raise ValueError("Role must be producer or selector")
        if preference not in {"block", "less", "more", "favorite"}:
            raise ValueError("Invalid preference")
        now = datetime.now(UTC).isoformat()
        modifiers = {
            "block": (-999.0, -10.0),
            "less": (-50.0, -3.0),
            "more": (50.0, 3.0),
            "favorite": (150.0, 10.0),
        }
        with self.connect() as conn:
            entity = conn.execute("SELECT name, canonical_name FROM entities WHERE id = ?", (entity_id,)).fetchone()
            if not entity:
                raise ValueError("Entity not found")
            conn.execute(
                "INSERT OR IGNORE INTO entity_roles (entity_id, role, source, created_at, updated_at) VALUES (?, ?, 'manual', ?, ?)",
                (entity_id, role, now, now),
            )
            conn.execute(
                """
                INSERT INTO entity_role_overrides (entity_id, role, preference, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(entity_id, role) DO UPDATE SET preference=excluded.preference, updated_at=excluded.updated_at
                """,
                (entity_id, role, preference, now),
            )
            search_modifier, curation_modifier = modifiers[preference]
            conn.execute(
                """
                INSERT INTO manual_scores (name, canonical_name, is_selector, search_modifier, curation_modifier, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(canonical_name, is_selector) DO UPDATE SET
                    search_modifier=excluded.search_modifier, curation_modifier=excluded.curation_modifier,
                    updated_at=excluded.updated_at
                """,
                (entity["name"], entity["canonical_name"], int(role == "selector"), search_modifier, curation_modifier, now, now),
            )

    def clear_preference(self, entity_id: int, role: str) -> None:
        with self.connect() as conn:
            entity = conn.execute("SELECT canonical_name FROM entities WHERE id = ?", (entity_id,)).fetchone()
            if not entity:
                raise ValueError("Entity not found")
            conn.execute("DELETE FROM entity_role_overrides WHERE entity_id = ? AND role = ?", (entity_id, role))
            conn.execute(
                "DELETE FROM manual_scores WHERE canonical_name = ? AND is_selector = ?",
                (entity["canonical_name"], int(role == "selector")),
            )
