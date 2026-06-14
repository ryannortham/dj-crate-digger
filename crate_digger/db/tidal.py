import sqlite3
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from crate_digger.db.base import BaseRepository

if TYPE_CHECKING:
    pass


class TidalRepository(BaseRepository):
    def tidal_lookup_rows(self, candidate_ids: list[int]) -> list[sqlite3.Row]:
        return [
            row
            for row in self.db.candidates.candidate_rows_by_ids(candidate_ids)
            if not row["tidal_track_id"]
        ]

    def delete_tidal_match(self, candidate_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM tidal_matches WHERE candidate_id = ?", (candidate_id,))

    def save_tidal_search_attempt(self, candidate_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO tidal_search_attempts (candidate_id, last_attempted_at)
                VALUES (?, ?)
                ON CONFLICT(candidate_id) DO UPDATE SET last_attempted_at=excluded.last_attempted_at
                """,
                (candidate_id, datetime.now(UTC).isoformat()),
            )

    def can_search_tidal(self, candidate_id: int, cooldown_days: int) -> bool:
        if cooldown_days <= 0:
            return True
        with self.connect() as conn:
            row = conn.execute(
                "SELECT last_attempted_at FROM tidal_search_attempts WHERE candidate_id = ?",
                (candidate_id,),
            ).fetchone()
            if not row:
                return True
            last_attempted_at = datetime.fromisoformat(row["last_attempted_at"])
            if last_attempted_at.tzinfo is None:
                last_attempted_at = last_attempted_at.replace(tzinfo=UTC)
            return datetime.now(UTC) - last_attempted_at > timedelta(days=cooldown_days)

    def clear_tidal_search_attempts(self, candidate_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "DELETE FROM tidal_search_attempts WHERE candidate_id = ?",
                (candidate_id,),
            )

    def save_tidal_match(
        self,
        candidate_id: int,
        tidal_track_id: str,
        tidal_artist: str,
        tidal_title: str,
        tidal_url: str,
        album_art_url: str | int | None = None,
        match_score: int = 0,
    ) -> None:
        # Backward compatibility: older call sites passed `match_score` as the
        # sixth positional argument before album art support was added.
        if isinstance(album_art_url, int):
            match_score = album_art_url
            album_art_url = None
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO tidal_matches (
                    candidate_id, tidal_track_id, tidal_artist, tidal_title,
                    tidal_url, album_art_url, match_score, matched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(candidate_id) DO UPDATE SET
                    tidal_track_id=excluded.tidal_track_id,
                    tidal_artist=excluded.tidal_artist,
                    tidal_title=excluded.tidal_title,
                    tidal_url=excluded.tidal_url,
                    album_art_url=excluded.album_art_url,
                    match_score=excluded.match_score,
                    matched_at=excluded.matched_at
                """,
                (
                    candidate_id,
                    tidal_track_id,
                    tidal_artist,
                    tidal_title,
                    tidal_url,
                    album_art_url,
                    match_score,
                    datetime.now(UTC).isoformat(),
                ),
            )

    def save_playlist_entry(self, candidate_id: int, tidal_track_id: str, playlist_id: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO playlist_entries (
                    candidate_id, tidal_track_id, playlist_id, added_at
                ) VALUES (?, ?, ?, ?)
                """,
                (candidate_id, tidal_track_id, playlist_id, datetime.now(UTC).isoformat()),
            )

    def approved_unsynced(self) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT c.*, e.score, e.reason
                    FROM candidate_tracks c
                    JOIN evaluations e ON e.candidate_id = c.id
                    LEFT JOIN playlist_entries p ON p.candidate_id = c.id AND p.removed_at IS NULL
                    WHERE e.approved = 1 AND p.id IS NULL AND LOWER(TRIM(c.title)) != 'id'
                    ORDER BY e.score DESC, c.updated_at DESC
                    """
                )
            )
