import sqlite3
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, cast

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
                ON CONFLICT(candidate_id, playlist_id) WHERE removed_at IS NULL DO NOTHING
                """,
                (candidate_id, tidal_track_id, playlist_id, datetime.now(UTC).isoformat()),
            )

    def saved_playlist_candidates(self, limit: int, retention_days: int) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT c.*, e.score, e.reason, e.cohort_rank, r.updated_at AS reviewed_at,
                           tm.tidal_track_id, tm.tidal_artist, tm.tidal_title,
                           tm.tidal_url, tm.album_art_url, tm.match_score AS tidal_match_score
                    FROM candidate_tracks c
                    JOIN evaluations e ON e.candidate_id = c.id
                    JOIN candidate_reviews r ON r.candidate_id = c.id AND r.state = 'positive'
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    WHERE e.approved = 1 AND LOWER(TRIM(c.title)) != 'id'
                      AND r.updated_at >= ?
                      AND (
                          e.cohort_id = (SELECT MAX(id) FROM curation_cohorts WHERE status IN ('completed', 'fallback'))
                          OR (NOT EXISTS (SELECT 1 FROM curation_cohorts WHERE status IN ('completed', 'fallback'))
                              AND e.cohort_id IS NULL)
                      )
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
                    ORDER BY CASE WHEN e.cohort_rank IS NULL THEN 1 ELSE 0 END,
                             e.cohort_rank, e.score DESC, e.evaluated_at ASC, c.canonical_key
                    LIMIT ?
                    """,
                    ((datetime.now(UTC) - timedelta(days=retention_days)).isoformat(), limit),
                )
            )

    def approved_unsynced(self) -> list[sqlite3.Row]:
        return [
            row
            for row in self.saved_playlist_candidates(10_000, 100 * 365)
            if not self.active_playlist_entry(int(row["id"]))
        ]

    def active_playlist_entry(self, candidate_id: int) -> sqlite3.Row | None:
        with self.connect() as conn:
            return cast(
                sqlite3.Row | None,
                conn.execute(
                    """
                SELECT * FROM playlist_entries
                WHERE candidate_id = ? AND removed_at IS NULL
                ORDER BY id DESC LIMIT 1
                """,
                    (candidate_id,),
                ).fetchone(),
            )

    def active_playlist_entries(self, playlist_id: str) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT * FROM playlist_entries
                    WHERE playlist_id = ? AND removed_at IS NULL
                    ORDER BY added_at, id
                    """,
                    (playlist_id,),
                )
            )

    def mark_playlist_entry_removed(self, entry_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE playlist_entries SET removed_at = ? WHERE id = ? AND removed_at IS NULL",
                (datetime.now(UTC).isoformat(), entry_id),
            )
