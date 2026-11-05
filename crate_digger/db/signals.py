"""Per-track signals reported by tracklist sources, such as play counts: one current value each."""

from __future__ import annotations

import sqlite3

from crate_digger.text.timeutil import now


class SignalRepository:
    def observe(
        self, conn: sqlite3.Connection, track_id: int, source: str, name: str, value: float | None
    ) -> None:
        """Store the latest value; a missing (None) observation leaves the current one."""
        if value is None:
            return
        conn.execute(
            """
            INSERT INTO track_signals (track_id, source, name, value, observed_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (track_id, source, name)
            DO UPDATE SET value = excluded.value, observed_at = excluded.observed_at
            """,
            (track_id, source, name, value, now()),
        )

    def all(self, conn: sqlite3.Connection) -> dict[int, dict[tuple[str, str], float]]:
        """Values by track and (source, name); whole numbers come back as int."""
        values: dict[int, dict[tuple[str, str], float]] = {}
        for row in conn.execute("SELECT track_id, source, name, value FROM track_signals"):
            value = row["value"]
            value = int(value) if float(value).is_integer() else value
            values.setdefault(row["track_id"], {})[(row["source"], row["name"])] = value
        return values
