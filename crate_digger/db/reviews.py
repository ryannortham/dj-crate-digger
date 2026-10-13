from __future__ import annotations

import sqlite3

from crate_digger.timeutil import now

VERDICTS = ("up", "down", "dismiss")


class ReviewRepository:
    def set(
        self,
        conn: sqlite3.Connection,
        track_id: int,
        verdict: str,
        source: str = "user",
        queue_slot: str | None = None,
    ) -> None:
        if verdict not in VERDICTS:
            raise ValueError(f"verdict must be one of {VERDICTS}")
        conn.execute(
            """
            INSERT INTO reviews (track_id, verdict, source, reviewed_at, queue_slot)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (track_id) DO UPDATE
            SET verdict = excluded.verdict, source = excluded.source,
                reviewed_at = excluded.reviewed_at, queue_slot = excluded.queue_slot
            """,
            (track_id, verdict, source, now(), queue_slot),
        )

    def clear(self, conn: sqlite3.Connection, track_id: int) -> bool:
        return conn.execute("DELETE FROM reviews WHERE track_id = ?", (track_id,)).rowcount > 0

    def all(self, conn: sqlite3.Connection) -> list[dict]:
        rows = conn.execute(
            """
            SELECT r.track_id, r.verdict, r.source, r.reviewed_at, t.artist, t.title
            FROM reviews r JOIN tracks t ON t.id = r.track_id
            ORDER BY r.reviewed_at DESC, r.track_id DESC
            """
        ).fetchall()
        return [dict(row) for row in rows]

    def counts(self, conn: sqlite3.Connection) -> dict[str, int]:
        rows = conn.execute("SELECT verdict, COUNT(*) AS n FROM reviews GROUP BY verdict")
        return {verdict: 0 for verdict in VERDICTS} | {row["verdict"]: row["n"] for row in rows}
