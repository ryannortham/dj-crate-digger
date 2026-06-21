import json
import sqlite3
from datetime import UTC, datetime
from hashlib import sha256
from typing import TYPE_CHECKING

from crate_digger.db.base import BaseRepository
from crate_digger.db.utils import _cutoff_iso
from crate_digger.models import CurationDecision, Discovery
from crate_digger.normalise import canonical_key
from crate_digger.track_utils import (
    compact_unique,
    context_list_value,
    is_unknown_track,
    match_title_credits,
    selector_from_tracklist_title,
)

if TYPE_CHECKING:
    pass


class CandidatesRepository(BaseRepository):
    def upsert_discovery(self, discovery: Discovery, key_override: str | None = None) -> bool:
        if is_unknown_track(discovery.artist, discovery.title):
            return False
        if key_override:
            canonical_artist, canonical_title = key_override.split(":", maxsplit=1)
            key = key_override
        else:
            canonical_artist, canonical_title, key = canonical_key(
                discovery.artist, discovery.title
            )
        now = datetime.now(UTC).isoformat()
        context_json = json.dumps(discovery.context, sort_keys=True)
        context_hash = sha256(context_json.encode("utf-8")).hexdigest()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO candidate_tracks (
                    artist, title, canonical_artist, canonical_title, canonical_key,
                    release_date, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(canonical_key) DO UPDATE SET updated_at=excluded.updated_at
                """,
                (
                    discovery.artist,
                    discovery.title,
                    canonical_artist,
                    canonical_title,
                    key,
                    discovery.release_date,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT id FROM candidate_tracks WHERE canonical_key = ?", (key,)
            ).fetchone()
            candidate_id = row["id"]

            # Extract and save artist entities
            from crate_digger.normalise import (
                ARTIST_SPLIT_RE,
                safe_split_artists,
                split_artist_presentation,
            )
            from crate_digger.track_utils import extract_title_credits

            # Use original artist presentation string for splitting
            primary_artist, project_name = split_artist_presentation(discovery.artist)

            # Helper to split by joiners (feat, &, etc) and create entities
            def _create_artist_entities(artist_str, role="primary"):
                # Ensure artist_str is a valid string before splitting
                if not artist_str:
                    return
                for part in safe_split_artists(artist_str, ARTIST_SPLIT_RE):
                    part = part.strip()
                    if not part:
                        continue
                    entity_id = self.db.entities._get_or_create_entity(conn, part)
                    if entity_id:
                        conn.execute(
                            "INSERT OR IGNORE INTO candidate_artists "
                            "(candidate_id, entity_id, role) VALUES (?, ?, ?)",
                            (candidate_id, entity_id, role),
                        )

            # Create entities for both primary artist AND project
            _create_artist_entities(primary_artist)
            if project_name:
                _create_artist_entities(project_name)

            for credit_artist, kind in extract_title_credits(discovery.title):
                _create_artist_entities(credit_artist, role=kind)

            try:
                conn.execute(
                    """
                    INSERT INTO discoveries (
                        candidate_id, source, source_url, context_json, context_hash, discovered_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        candidate_id,
                        discovery.source,
                        discovery.source_url,
                        context_json,
                        context_hash,
                        discovery.discovered_at.isoformat(),
                    ),
                )
                discovery_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

                # Extract and save selectors
                tracklist_title = discovery.context.get("tracklist_title")
                if tracklist_title:
                    raw_selector = selector_from_tracklist_title(str(tracklist_title))
                    if raw_selector:
                        selector_parts = safe_split_artists(raw_selector, ARTIST_SPLIT_RE)
                        for part in selector_parts:
                            part = part.strip()
                            if not part:
                                continue
                            entity_id = self.db.entities._get_or_create_entity(conn, part)
                            if entity_id:
                                conn.execute(
                                    "INSERT OR IGNORE INTO discovery_selectors "
                                    "(discovery_id, entity_id) VALUES (?, ?)",
                                    (discovery_id, entity_id),
                                )

                # Reset decay for existing approved evaluations on new discovery
                conn.execute(
                    """
                    UPDATE evaluations 
                    SET evaluated_at = ? 
                    WHERE candidate_id = ? AND approved = 1
                    """,
                    (now, candidate_id),
                )

                return True
            except sqlite3.IntegrityError:
                return False

    def prune_stale_candidates(self, threshold_days: int) -> int:
        """Auto-dismisses tracks that have not been reviewed after a certain number of days."""
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT c.id 
                FROM candidate_tracks c
                JOIN evaluations e ON e.candidate_id = c.id
                LEFT JOIN feedback_events f ON f.candidate_id = c.id
                WHERE e.approved = 1 AND f.id IS NULL
                  AND (julianday('now') - julianday(e.evaluated_at)) > ?
                """,
                (threshold_days,),
            ).fetchall()

            candidate_ids = [row["id"] for row in rows]
            if not candidate_ids:
                return 0

            placeholders = ",".join("?" for _ in candidate_ids)
            # Dismiss them with direction 0
            conn.execute(
                f"""
                INSERT INTO feedback_events (candidate_id, direction, source, created_at)
                SELECT id, 0, 'auto', ? FROM candidate_tracks WHERE id IN ({placeholders})
                """,
                (now, *candidate_ids),
            )
            return len(candidate_ids)

    def prune_unknown_candidates(self) -> int:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, artist, title
                FROM candidate_tracks
                """
            ).fetchall()
            candidate_ids = [
                row["id"] for row in rows if is_unknown_track(row["artist"], row["title"])
            ]
            if not candidate_ids:
                return 0
            placeholders = ",".join("?" for _ in candidate_ids)
            for table in ("playlist_entries", "tidal_matches", "evaluations", "discoveries"):
                conn.execute(
                    f"DELETE FROM {table} WHERE candidate_id IN ({placeholders})",
                    candidate_ids,
                )
            conn.execute(
                f"DELETE FROM candidate_tracks WHERE id IN ({placeholders})",
                candidate_ids,
            )
            return len(candidate_ids)

    def reviewed_candidates(
        self,
        limit: int,
        offset: int = 0,
        artists_filter: list[str] | None = None,
        selectors_filter: list[str] | None = None,
        genres_filter: list[str] | None = None,
    ) -> list[sqlite3.Row]:
        where_clauses = ["l.id IS NULL", "LOWER(TRIM(c.title)) != 'id'"]
        params_list: list[object] = []

        if artists_filter and len(artists_filter) > 0:
            placeholders = ", ".join(["?"] * len(artists_filter))
            where_clauses.append(f"c.artist IN ({placeholders})")
            params_list.extend(artists_filter)

        if selectors_filter and len(selectors_filter) > 0:
            placeholders = ", ".join(["?"] * len(selectors_filter))
            where_clauses.append(f"""
                EXISTS (
                    SELECT 1 
                    FROM discoveries d_sel
                    JOIN discovery_selectors ds_sel ON ds_sel.discovery_id = d_sel.id
                    JOIN entities e_sel ON e_sel.id = ds_sel.entity_id
                    WHERE d_sel.candidate_id = c.id
                      AND e_sel.name IN ({placeholders})
                )
            """)
            params_list.extend(selectors_filter)

        if genres_filter and len(genres_filter) > 0:
            placeholders = ", ".join(["?"] * len(genres_filter))
            where_clauses.append(f"c.genre IN ({placeholders})")
            params_list.extend(genres_filter)

        params_list.append(limit)
        params_list.append(offset)

        where_str = " AND ".join(where_clauses)

        with self.connect() as conn:
            return list(
                conn.execute(
                    f"""
                    WITH latest_feedback AS (
                        SELECT candidate_id, direction, created_at,
                               ROW_NUMBER() OVER(PARTITION BY candidate_id ORDER BY created_at DESC) as rn
                        FROM feedback_events
                    )
                    SELECT c.id, c.artist, c.title, c.canonical_key, c.genre, COUNT(d.id) AS discoveries,
                           COUNT(DISTINCT d.source_url) AS sets,
                           MAX(d.discovered_at) AS last_discovered_at,
                           e.approved, e.score, e.reason, e.tags_json, e.risk_flags_json,
                           e.evaluated_at,
                           tm.tidal_track_id, tm.tidal_artist, tm.tidal_title,
                           tm.tidal_url, tm.album_art_url, tm.match_score AS tidal_match_score,
                           f.direction, f.created_at as feedback_created_at
                    FROM candidate_tracks c
                    JOIN latest_feedback f ON f.candidate_id = c.id AND f.rn = 1
                    LEFT JOIN discoveries d ON d.candidate_id = c.id
                    LEFT JOIN evaluations e ON e.candidate_id = c.id
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                    WHERE {where_str}
                    GROUP BY c.id
                    ORDER BY f.created_at DESC
                    LIMIT ? OFFSET ?
                    """,
                    tuple(params_list),
                )
            )

    def unevaluated_candidates(
        self,
        limit: int,
        recent_days: int | None = None,
    ) -> list[sqlite3.Row]:
        cutoff = _cutoff_iso(recent_days)
        recent_filter = "AND d.discovered_at >= ?" if cutoff else ""

        params_list: list[object] = []
        if cutoff:
            params_list.append(cutoff)
        params_list.append(limit)
        with self.connect() as conn:
            return list(
                conn.execute(
                    f"""
                    SELECT c.*, COUNT(d.id) AS discovery_count,
                           COUNT(DISTINCT d.source_url) AS recent_sets,
                           MAX(d.discovered_at) AS last_discovered_at,
                           tm.tidal_track_id, tm.tidal_artist, tm.tidal_title,
                           tm.tidal_url, tm.album_art_url, tm.match_score AS tidal_match_score
                    FROM candidate_tracks c
                    JOIN discoveries d ON d.candidate_id = c.id
                    LEFT JOIN evaluations e ON e.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                    LEFT JOIN feedback_events f ON f.candidate_id = c.id
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    WHERE e.id IS NULL 
                      AND l.id IS NULL 
                      AND f.id IS NULL 
                      AND LOWER(TRIM(c.title)) != 'id'
                          {recent_filter}
                    GROUP BY c.id
                    ORDER BY recent_sets DESC, discovery_count DESC, last_discovered_at DESC,
                             c.updated_at DESC
                    LIMIT ?
                    """,
                    tuple(params_list),
                )
            )

    def rejected_candidates(self, limit: int) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT c.*, COUNT(d.id) AS discovery_count
                    FROM candidate_tracks c
                    JOIN discoveries d ON d.candidate_id = c.id
                    JOIN evaluations e ON e.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                    WHERE e.approved = 0 AND l.id IS NULL AND LOWER(TRIM(c.title)) != 'id'
                    GROUP BY c.id
                    ORDER BY e.evaluated_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                )
            )

    def candidate_contexts(
        self, candidate_id: int, limit: int = 5, recent_days: int | None = None
    ) -> list[dict[str, object]]:
        cutoff = _cutoff_iso(recent_days)
        recent_filter = "AND discovered_at >= ?" if cutoff else ""
        params: tuple[object, ...] = (
            (candidate_id, cutoff, limit) if cutoff else (candidate_id, limit)
        )
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT source, source_url, context_json, discovered_at
                FROM discoveries
                WHERE candidate_id = ? {recent_filter}
                ORDER BY discovered_at DESC
                LIMIT ?
                """,
                params,
            )
            return [
                {
                    "source": row["source"],
                    "source_url": row["source_url"],
                    "context": json.loads(row["context_json"]),
                    "discovered_at": row["discovered_at"],
                }
                for row in rows
            ]

    def candidate_signal(
        self, candidate_id: int, title: str, recent_days: int | None = None
    ) -> dict[str, object]:
        contexts = self.candidate_contexts(candidate_id, limit=25, recent_days=recent_days)
        source_urls: list[str] = []
        tracklist_map: dict[str, str] = {}
        selectors: list[str] = []
        genres: list[str] = []
        for context_row in contexts:
            source_url = str(context_row["source_url"])
            if source_url not in source_urls:
                source_urls.append(source_url)
            context = context_row["context"]
            if not isinstance(context, dict):
                continue
            tracklist_title = context.get("tracklist_title")
            if tracklist_title:
                title_text = str(tracklist_title)
                if title_text not in tracklist_map:
                    tracklist_map[title_text] = source_url
                selector = selector_from_tracklist_title(title_text)
                if selector and selector not in selectors:
                    selectors.append(selector)
            for genre in context_list_value(context, "genres"):
                if genre not in genres:
                    genres.append(genre)
        matched_remixers = match_title_credits(title, self.db.library.top_affinity_artists())
        return {
            "set_count": len(source_urls),
            "selectors": selectors,
            "selectors_summary": compact_unique(selectors),
            "tracklists": [{"title": t, "url": u} for t, u in tracklist_map.items()],
            "tracklist_titles": list(tracklist_map.keys()),
            "tracklist_titles_summary": compact_unique(list(tracklist_map.keys())),
            "genres": genres,
            "genres_summary": compact_unique(genres),
            "matched_remixers": [match.__dict__ for match in matched_remixers],
            "matched_remixers_summary": compact_unique(
                [f"{match.matched_artist} {match.credit_type}" for match in matched_remixers]
            ),
        }

    def save_evaluation(self, candidate_id: int, decision: CurationDecision) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO evaluations (
                    candidate_id, approved, score, reason, tags_json, risk_flags_json, evaluated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(candidate_id) DO UPDATE SET
                    approved=excluded.approved,
                    score=excluded.score,
                    reason=excluded.reason,
                    tags_json=excluded.tags_json,
                    risk_flags_json=excluded.risk_flags_json,
                    evaluated_at=excluded.evaluated_at
                """,
                (
                    candidate_id,
                    int(decision.approved),
                    decision.score,
                    decision.reason,
                    json.dumps(decision.tags),
                    json.dumps(decision.risk_flags),
                    datetime.now(UTC).isoformat(),
                ),
            )

    def candidate_report_rows(
        self,
        status: str,
        limit: int,
        offset: int = 0,
        recent_days: int | None = None,
        gravity_base: float = 1.8,
        artists_filter: list[str] | None = None,
        selectors_filter: list[str] | None = None,
        genres_filter: list[str] | None = None,
    ) -> list[sqlite3.Row]:
        where_clauses = ["l.id IS NULL", "f.id IS NULL", "LOWER(TRIM(c.title)) != 'id'"]

        cutoff = _cutoff_iso(recent_days)
        recent_join_filter = "AND d.discovered_at >= ?" if cutoff else ""

        params_list: list[object] = []
        if cutoff:
            params_list.append(cutoff)

        if status == "approved":
            where_clauses.append("e.approved = 1")
        elif status == "rejected":
            where_clauses.append("e.approved = 0")
        elif status == "evaluated":
            where_clauses.append("e.id IS NOT NULL")
        elif status != "pending":
            raise ValueError(f"Unsupported candidate status: {status}")

        if artists_filter and len(artists_filter) > 0:
            placeholders = ", ".join(["?"] * len(artists_filter))
            where_clauses.append(f"c.artist IN ({placeholders})")
            params_list.extend(artists_filter)

        if selectors_filter and len(selectors_filter) > 0:
            placeholders = ", ".join(["?"] * len(selectors_filter))
            where_clauses.append(f"""
                EXISTS (
                    SELECT 1 
                    FROM discoveries d_sel
                    JOIN discovery_selectors ds_sel ON ds_sel.discovery_id = d_sel.id
                    JOIN entities e_sel ON e_sel.id = ds_sel.entity_id
                    WHERE d_sel.candidate_id = c.id
                      AND e_sel.name IN ({placeholders})
                )
            """)
            params_list.extend(selectors_filter)

        if genres_filter and len(genres_filter) > 0:
            placeholders = ", ".join(["?"] * len(genres_filter))
            where_clauses.append(f"c.genre IN ({placeholders})")
            params_list.extend(genres_filter)

        params_list.append(gravity_base)
        params_list.append(limit)
        params_list.append(offset)

        where_str = " AND ".join(where_clauses)

        with self.connect() as conn:
            return list(
                conn.execute(
                    f"""
                    WITH producer_feedback AS (
                        SELECT ca.entity_id, SUM(f.direction) as net
                        FROM feedback_events f
                        JOIN candidate_artists ca ON f.candidate_id = ca.candidate_id
                        GROUP BY ca.entity_id
                    ),
                    selector_feedback AS (
                        SELECT ds.entity_id, SUM(f.direction) as net
                        FROM feedback_events f
                        JOIN discoveries d ON f.candidate_id = d.candidate_id
                        JOIN discovery_selectors ds ON d.id = ds.discovery_id
                        GROUP BY ds.entity_id
                    ),
                    producer_entity_net AS (
                        SELECT e.id as entity_id, COALESCE(pf.net, 0) + COALESCE(ms.curation_modifier, 0) as net
                        FROM entities e
                        LEFT JOIN producer_feedback pf ON e.id = pf.entity_id
                        LEFT JOIN manual_scores ms ON e.canonical_name = ms.canonical_name AND ms.is_selector = 0
                    ),
                    selector_entity_net AS (
                        SELECT e.id as entity_id, COALESCE(sf.net, 0) + COALESCE(ms.curation_modifier, 0) as net
                        FROM entities e
                        LEFT JOIN selector_feedback sf ON e.id = sf.entity_id
                        LEFT JOIN manual_scores ms ON e.canonical_name = ms.canonical_name AND ms.is_selector = 1
                    ),
                    candidate_producer_net AS (
                        SELECT ca.candidate_id, SUM(pen.net) as net
                        FROM candidate_artists ca
                        JOIN producer_entity_net pen ON ca.entity_id = pen.entity_id
                        GROUP BY ca.candidate_id
                    ),
                    candidate_selector_net AS (
                        SELECT d.candidate_id, SUM(sen.net) as net
                        FROM discoveries d
                        JOIN discovery_selectors ds ON d.id = ds.discovery_id
                        JOIN selector_entity_net sen ON ds.entity_id = sen.entity_id
                        GROUP BY d.candidate_id
                    )
                    SELECT c.id, c.artist, c.title, c.canonical_key, c.genre, COUNT(d.id) AS discoveries,
                           COUNT(DISTINCT d.source_url) AS sets,
                           MAX(d.discovered_at) AS last_discovered_at,
                           e.approved, e.score, e.reason, e.tags_json, e.risk_flags_json,
                           e.evaluated_at,
                           tm.tidal_track_id, tm.tidal_artist, tm.tidal_title,
                           tm.tidal_url, tm.album_art_url, tm.match_score AS tidal_match_score
                    FROM candidate_tracks c
                    JOIN discoveries d ON d.candidate_id = c.id
                                     {recent_join_filter}
                    LEFT JOIN evaluations e ON e.candidate_id = c.id
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                    LEFT JOIN feedback_events f ON f.candidate_id = c.id
                    LEFT JOIN candidate_producer_net cpn ON c.id = cpn.candidate_id
                    LEFT JOIN candidate_selector_net csn ON c.id = csn.candidate_id
                    WHERE {where_str}
                    GROUP BY c.id
                    ORDER BY (
                        COALESCE(e.score, 0) / POWER(
                            julianday('now') - julianday(COALESCE(e.evaluated_at, MAX(d.discovered_at), 'now')) + 2,
                            MAX(? - (COALESCE(cpn.net, 0) + COALESCE(csn.net, 0)) / 10.0, 1.1)
                        )
                    ) DESC,
                             sets DESC, discoveries DESC,
                             last_discovered_at DESC, c.updated_at DESC
                    LIMIT ? OFFSET ?
                    """,
                    tuple(params_list),
                )
            )

    def trend_rows(self, limit: int, recent_days: int | None = None) -> list[sqlite3.Row]:
        cutoff = _cutoff_iso(recent_days)
        recent_filter = "AND d.discovered_at >= ?" if cutoff else ""
        params: tuple[object, ...] = (cutoff, limit) if cutoff else (limit,)
        with self.connect() as conn:
            return list(
                conn.execute(
                    f"""
                    SELECT c.id, c.artist, c.title, c.canonical_key, c.genre, COUNT(d.id) AS discoveries,
                           COUNT(DISTINCT d.source_url) AS sets,
                           MAX(d.discovered_at) AS last_discovered_at,
                           e.approved, e.score, e.reason
                    FROM candidate_tracks c
                    JOIN discoveries d ON d.candidate_id = c.id
                    LEFT JOIN evaluations e ON e.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                    WHERE l.id IS NULL AND LOWER(TRIM(c.title)) != 'id'
                          {recent_filter}
                    GROUP BY c.id
                    ORDER BY sets DESC, discoveries DESC, COALESCE(e.score, 0) DESC,
                             last_discovered_at DESC, c.updated_at DESC
                    LIMIT ?
                    """,
                    params,
                )
            )

    def candidate_rows_by_ids(self, candidate_ids: list[int]) -> list[sqlite3.Row]:
        if not candidate_ids:
            return []
        placeholders = ",".join("?" for _ in candidate_ids)
        with self.connect() as conn:
            return list(
                conn.execute(
                    f"""
                    SELECT c.*, tm.tidal_track_id, tm.tidal_artist, tm.tidal_title,
                           tm.tidal_url, tm.album_art_url, tm.match_score AS tidal_match_score
                    FROM candidate_tracks c
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    WHERE c.id IN ({placeholders})
                    ORDER BY c.updated_at DESC, c.artist, c.title
                    """,
                    tuple(candidate_ids),
                )
            )
