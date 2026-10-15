from __future__ import annotations

import sqlite3

from crate_digger.text.timeutil import now

VERDICTS = ("up", "down", "dismiss")


class ReviewRepository:
    def set(
        self,
        conn: sqlite3.Connection,
        track_id: int,
        verdict: str,
        queue_slot: str | None = None,
    ) -> None:
        if verdict not in VERDICTS:
            raise ValueError(f"verdict must be one of {VERDICTS}")
        conn.execute(
            """
            INSERT INTO reviews (track_id, verdict, reviewed_at, queue_slot)
            VALUES (?, ?, ?, ?)
            ON CONFLICT (track_id) DO UPDATE
            SET verdict = excluded.verdict, reviewed_at = excluded.reviewed_at,
                queue_slot = excluded.queue_slot
            """,
            (track_id, verdict, now(), queue_slot),
        )

    def clear(self, conn: sqlite3.Connection, track_id: int) -> bool:
        return conn.execute("DELETE FROM reviews WHERE track_id = ?", (track_id,)).rowcount > 0

    def counts(self, conn: sqlite3.Connection) -> dict[str, int]:
        rows = conn.execute("SELECT verdict, COUNT(*) AS n FROM reviews GROUP BY verdict")
        return {verdict: 0 for verdict in VERDICTS} | {row["verdict"]: row["n"] for row in rows}
