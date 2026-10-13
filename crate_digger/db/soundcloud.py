import sqlite3
from datetime import UTC, datetime, timedelta

from crate_digger.db.base import BaseRepository
from crate_digger.db.utils import _cutoff_iso


class SoundCloudRepository(BaseRepository):
    """Persistence and queue scoping for source-assisted SoundCloud matches."""

    def lookup_rows(self, candidate_ids: list[int]) -> list[sqlite3.Row]:
        if not candidate_ids:
            return []
        placeholders = ",".join("?" for _ in candidate_ids)
        with self.connect() as conn:
            return list(
                conn.execute(
                    f"""
                    SELECT c.id, c.artist, c.title, tm.tidal_track_id,
                           sm.soundcloud_track_id, r.source_url, r.source_item_id
                    FROM candidate_tracks c
                    JOIN candidate_media_references r
                      ON r.candidate_id = c.id AND r.provider = 'soundcloud'
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    LEFT JOIN soundcloud_matches sm ON sm.candidate_id = c.id
                    WHERE c.id IN ({placeholders})
                      AND tm.candidate_id IS NULL AND sm.candidate_id IS NULL
                    ORDER BY c.id, r.observed_at DESC, r.source_url
                    """,
                    tuple(candidate_ids),
                )
            )

    def save_reference(self, candidate_id: int, source_url: str, source_item_id: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO candidate_media_references (
                    candidate_id, provider, source_url, source_item_id, observed_at
                ) VALUES (?, 'soundcloud', ?, ?, ?)
                ON CONFLICT(candidate_id, provider, source_url) DO UPDATE SET
                    source_item_id=excluded.source_item_id,
                    observed_at=excluded.observed_at
                """,
                (candidate_id, source_url, source_item_id, datetime.now(UTC).isoformat()),
            )

    def can_attempt(self, candidate_id: int, cooldown_days: int) -> bool:
        if cooldown_days <= 0:
            return True
        with self.connect() as conn:
            row = conn.execute(
                "SELECT last_attempted_at FROM soundcloud_search_attempts WHERE candidate_id = ?",
                (candidate_id,),
            ).fetchone()
        if not row:
            return True
        attempted = datetime.fromisoformat(row["last_attempted_at"])
        if attempted.tzinfo is None:
            attempted = attempted.replace(tzinfo=UTC)
        return datetime.now(UTC) - attempted > timedelta(days=cooldown_days)

    def save_attempt(self, candidate_id: int, attempted_at: str | None = None) -> str:
        attempted_at = attempted_at or datetime.now(UTC).isoformat()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO soundcloud_search_attempts (candidate_id, last_attempted_at)
                VALUES (?, ?)
                ON CONFLICT(candidate_id) DO UPDATE SET
                    last_attempted_at=excluded.last_attempted_at
                """,
                (candidate_id, attempted_at),
            )
        return attempted_at

    def save_match(
        self,
        candidate_id: int,
        track_id: str,
        account: str | None,
        duration_seconds: int | None,
        source_url: str,
    ) -> None:
        now = self.save_attempt(candidate_id)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO soundcloud_matches (
                    candidate_id, soundcloud_track_id, soundcloud_account,
                    duration_seconds, source_url, resolved_at, last_attempted_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(candidate_id) DO UPDATE SET
                    soundcloud_track_id=excluded.soundcloud_track_id,
                    soundcloud_account=excluded.soundcloud_account,
                    duration_seconds=excluded.duration_seconds,
                    source_url=excluded.source_url,
                    resolved_at=excluded.resolved_at,
                    last_attempted_at=excluded.last_attempted_at
                """,
                (candidate_id, track_id, account, duration_seconds, source_url, now, now),
            )

    def current_queue_candidates(self, recent_days: int | None = None) -> list[sqlite3.Row]:
        cutoff = _cutoff_iso(recent_days)
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT DISTINCT c.id, c.artist, c.title, c.canonical_key, d.source_url,
                           ce.raw_artist, ce.raw_title
                    FROM candidate_tracks c
                    JOIN evaluations e ON e.candidate_id = c.id AND e.approved = 1
                    JOIN discoveries d ON d.candidate_id = c.id
                    JOIN candidate_evidence ce ON ce.discovery_id = d.id
                    LEFT JOIN candidate_reviews cr
                      ON cr.candidate_id = c.id AND cr.state != 'pending'
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    LEFT JOIN soundcloud_matches sm ON sm.candidate_id = c.id
                    WHERE cr.candidate_id IS NULL
                      AND tm.candidate_id IS NULL AND sm.candidate_id IS NULL
                      AND d.source = '1001tracklists'
                      AND (? IS NULL OR d.discovered_at >= ?)
                    ORDER BY d.source_url, c.id
                    """,
                    (cutoff, cutoff),
                )
            )
