from __future__ import annotations

import sqlite3

from crate_digger.text.timeutil import now

VERDICTS = ("up", "down", "dismiss")


class ReviewRepository:
    def refresh_taste(self, conn: sqlite3.Connection, duos=()) -> None:
        """Apply current likes/dislikes to assessment only at an explicit refresh."""
        conn.execute("DELETE FROM taste_reviews")
        conn.execute(
            "INSERT INTO taste_reviews (track_id, verdict, reviewed_at) "
            "SELECT track_id, verdict, reviewed_at FROM reviews WHERE verdict IN ('up', 'down')"
        )
        from crate_digger.db.settings import SettingsRepository
        from crate_digger.ranking.corpus import Corpus
        from crate_digger.ranking.taste import refresh

        settings = SettingsRepository().taste(conn)
        corpus = Corpus(conn, settings)
        refresh(conn, corpus)
        from crate_digger.ranking import artists

        artists.refresh(conn, corpus, duos)

    def set(
        self,
        conn: sqlite3.Connection,
        track_id: int,
        verdict: str,
        queue_slot: str | None = None,
    ) -> None:
        if verdict not in VERDICTS:
            raise ValueError(f"verdict must be one of {VERDICTS}")
        previous = conn.execute(
            "SELECT queue_slot FROM reviews WHERE track_id = ?", (track_id,)
        ).fetchone()
        if previous is not None:
            queue_slot = previous["queue_slot"]
        stamp = now()
        conn.execute(
            "INSERT INTO review_history (track_id, verdict, reviewed_at, queue_slot) "
            "VALUES (?, ?, ?, ?)",
            (track_id, verdict, stamp, queue_slot),
        )
        conn.execute(
            """
            INSERT INTO reviews (track_id, verdict, reviewed_at, queue_slot)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (track_id) DO UPDATE
            SET verdict = excluded.verdict, reviewed_at = excluded.reviewed_at,
                queue_slot = excluded.queue_slot
            """,
            (track_id, verdict, stamp, queue_slot),
        )

    def clear(
        self,
        conn: sqlite3.Connection,
        track_id: int,
        queue_slot: str | None = None,
    ) -> bool:
        previous = conn.execute(
            "SELECT queue_slot FROM reviews WHERE track_id = ?", (track_id,)
        ).fetchone()
        if previous is not None:
            queue_slot = previous["queue_slot"]
        conn.execute(
            "INSERT INTO review_history (track_id, verdict, reviewed_at, queue_slot) "
            "VALUES (?, 'clear', ?, ?)",
            (track_id, now(), queue_slot),
        )
        return conn.execute("DELETE FROM reviews WHERE track_id = ?", (track_id,)).rowcount > 0

    def counts(self, conn: sqlite3.Connection) -> dict[str, int]:
        rows = conn.execute("SELECT verdict, COUNT(*) AS n FROM reviews GROUP BY verdict")
        return {verdict: 0 for verdict in VERDICTS} | {row["verdict"]: row["n"] for row in rows}
