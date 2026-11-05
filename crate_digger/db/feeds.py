"""Feeds the owner follows: charts and playlists a source publishes again and again."""

from __future__ import annotations

import sqlite3

from crate_digger.text.timeutil import now


class FeedRepository:
    def follow(
        self, conn: sqlite3.Connection, source: str, feed: str, label: str, kind: str
    ) -> None:
        conn.execute(
            """
            INSERT INTO feeds (source, feed, label, kind, followed_at) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (source, feed) DO UPDATE SET label = excluded.label, kind = excluded.kind
            """,
            (source, feed, label, kind, now()),
        )

    def unfollow(self, conn: sqlite3.Connection, source: str, feed: str) -> bool:
        cursor = conn.execute("DELETE FROM feeds WHERE source = ? AND feed = ?", (source, feed))
        return cursor.rowcount > 0

    def followed(self, conn: sqlite3.Connection, source: str | None = None) -> list[dict]:
        rows = conn.execute(
            "SELECT source, feed, label, kind, followed_at, checked_at, outcome FROM feeds "
            "WHERE ? IS NULL OR source = ? ORDER BY source, label COLLATE NOCASE",
            (source, source),
        ).fetchall()
        return [dict(row) for row in rows]

    def record_check(self, conn: sqlite3.Connection, source: str, feed: str, outcome: str) -> None:
        conn.execute(
            "UPDATE feeds SET checked_at = ?, outcome = ? WHERE source = ? AND feed = ?",
            (now(), outcome, source, feed),
        )
