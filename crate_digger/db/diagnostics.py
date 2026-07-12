from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from crate_digger.db import Database


APPLICATION_TABLES = (
    "anchor_artists",
    "anchor_search_checks",
    "artist_scores",
    "candidate_artists",
    "candidate_collection_matches",
    "candidate_evidence",
    "candidate_producer_credits",
    "candidate_tracks",
    "discoveries",
    "discovery_selectors",
    "collection_producer_credits",
    "entities",
    "entity_role_overrides",
    "entity_role_evidence",
    "entity_roles",
    "evaluations",
    "feedback_events",
    "library_tracks",
    "playlist_entries",
    "rekordbox_imports",
    "rekordbox_tracks",
    "report_snapshots",
    "run_candidates",
    "runs",
    "source_families",
    "source_selectors",
    "source_sets",
    "tidal_matches",
    "tidal_search_attempts",
)


class DiagnosticsRepository:
    """Read-only baseline diagnostics for migration and fixture verification."""

    def __init__(self, db: Database):
        self.db = db

    def snapshot(self) -> dict[str, Any]:
        with self.db.connect_read_only() as conn:
            available_tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            tables = {
                table: conn.execute(f"SELECT COUNT(*) AS count FROM {table}").fetchone()["count"]
                for table in APPLICATION_TABLES
                if table in available_tables
            }
            return {
                "tables": tables,
                "rekordbox": dict(
                    conn.execute(
                        """
                        SELECT COUNT(*) AS tracks,
                               COUNT(DISTINCT canonical_artist) AS parsed_artists,
                               SUM(CASE WHEN play_count > 0 THEN 1 ELSE 0 END) AS played_tracks,
                               SUM(CASE WHEN rating > 0 THEN 1 ELSE 0 END) AS rated_tracks
                        FROM rekordbox_tracks
                        """
                    ).fetchone()
                ),
                "roles": [
                    dict(row)
                    for row in conn.execute(
                        """
                        SELECT role, source, COUNT(*) AS count
                        FROM entity_roles
                        GROUP BY role, source
                        ORDER BY role, source
                        """
                    )
                ],
                "producer_credits": [
                    dict(row)
                    for row in conn.execute(
                        """
                        SELECT role, COUNT(*) AS count
                        FROM candidate_artists
                        GROUP BY role
                        ORDER BY role
                        """
                    )
                ],
                "preferences": [
                    dict(row)
                    for row in conn.execute(
                        """
                        SELECT role, preference, COUNT(*) AS count
                        FROM entity_role_overrides
                        GROUP BY role, preference
                        ORDER BY role, preference
                        """
                    )
                ],
                "adoptions": conn.execute(
                    "SELECT COUNT(*) AS count FROM candidate_collection_matches"
                ).fetchone()["count"],
                "feedback_states": [
                    dict(row)
                    for row in conn.execute(
                        """
                        SELECT direction, source, COUNT(*) AS count
                        FROM feedback_events
                        GROUP BY direction, source
                        ORDER BY direction, source
                        """
                    )
                ],
                "queue": dict(
                    conn.execute(
                        """
                        SELECT SUM(CASE WHEN e.id IS NULL THEN 1 ELSE 0 END) AS pending,
                               SUM(CASE WHEN e.approved = 1 THEN 1 ELSE 0 END) AS approved,
                               SUM(CASE WHEN e.approved = 0 THEN 1 ELSE 0 END) AS rejected
                        FROM candidate_tracks c
                        LEFT JOIN evaluations e ON e.candidate_id = c.id
                        """
                    ).fetchone()
                ),
                "evidence": self.db.evidence.health(),
                "not_yet_available": ["versioned exposure distribution"],
                "integrity": {
                    "quick_check": conn.execute("PRAGMA quick_check").fetchone()[0],
                    "foreign_key_violations": len(
                        conn.execute("PRAGMA foreign_key_check").fetchall()
                    ),
                },
            }
