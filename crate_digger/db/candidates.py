import json
import sqlite3
from datetime import UTC, datetime
from hashlib import sha256
from math import pow
from typing import TYPE_CHECKING, Any, cast

from crate_digger.db.base import BaseRepository
from crate_digger.db.evidence import canonical_source_url
from crate_digger.db.utils import _cutoff_iso
from crate_digger.models import CandidatePayload, CandidateScorecard, CurationDecision, Discovery
from crate_digger.normalise import canonical_key, clean_token
from crate_digger.taste import exposure_posture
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
    def start_dig_run(self) -> int:
        with self.connect() as conn:
            cursor = conn.execute(
                "INSERT INTO runs (command, started_at, status) VALUES ('dig', ?, 'running')",
                (datetime.now(UTC).isoformat(),),
            )
            return int(cursor.lastrowid or 0)

    def finish_dig_run(self, run_id: int, status: str, message: str = "") -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE runs SET finished_at = ?, status = ?, message = ? WHERE id = ?",
                (datetime.now(UTC).isoformat(), status, message, run_id),
            )

    def upsert_discovery(
        self, discovery: Discovery, key_override: str | None = None, run_id: int | None = None
    ) -> bool:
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
        observed_at = discovery.discovered_at.isoformat()
        context_json = json.dumps(discovery.context, sort_keys=True)
        context_hash = sha256(context_json.encode("utf-8")).hexdigest()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO candidate_tracks (
                    artist, title, canonical_artist, canonical_title, canonical_key,
                    release_date, bpm, key, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(canonical_key) DO UPDATE SET
                    updated_at=excluded.updated_at,
                    bpm=COALESCE(excluded.bpm, candidate_tracks.bpm),
                    key=COALESCE(excluded.key, candidate_tracks.key)
                """,
                (
                    discovery.artist,
                    discovery.title,
                    canonical_artist,
                    canonical_title,
                    key,
                    discovery.release_date,
                    discovery.bpm,
                    discovery.key,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT id FROM candidate_tracks WHERE canonical_key = ?", (key,)
            ).fetchone()
            candidate_id = row["id"]
            for provider, source_item_id in discovery.media_references.items():
                conn.execute(
                    """
                    INSERT INTO candidate_media_references (
                        candidate_id, provider, source_url, source_item_id, observed_at
                    ) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(candidate_id, provider, source_url) DO UPDATE SET
                        source_item_id=excluded.source_item_id,
                        observed_at=excluded.observed_at
                    """,
                    (candidate_id, provider, discovery.source_url, source_item_id, observed_at),
                )
            if not conn.execute(
                "SELECT 1 FROM candidate_reviews WHERE candidate_id = ?", (candidate_id,)
            ).fetchone():
                cursor = conn.execute(
                    """
                    INSERT INTO candidate_review_events (candidate_id, state, source, created_at)
                    VALUES (?, 'pending', 'system', ?)
                    """,
                    (candidate_id, now),
                )
                conn.execute(
                    """
                    INSERT INTO candidate_reviews (candidate_id, state, source, updated_at, event_id)
                    VALUES (?, 'pending', 'system', ?, ?)
                    """,
                    (candidate_id, now, int(cursor.lastrowid or 0)),
                )

            duplicate = conn.execute(
                """
                SELECT 1
                FROM candidate_evidence ce
                JOIN source_sets ss ON ss.id = ce.source_set_id
                JOIN source_families sf ON sf.id = ss.source_family_id
                WHERE ce.candidate_id = ? AND sf.canonical_name = ? AND ss.canonical_url = ?
                LIMIT 1
                """,
                (
                    candidate_id,
                    clean_token(discovery.source),
                    canonical_source_url(discovery.source_url),
                ),
            ).fetchone()
            if duplicate:
                if run_id is not None:
                    conn.execute(
                        "INSERT OR IGNORE INTO run_candidates (run_id, candidate_id) VALUES (?, ?)",
                        (run_id, candidate_id),
                    )
                return False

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
            def _create_artist_entities(
                artist_str: str, role: str = "primary", subsequent_role: str | None = None
            ) -> None:
                # Ensure artist_str is a valid string before splitting
                if not artist_str:
                    return
                for index, part in enumerate(safe_split_artists(artist_str, ARTIST_SPLIT_RE)):
                    part = part.strip()
                    if not part:
                        continue
                    credit_role = subsequent_role if index and subsequent_role else role
                    entity_id = self.db.entities._get_or_create_entity(conn, part)
                    if entity_id:
                        conn.execute(
                            "INSERT OR IGNORE INTO candidate_artists "
                            "(candidate_id, entity_id, role) VALUES (?, ?, ?)",
                            (candidate_id, entity_id, credit_role),
                        )
                        self.db.evidence.record_candidate_credit(
                            conn,
                            candidate_id=candidate_id,
                            entity_id=entity_id,
                            credit_type=credit_role,
                            raw_name=part,
                            observed_at=observed_at,
                        )
                        self.db.entities._observe_role(
                            conn, entity_id, "producer", "observed", observed_at
                        )

            # Create entities for both primary artist AND project
            _create_artist_entities(primary_artist, subsequent_role="collaborator")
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
                source_set_id = self.db.evidence.record_candidate_discovery(
                    conn, discovery_id, candidate_id, discovery
                )
                if run_id is not None:
                    conn.execute(
                        "INSERT OR IGNORE INTO run_candidates (run_id, candidate_id) VALUES (?, ?)",
                        (run_id, candidate_id),
                    )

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
                                self.db.evidence.record_source_selector(
                                    conn,
                                    source_set_id=source_set_id,
                                    entity_id=entity_id,
                                    raw_name=part,
                                    observed_at=observed_at,
                                )
                                self.db.entities._observe_role(
                                    conn, entity_id, "selector", "observed", observed_at
                                )

                return True
            except sqlite3.IntegrityError:
                return False

    def unevaluated_run_candidates(self, run_id: int) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT c.*, COUNT(d.id) AS discovery_count,
                           COUNT(DISTINCT d.source_url) AS recent_sets,
                           MAX(d.discovered_at) AS last_discovered_at,
                           tm.tidal_track_id, tm.tidal_artist, tm.tidal_title,
                           tm.tidal_url, tm.album_art_url, tm.match_score AS tidal_match_score,
                           sm.soundcloud_track_id, sm.soundcloud_account
                    FROM run_candidates rc
                    JOIN candidate_tracks c ON c.id = rc.candidate_id
                    JOIN discoveries d ON d.candidate_id = c.id
                    LEFT JOIN evaluations e ON e.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                     LEFT JOIN candidate_reviews r ON r.candidate_id = c.id AND r.state != 'pending'
                     LEFT JOIN candidate_collection_matches cm ON cm.candidate_id = c.id
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    LEFT JOIN soundcloud_matches sm ON sm.candidate_id = c.id
                     WHERE rc.run_id = ? AND e.id IS NULL AND l.id IS NULL AND cm.candidate_id IS NULL
                       AND r.candidate_id IS NULL
                       AND NOT EXISTS (
                           SELECT 1 FROM entity_role_overrides ero
                           WHERE ero.preference = 'block' AND (
                               (ero.role = 'producer' AND EXISTS (
                                   SELECT 1 FROM candidate_producer_credits cpc
                                   WHERE cpc.candidate_id = c.id AND cpc.entity_id = ero.entity_id
                               )) OR
                               (ero.role = 'selector' AND EXISTS (
                                   SELECT 1 FROM candidate_evidence ce
                                   JOIN source_selectors ss ON ss.source_set_id = ce.source_set_id
                                   WHERE ce.candidate_id = c.id AND ss.entity_id = ero.entity_id
                               ))
                           )
                       )
                      AND LOWER(TRIM(c.title)) != 'id'
                    GROUP BY c.id
                    ORDER BY recent_sets DESC, discovery_count DESC, last_discovered_at DESC, c.updated_at DESC
                    """,
                    (run_id,),
                )
            )

    def run_report_rows(self, run_id: int, limit: int) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT c.id, c.artist, c.title, c.canonical_key, c.genre,
                           COUNT(d.id) AS discoveries, COUNT(DISTINCT d.source_url) AS sets,
                           MAX(d.discovered_at) AS last_discovered_at,
                           e.approved, e.score, e.reason, e.tags_json, e.risk_flags_json,
                            e.scorecard_json, e.evaluated_at, e.cohort_rank,
                            e.ordering_rationale, e.material_deviations_json,
                            e.prompt_version, e.model_id, e.fallback,
                           tm.tidal_track_id, tm.tidal_artist, tm.tidal_title,
                           tm.tidal_url, tm.album_art_url, tm.match_score AS tidal_match_score,
                           sm.soundcloud_track_id, sm.soundcloud_account
                    FROM run_candidates rc
                    JOIN candidate_tracks c ON c.id = rc.candidate_id
                    JOIN discoveries d ON d.candidate_id = c.id
                    JOIN curation_cohorts cc ON cc.run_id = rc.run_id
                    JOIN evaluations e ON e.candidate_id = c.id AND e.approved = 1
                                      AND e.cohort_id = cc.id
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    LEFT JOIN soundcloud_matches sm ON sm.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                    LEFT JOIN candidate_reviews r ON r.candidate_id = c.id AND r.state != 'pending'
                    WHERE rc.run_id = ? AND l.id IS NULL AND r.candidate_id IS NULL
                      AND NOT EXISTS (
                          SELECT 1 FROM entity_role_overrides ero
                          WHERE ero.preference = 'block' AND (
                              (ero.role = 'producer' AND EXISTS (
                                  SELECT 1 FROM candidate_producer_credits cpc
                                  WHERE cpc.candidate_id = c.id AND cpc.entity_id = ero.entity_id
                              )) OR
                              (ero.role = 'selector' AND EXISTS (
                                  SELECT 1 FROM candidate_evidence ce
                                  JOIN source_selectors ss ON ss.source_set_id = ce.source_set_id
                                  WHERE ce.candidate_id = c.id AND ss.entity_id = ero.entity_id
                              ))
                          )
                      )
                    GROUP BY c.id
                     ORDER BY CASE WHEN e.cohort_rank IS NULL THEN 1 ELSE 0 END,
                              e.cohort_rank ASC, e.score DESC, e.evaluated_at DESC, c.canonical_key
                    LIMIT ?
                    """,
                    (run_id, limit),
                )
            )

    def prune_stale_candidates(self, threshold_days: int) -> int:
        """Auto-dismisses tracks that have not been reviewed after a certain number of days."""
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT c.id 
                FROM candidate_tracks c
                JOIN evaluations e ON e.candidate_id = c.id
                LEFT JOIN candidate_reviews r ON r.candidate_id = c.id AND r.state != 'pending'
                WHERE e.approved = 1 AND r.candidate_id IS NULL
                  AND (julianday('now') - julianday(e.evaluated_at)) > ?
                """,
                (threshold_days,),
            ).fetchall()

            candidate_ids = [row["id"] for row in rows]
            if not candidate_ids:
                return 0

            for candidate_id in candidate_ids:
                cursor = conn.execute(
                    """
                    INSERT INTO candidate_review_events (candidate_id, state, source, created_at)
                    VALUES (?, 'auto_expired', 'auto', ?)
                    """,
                    (candidate_id, now),
                )
                conn.execute(
                    """
                    INSERT INTO candidate_reviews (candidate_id, state, source, updated_at, event_id)
                    VALUES (?, 'auto_expired', 'auto', ?, ?)
                    ON CONFLICT(candidate_id) DO UPDATE SET
                        state=excluded.state, source=excluded.source,
                        updated_at=excluded.updated_at, event_id=excluded.event_id
                    """,
                    (candidate_id, now, int(cursor.lastrowid or 0)),
                )
            self.db.evidence.rebuild_projections(conn, projected_at=now)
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
                    SELECT c.id, c.artist, c.title, c.canonical_key, c.genre, COUNT(d.id) AS discoveries,
                           COUNT(DISTINCT d.source_url) AS sets,
                           MAX(d.discovered_at) AS last_discovered_at,
                           e.approved, e.score, e.reason, e.tags_json, e.risk_flags_json,
                           e.evaluated_at,
                           tm.tidal_track_id, tm.tidal_artist, tm.tidal_title,
                           tm.tidal_url, tm.album_art_url, tm.match_score AS tidal_match_score,
                            CASE r.state WHEN 'positive' THEN 1 WHEN 'negative' THEN -1 ELSE 0 END AS direction,
                            r.state AS review_state, r.updated_at as feedback_created_at,
                            re.evidence_snapshot_json
                    FROM candidate_tracks c
                    JOIN candidate_reviews r ON r.candidate_id = c.id AND r.state != 'pending'
                    JOIN candidate_review_events re ON re.id = r.event_id
                    LEFT JOIN discoveries d ON d.candidate_id = c.id
                    LEFT JOIN evaluations e ON e.candidate_id = c.id
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                    WHERE {where_str}
                      AND NOT EXISTS (
                          SELECT 1 FROM entity_role_overrides ero
                          WHERE ero.preference = 'block' AND (
                              (ero.role = 'producer' AND EXISTS (
                                  SELECT 1 FROM candidate_producer_credits cpc
                                  WHERE cpc.candidate_id = c.id AND cpc.entity_id = ero.entity_id
                              )) OR
                              (ero.role = 'selector' AND EXISTS (
                                  SELECT 1 FROM candidate_evidence ce
                                  JOIN source_selectors ss ON ss.source_set_id = ce.source_set_id
                                  WHERE ce.candidate_id = c.id AND ss.entity_id = ero.entity_id
                              ))
                          )
                      )
                    GROUP BY c.id
                    ORDER BY r.updated_at DESC, r.event_id DESC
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
                           tm.tidal_url, tm.album_art_url, tm.match_score AS tidal_match_score,
                           sm.soundcloud_track_id, sm.soundcloud_account
                    FROM candidate_tracks c
                    JOIN discoveries d ON d.candidate_id = c.id
                    LEFT JOIN evaluations e ON e.candidate_id = c.id
                     LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                     LEFT JOIN candidate_reviews r ON r.candidate_id = c.id AND r.state != 'pending'
                     LEFT JOIN candidate_collection_matches cm ON cm.candidate_id = c.id
                     LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                     LEFT JOIN soundcloud_matches sm ON sm.candidate_id = c.id
                     WHERE e.id IS NULL
                       AND l.id IS NULL
                       AND cm.candidate_id IS NULL
                       AND r.candidate_id IS NULL
                       AND LOWER(TRIM(c.title)) != 'id'
                       AND NOT EXISTS (
                           SELECT 1 FROM entity_role_overrides ero
                           WHERE ero.preference = 'block' AND (
                               (ero.role = 'producer' AND EXISTS (
                                   SELECT 1 FROM candidate_producer_credits cpc
                                   WHERE cpc.candidate_id = c.id AND cpc.entity_id = ero.entity_id
                               )) OR
                               (ero.role = 'selector' AND EXISTS (
                                   SELECT 1 FROM candidate_evidence ce
                                   JOIN source_selectors ss ON ss.source_set_id = ce.source_set_id
                                   WHERE ce.candidate_id = c.id AND ss.entity_id = ero.entity_id
                               ))
                           )
                       )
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
                    LEFT JOIN candidate_collection_matches cm ON cm.candidate_id = c.id
                    WHERE e.approved = 0 AND l.id IS NULL AND cm.candidate_id IS NULL
                      AND NOT EXISTS (
                          SELECT 1 FROM candidate_reviews r
                          WHERE r.candidate_id = c.id AND r.state != 'pending'
                      )
                      AND LOWER(TRIM(c.title)) != 'id'
                      AND NOT EXISTS (
                          SELECT 1 FROM entity_role_overrides ero
                          WHERE ero.preference = 'block' AND (
                              (ero.role = 'producer' AND EXISTS (
                                  SELECT 1 FROM candidate_producer_credits cpc
                                  WHERE cpc.candidate_id = c.id AND cpc.entity_id = ero.entity_id
                              )) OR
                              (ero.role = 'selector' AND EXISTS (
                                  SELECT 1 FROM candidate_evidence ce
                                  JOIN source_selectors ss ON ss.source_set_id = ce.source_set_id
                                  WHERE ce.candidate_id = c.id AND ss.entity_id = ero.entity_id
                              ))
                          )
                      )
                    GROUP BY c.id
                    ORDER BY e.fallback DESC, e.evaluated_at DESC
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
                SELECT COALESCE(sf.name, d.source) AS source,
                       COALESCE(ss.raw_url, d.source_url) AS source_url,
                       COALESCE(ce.raw_context_json, d.context_json) AS context_json,
                       COALESCE(ce.observed_at, d.discovered_at) AS discovered_at
                FROM discoveries d
                LEFT JOIN candidate_evidence ce ON ce.discovery_id = d.id
                LEFT JOIN source_sets ss ON ss.id = ce.source_set_id
                LEFT JOIN source_families sf ON sf.id = ss.source_family_id
                WHERE d.candidate_id = ? {recent_filter.replace("discovered_at", "d.discovered_at")}
                ORDER BY d.discovered_at DESC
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
        matched_remixers = match_title_credits(
            title, self.db.library.top_affinity_artists(ensure_projection=False)
        )
        circulation = self.candidate_circulation(candidate_id, recent_days=recent_days)
        normalized_selectors = [
            str(row["name"])
            for row in cast(list[dict[str, object]], circulation.pop("selector_rows"))
        ]
        return {
            "set_count": circulation["distinct_sets"],
            "selectors": normalized_selectors,
            "selectors_summary": compact_unique(normalized_selectors),
            "tracklists": [{"title": t, "url": u} for t, u in tracklist_map.items()],
            "tracklist_titles": list(tracklist_map.keys()),
            "tracklist_titles_summary": compact_unique(list(tracklist_map.keys())),
            "genres": genres,
            "genres_summary": compact_unique(genres),
            "recent_contexts": contexts,
            "matched_remixers": [match.__dict__ for match in matched_remixers],
            "matched_remixers_summary": compact_unique(
                [f"{match.matched_artist} {match.credit_type}" for match in matched_remixers]
            ),
            "circulation": circulation,
        }

    def candidate_circulation(
        self, candidate_id: int, recent_days: int | None = None, half_life_days: int = 45
    ) -> dict[str, object]:
        """Aggregate circulation only from normalized source evidence."""
        cutoff = _cutoff_iso(recent_days)
        recent_filter = "AND ce.observed_at >= ?" if cutoff else ""
        params: tuple[object, ...] = (candidate_id, cutoff) if cutoff else (candidate_id,)
        with self.connect() as conn:
            sets = conn.execute(
                f"""
                SELECT ss.id, ss.canonical_url, ss.raw_url, ss.raw_title,
                       sf.name AS source_family,
                       sf.canonical_name AS canonical_family, ss.first_seen_at, ss.last_seen_at,
                       ss.parser_method, ss.parser_version, ss.verification_status
                FROM candidate_evidence ce
                JOIN source_sets ss ON ss.id = ce.source_set_id
                JOIN source_families sf ON sf.id = ss.source_family_id
                WHERE ce.candidate_id = ? AND ce.verification_status != 'rejected'
                  AND ss.verification_status != 'rejected' {recent_filter}
                GROUP BY ss.id
                ORDER BY ss.first_seen_at, sf.canonical_name, ss.canonical_url
                """,
                params,
            ).fetchall()
            selector_rows = conn.execute(
                f"""
                SELECT e.id, e.name,
                       MAX(CASE WHEN ss.verification_status = 'verified' THEN 1 ELSE 0 END) AS verified
                FROM candidate_evidence ce
                JOIN source_selectors ss ON ss.source_set_id = ce.source_set_id
                JOIN entities e ON e.id = ss.entity_id
                WHERE ce.candidate_id = ? AND ce.verification_status != 'rejected'
                  AND ss.verification_status != 'rejected' {recent_filter}
                GROUP BY e.id, e.name
                ORDER BY e.canonical_name
                """,
                params,
            ).fetchall()
        now = datetime.now(UTC)
        family_counts: dict[str, int] = {}
        weighted_sets = 0.0
        for row in sets:
            family = str(row["canonical_family"])
            family_counts[family] = family_counts.get(family, 0) + 1
            observed = datetime.fromisoformat(str(row["last_seen_at"]).replace("Z", "+00:00"))
            if observed.tzinfo is None:
                observed = observed.replace(tzinfo=UTC)
            age_days = max(0.0, (now - observed).total_seconds() / 86400)
            weighted_sets += pow(0.5, age_days / half_life_days)
        distinct_sets = len(sets)
        distinct_selectors = len(selector_rows)
        verified_selectors = sum(int(row["verified"]) for row in selector_rows)
        families = len(family_counts)
        concentration = (
            max(family_counts.values(), default=0) / distinct_sets if distinct_sets else 0.0
        )
        if distinct_sets >= 8 or weighted_sets >= 6:
            band = "saturated"
        elif distinct_sets >= 4 and verified_selectors >= 2:
            band = "current"
        elif distinct_sets >= 2 or verified_selectors >= 1:
            band = "supported"
        else:
            band = "emerging"
        source_sets = [
            {
                "source_set_id": int(row["id"]),
                "source_family": row["source_family"],
                "canonical_url": row["canonical_url"],
                "raw_url": row["raw_url"],
                "title": row["raw_title"],
                "first_seen_at": row["first_seen_at"],
                "last_seen_at": row["last_seen_at"],
                "parser_method": row["parser_method"],
                "parser_version": row["parser_version"],
                "verification_status": row["verification_status"],
            }
            for row in sets
        ]
        return {
            "version": "candidate-circulation-v1",
            "band_version": "circulation-bands-v1",
            "band": band,
            "distinct_sets": distinct_sets,
            "distinct_selectors": distinct_selectors,
            "verified_selectors": verified_selectors,
            "distinct_source_families": families,
            "source_family_concentration": round(concentration, 4),
            "first_seen_at": min((str(row["first_seen_at"]) for row in sets), default=None),
            "last_seen_at": max((str(row["last_seen_at"]) for row in sets), default=None),
            "time_weighted_sets": round(weighted_sets, 4),
            "half_life_days": half_life_days,
            "availability": {
                "status": "present" if sets else "missing",
                "reason": None if sets else "No non-rejected normalized source-set evidence.",
            },
            "source_sets": source_sets,
            "source_families": sorted({str(row["source_family"]) for row in sets}),
            "selector_rows": selector_rows,
        }

    def save_evaluation(
        self,
        candidate_id: int,
        decision: CurationDecision,
        cohort_id: int | None = None,
        attempt_id: int | None = None,
    ) -> None:
        evaluated_at = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            self._save_evaluation(
                conn,
                candidate_id,
                decision,
                cohort_id,
                attempt_id,
                evaluated_at,
            )

    def _save_evaluation(
        self,
        conn: sqlite3.Connection,
        candidate_id: int,
        decision: CurationDecision,
        cohort_id: int | None,
        attempt_id: int | None,
        evaluated_at: str,
    ) -> None:
        conn.execute(
            """
                INSERT INTO evaluation_history (
                    candidate_id, cohort_id, attempt_id, approved, score, rank, reason,
                    tags_json, risk_flags_json, scorecard_json, prompt_version, model_id,
                    ordering_rationale, material_deviations_json, fallback, evaluated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
            (
                candidate_id,
                cohort_id,
                attempt_id,
                int(decision.approved),
                decision.score,
                decision.rank,
                decision.reason,
                json.dumps(decision.tags),
                json.dumps(decision.risk_flags),
                json.dumps(decision.scorecard, sort_keys=True),
                decision.prompt_version,
                decision.model_id,
                decision.ordering_rationale,
                json.dumps(decision.material_deviations),
                int(decision.fallback),
                evaluated_at,
            ),
        )
        conn.execute(
            """
                INSERT INTO evaluations (
                    candidate_id, approved, score, reason, tags_json, risk_flags_json,
                    scorecard_json, prompt_version, model_id, cohort_id, attempt_id, cohort_rank,
                    ordering_rationale, material_deviations_json, fallback, evaluated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(candidate_id) DO UPDATE SET
                    approved=excluded.approved,
                    score=excluded.score,
                    reason=excluded.reason,
                    tags_json=excluded.tags_json,
                    risk_flags_json=excluded.risk_flags_json,
                    scorecard_json=excluded.scorecard_json,
                    prompt_version=excluded.prompt_version,
                    model_id=excluded.model_id,
                    cohort_id=excluded.cohort_id,
                    attempt_id=excluded.attempt_id,
                    cohort_rank=excluded.cohort_rank,
                    ordering_rationale=excluded.ordering_rationale,
                    material_deviations_json=excluded.material_deviations_json,
                    fallback=excluded.fallback,
                    evaluated_at=excluded.evaluated_at
                """,
            (
                candidate_id,
                int(decision.approved),
                decision.score,
                decision.reason,
                json.dumps(decision.tags),
                json.dumps(decision.risk_flags),
                json.dumps(decision.scorecard, sort_keys=True),
                decision.prompt_version,
                decision.model_id,
                cohort_id,
                attempt_id,
                decision.rank,
                decision.ordering_rationale,
                json.dumps(decision.material_deviations),
                int(decision.fallback),
                evaluated_at,
            ),
        )

    def candidate_scorecard(
        self,
        candidate_id: int,
        signal: dict[str, object],
        artist_priority: float,
        feedback: dict[str, int],
        taste_profile: dict[str, int] | None = None,
    ) -> dict[str, object]:
        """Build stable evidence for LLM scoring; it does not assign the final score."""
        with self.connect() as conn:
            producers = conn.execute(
                """
                SELECT e.id, e.name, cpc.credit_type, re.state, re.score,
                       re.projection_version, re.evidence_json
                FROM candidate_producer_credits cpc
                JOIN entities e ON e.id = cpc.entity_id
                LEFT JOIN entity_role_evidence re
                  ON re.entity_id = cpc.entity_id AND re.role = 'producer'
                WHERE cpc.candidate_id = ?
                ORDER BY COALESCE(re.score, 0) DESC, e.canonical_name, cpc.credit_type
                """,
                (candidate_id,),
            ).fetchall()
            selectors = conn.execute(
                """
                SELECT DISTINCT e.id, e.name, re.state, re.score,
                       re.projection_version, re.evidence_json
                FROM candidate_evidence ce
                JOIN source_selectors ss ON ss.source_set_id = ce.source_set_id
                JOIN entities e ON e.id = ss.entity_id
                LEFT JOIN entity_role_evidence re
                  ON re.entity_id = ss.entity_id AND re.role = 'selector'
                WHERE ce.candidate_id = ?
                ORDER BY COALESCE(re.score, 0) DESC, e.canonical_name
                """,
                (candidate_id,),
            ).fetchall()
        taste_profile = taste_profile or {
            "familiarity": 50,
            "selector_trust": 50,
            "exposure": 50,
            "freshness": 50,
        }
        circulation = cast(dict[str, object], signal["circulation"])
        source_sets = cast(list[dict[str, object]], circulation.pop("source_sets"))
        source_families = cast(list[str], circulation.pop("source_families"))
        producer_evidence: dict[int, dict[str, object]] = {}
        for row in producers:
            entity_id = int(row["id"])
            raw_evidence = json.loads(str(row["evidence_json"] or "{}"))
            evidence = cast(dict[str, Any], raw_evidence)
            planning_score = float(row["score"]) if row["score"] is not None else None
            evidence_score = evidence.get("evidence_score")
            if evidence_score is None and planning_score is not None:
                evidence_score = max(
                    0.0,
                    min(100.0, planning_score - float(evidence.get("preference_points", 0))),
                )
            entry = producer_evidence.setdefault(
                entity_id,
                {
                    "entity_id": entity_id,
                    "name": row["name"],
                    "state": row["state"],
                    "score": float(evidence_score) if evidence_score is not None else None,
                    "planning_score": planning_score,
                    "preference_points": float(evidence.get("preference_points", 0)),
                    "projection_version": row["projection_version"],
                    "preference": evidence.get("preference", "default"),
                    "availability": {
                        "status": "present" if row["projection_version"] else "missing",
                        "reason": None
                        if row["projection_version"]
                        else "No producer projection evidence.",
                    },
                    "candidate_credit_roles": [],
                    "evidence": evidence,
                },
            )
            roles = entry["candidate_credit_roles"]
            if isinstance(roles, list) and row["credit_type"] not in roles:
                roles.append(row["credit_type"])
        producer_rows = sorted(
            producer_evidence.values(),
            key=lambda row: (-float(str(row["score"] or 0)), str(row["name"]).casefold()),
        )
        producer_scores = [
            float(str(row["score"])) for row in producer_rows if row["score"] is not None
        ]
        aggregate_score = round(max(producer_scores, default=0.0), 2)
        selector_rows: list[dict[str, object]] = []
        for row in selectors:
            evidence = json.loads(str(row["evidence_json"] or "{}"))
            planning_score = float(row["score"]) if row["score"] is not None else None
            evidence_score = evidence.get("evidence_score")
            if evidence_score is None and planning_score is not None:
                evidence_score = max(
                    0.0,
                    min(100.0, planning_score - float(evidence.get("preference_points", 0))),
                )
            selector_rows.append(
                {
                    "entity_id": int(row["id"]),
                    "name": row["name"],
                    "state": row["state"],
                    "score": float(evidence_score) if evidence_score is not None else None,
                    "planning_score": planning_score,
                    "preference_points": float(evidence.get("preference_points", 0)),
                    "projection_version": row["projection_version"],
                    "evidence": evidence,
                    "preference": evidence.get("preference", "default"),
                    "availability": {
                        "status": "present" if row["projection_version"] else "missing",
                        "reason": None
                        if row["projection_version"]
                        else "No selector projection evidence; no baseline score applied.",
                    },
                }
            )
        posture = exposure_posture(taste_profile["exposure"])
        exposure = {
            **posture,
            "circulation_band": circulation["band"],
        }
        preferences = {
            "producers": {str(row["entity_id"]): row["preference"] for row in producer_rows},
            "selectors": {str(row["entity_id"]): row["preference"] for row in selector_rows},
        }
        scorecard = CandidateScorecard.model_validate(
            {
                "policy_version": "2026-07-role-evidence-v2",
                "eligibility": {
                    "eligible": True,
                    "owned": False,
                    "blocked": False,
                    "filtered_before_llm": True,
                },
                "producer_evidence_availability": {
                    "status": "present" if producer_rows else "missing",
                    "reason": None if producer_rows else "No normalized producer credit evidence.",
                },
                "producers": producer_rows,
                "producer_affinity": {
                    "score": min(100.0, aggregate_score),
                    "aggregation": "maximum producer score; collaborators cannot increase the aggregate",
                    "legacy_artist_priority_diagnostic": round(artist_priority, 1),
                },
                "selector_evidence_availability": {
                    "status": "present" if selector_rows else "missing",
                    "reason": None if selector_rows else "No normalized selector evidence.",
                },
                "selectors": selector_rows,
                "circulation": circulation,
                "exposure": exposure,
                "feedback": feedback,
                "provenance": {
                    "source_families": source_families,
                    "source_sets": source_sets,
                    "parser_versions": sorted({str(row["parser_version"]) for row in source_sets}),
                    "verification_statuses": sorted(
                        {str(row["verification_status"]) for row in source_sets}
                    ),
                    "availability": circulation["availability"],
                },
                "preferences": preferences,
                "taste_profile": taste_profile,
            }
        )
        return scorecard.model_dump(mode="json")

    def candidate_has_blocked_role(self, candidate_id: int) -> bool:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT 1
                FROM entity_role_overrides ero
                WHERE ero.preference = 'block' AND (
                    (ero.role = 'producer' AND EXISTS (
                        SELECT 1 FROM candidate_artists ca
                        WHERE ca.candidate_id = ? AND ca.entity_id = ero.entity_id
                    )) OR
                    (ero.role = 'selector' AND EXISTS (
                        SELECT 1 FROM discoveries d JOIN discovery_selectors ds ON ds.discovery_id = d.id
                        WHERE d.candidate_id = ? AND ds.entity_id = ero.entity_id
                    ))
                ) LIMIT 1
                """,
                (candidate_id, candidate_id),
            ).fetchone()
        return row is not None

    def create_curation_cohort(
        self, run_id: int | None, payloads: list[CandidatePayload], max_size: int
    ) -> int:
        now = datetime.now(UTC).isoformat()
        policy_hash = sha256(b"cohort_ranker_v1").hexdigest()
        scorecard_schema_hash = sha256(
            json.dumps(
                CandidateScorecard.model_json_schema(),
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO curation_cohorts (
                    run_id, contract_version, status, max_size, policy_version,
                    policy_hash, scorecard_schema_version, scorecard_schema_hash,
                    queue_capacity, shadow, created_at
                ) VALUES (
                    ?, 'closed-cohort-v1', 'open', ?, 'cohort_ranker_v1',
                    ?, 'candidate-scorecard-v1', ?, ?, 0, ?
                )
                """,
                (
                    run_id,
                    max_size,
                    policy_hash,
                    scorecard_schema_hash,
                    max_size,
                    now,
                ),
            )
            if cursor.lastrowid is None:
                raise RuntimeError("Failed to create curation cohort")
            cohort_id = cursor.lastrowid
            for position, payload in enumerate(payloads, start=1):
                conn.execute(
                    """
                    INSERT INTO curation_cohort_members (
                        cohort_id, candidate_id, input_position, scorecard_json, created_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        cohort_id,
                        payload.candidate_id,
                        position,
                        json.dumps(payload.scorecard, sort_keys=True),
                        now,
                    ),
                )
            return cohort_id

    def run_has_curation_cohort(self, run_id: int) -> bool:
        with self.connect() as conn:
            return (
                conn.execute(
                    "SELECT 1 FROM curation_cohorts WHERE run_id = ? LIMIT 1", (run_id,)
                ).fetchone()
                is not None
            )

    def start_curation_attempt(self, cohort_id: int, provider: str, model_id: str | None) -> int:
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            cohort = conn.execute(
                "SELECT policy_version FROM curation_cohorts WHERE id = ?",
                (cohort_id,),
            ).fetchone()
            if cohort is None:
                raise ValueError("Curation cohort not found")
            number = int(
                conn.execute(
                    "SELECT COALESCE(MAX(attempt_number), 0) + 1 FROM curation_attempts WHERE cohort_id = ?",
                    (cohort_id,),
                ).fetchone()[0]
            )
            cursor = conn.execute(
                """
                INSERT INTO curation_attempts (
                    cohort_id, attempt_number, provider, model_id, policy_version,
                    status, created_at
                ) VALUES (?, ?, ?, ?, ?, 'started', ?)
                """,
                (
                    cohort_id,
                    number,
                    provider,
                    model_id,
                    cohort["policy_version"],
                    now,
                ),
            )
            if cursor.lastrowid is None:
                raise RuntimeError("Failed to create curation attempt")
            return cursor.lastrowid

    def finish_curation_attempt(
        self,
        cohort_id: int,
        attempt_id: int,
        decisions: dict[int, CurationDecision],
        *,
        status: str,
        error: str | None = None,
    ) -> None:
        now = datetime.now(UTC).isoformat()
        fallback = status == "fallback"
        response = {
            str(candidate_id): decision.model_dump(mode="json")
            for candidate_id, decision in decisions.items()
        }
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE curation_attempts
                SET status=?, fallback=?, error=?, response_json=?, completed_at=?
                WHERE id=? AND cohort_id=?
                """,
                (
                    status,
                    int(fallback),
                    error,
                    json.dumps(response, sort_keys=True),
                    now,
                    attempt_id,
                    cohort_id,
                ),
            )
            for candidate_id, decision in decisions.items():
                if decision.rank is None:
                    raise ValueError("Persisted cohort decisions require a rank")
                conn.execute(
                    """
                    INSERT INTO curation_rank_history (
                        cohort_id, attempt_id, candidate_id, rank, score, ordering_rationale,
                        material_deviations_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cohort_id,
                        attempt_id,
                        candidate_id,
                        decision.rank,
                        decision.score,
                        decision.ordering_rationale,
                        json.dumps(decision.material_deviations),
                        now,
                    ),
                )
            if status in {"completed", "fallback"}:
                conn.execute(
                    """
                    UPDATE curation_cohorts SET status=?, completed_at=? WHERE id=?
                    """,
                    ("fallback" if fallback else "completed", now, cohort_id),
                )

    def complete_curation_attempt(
        self,
        cohort_id: int,
        attempt_id: int,
        decisions: dict[int, CurationDecision],
        *,
        fallback: bool,
    ) -> None:
        """Atomically persist a successful attempt, its evaluations, and cohort completion."""
        now = datetime.now(UTC).isoformat()
        status = "fallback" if fallback else "completed"
        response = {
            str(candidate_id): decision.model_dump(mode="json")
            for candidate_id, decision in decisions.items()
        }
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE curation_attempts
                SET status=?, fallback=?, error=NULL, response_json=?, completed_at=?
                WHERE id=? AND cohort_id=?
                """,
                (
                    status,
                    int(fallback),
                    json.dumps(response, sort_keys=True),
                    now,
                    attempt_id,
                    cohort_id,
                ),
            )
            for candidate_id, decision in decisions.items():
                if decision.rank is None:
                    raise ValueError("Persisted cohort decisions require a rank")
                conn.execute(
                    """
                    INSERT INTO curation_rank_history (
                        cohort_id, attempt_id, candidate_id, rank, score, ordering_rationale,
                        material_deviations_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cohort_id,
                        attempt_id,
                        candidate_id,
                        decision.rank,
                        decision.score,
                        decision.ordering_rationale,
                        json.dumps(decision.material_deviations),
                        now,
                    ),
                )
                self._save_evaluation(
                    conn,
                    candidate_id,
                    decision,
                    cohort_id,
                    attempt_id,
                    now,
                )
            conn.execute(
                """
                UPDATE curation_cohorts SET status=?, completed_at=? WHERE id=?
                """,
                (status, now, cohort_id),
            )

    def fail_curation_cohort(self, cohort_id: int) -> None:
        """Close a cohort that cannot produce a complete persisted evaluation set."""
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE curation_cohorts
                SET status='failed', completed_at=?
                WHERE id=? AND status='open'
                """,
                (datetime.now(UTC).isoformat(), cohort_id),
            )

    def candidate_report_rows(
        self,
        status: str,
        limit: int,
        offset: int = 0,
        recent_days: int | None = None,
        artists_filter: list[str] | None = None,
        selectors_filter: list[str] | None = None,
        genres_filter: list[str] | None = None,
    ) -> list[sqlite3.Row]:
        where_clauses = [
            "l.id IS NULL",
            "r.candidate_id IS NULL",
            "LOWER(TRIM(c.title)) != 'id'",
            "NOT EXISTS (SELECT 1 FROM entity_role_overrides ero WHERE ero.preference = 'block' AND ((ero.role = 'producer' AND EXISTS (SELECT 1 FROM candidate_producer_credits cpc WHERE cpc.candidate_id = c.id AND cpc.entity_id = ero.entity_id)) OR (ero.role = 'selector' AND EXISTS (SELECT 1 FROM candidate_evidence ce JOIN source_selectors ss ON ss.source_set_id = ce.source_set_id WHERE ce.candidate_id = c.id AND ss.entity_id = ero.entity_id))))",
        ]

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

        params_list.append(limit)
        params_list.append(offset)

        where_str = " AND ".join(where_clauses)

        with self.connect() as conn:
            return list(
                conn.execute(
                    f"""
                    SELECT c.id, c.artist, c.title, c.canonical_key, c.genre, COUNT(d.id) AS discoveries,
                           COUNT(DISTINCT d.source_url) AS sets,
                           MAX(d.discovered_at) AS last_discovered_at,
                            e.approved, e.score, e.reason, e.tags_json, e.risk_flags_json,
                             e.scorecard_json, e.evaluated_at, e.cohort_rank,
                             e.ordering_rationale, e.material_deviations_json,
                             e.prompt_version, e.model_id, e.fallback,
                           tm.tidal_track_id, tm.tidal_artist, tm.tidal_title,
                           tm.tidal_url, tm.album_art_url, tm.match_score AS tidal_match_score,
                           sm.soundcloud_track_id, sm.soundcloud_account
                    FROM candidate_tracks c
                    JOIN discoveries d ON d.candidate_id = c.id
                                     {recent_join_filter}
                    LEFT JOIN evaluations e ON e.candidate_id = c.id
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    LEFT JOIN soundcloud_matches sm ON sm.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                    LEFT JOIN candidate_reviews r ON r.candidate_id = c.id AND r.state != 'pending'
                    WHERE {where_str}
                    GROUP BY c.id
                    ORDER BY CASE WHEN e.cohort_rank IS NULL THEN 1 ELSE 0 END,
                             e.cohort_rank ASC,
                             e.score DESC,
                             e.evaluated_at DESC,
                             c.canonical_key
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
                           tm.tidal_url, tm.album_art_url, tm.match_score AS tidal_match_score,
                           sm.soundcloud_track_id, sm.soundcloud_account
                    FROM candidate_tracks c
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    LEFT JOIN soundcloud_matches sm ON sm.candidate_id = c.id
                    WHERE c.id IN ({placeholders})
                    ORDER BY c.updated_at DESC, c.artist, c.title
                    """,
                    tuple(candidate_ids),
                )
            )
