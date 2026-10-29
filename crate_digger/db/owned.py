"""Owned copies: each collection's view of a track, merged into the tracks table."""

from __future__ import annotations

import sqlite3

from crate_digger.text.timeutil import now

FIELDS = (
    "location",
    "genre",
    "bpm",
    "musical_key",
    "year",
    "date_added",
    "play_count",
    "rating",
)
LEGACY = "legacy"


class OwnedRepository:
    def replace(
        self, conn: sqlite3.Connection, collection: str, copies: dict[int, dict[str, object]]
    ) -> None:
        """Replace one collection's copies with these, keyed by track id."""
        conn.execute("DELETE FROM owned_copies WHERE collection = ?", (collection,))
        timestamp = now()
        conn.executemany(
            f"INSERT INTO owned_copies (track_id, collection, {', '.join(FIELDS)}, "  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.
            "aggregate_play_count, synced_at) "
            f"VALUES ({', '.join('?' * (len(FIELDS) + 4))})",
            [
                (
                    track_id,
                    collection,
                    *(fields.get(name) for name in FIELDS),
                    fields.get("aggregate_play_count", fields.get("play_count")),
                    timestamp,
                )
                for track_id, fields in copies.items()
            ],
        )

    def keep_only(self, conn: sqlite3.Connection, collections: list[str]) -> None:
        """Delete the copies of every collection not listed."""
        marks = ", ".join("?" * len(collections))
        conn.execute(f"DELETE FROM owned_copies WHERE collection NOT IN ({marks})", collections)  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.

    def counts(self, conn: sqlite3.Connection) -> dict[str, int]:
        rows = conn.execute(
            "SELECT collection, COUNT(*) FROM owned_copies GROUP BY collection ORDER BY collection"
        ).fetchall()
        return {collection: count for collection, count in rows}

    def apply(self, conn: sqlite3.Connection, order: list[str]) -> int:
        """Set tracks.owned from the copies and merge their metadata; return the owned count.

        For each field the first collection in order with a value wins. Fields no copy knows
        are left as they are.
        """
        rank = {collection: index for index, collection in enumerate(order)}
        merged: dict[int, dict[str, object]] = {}
        rows = conn.execute(f"SELECT track_id, collection, {', '.join(FIELDS)} FROM owned_copies")  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.
        for row in sorted(rows, key=lambda row: rank.get(row["collection"], len(rank))):
            fields = merged.setdefault(row["track_id"], {})
            for name in FIELDS:
                if fields.get(name) is None and row[name] is not None:
                    fields[name] = row[name]
        conn.execute(
            "UPDATE tracks SET owned = 0 WHERE owned = 1 AND id NOT IN "
            "(SELECT track_id FROM owned_copies)"
        )
        timestamp = now()
        for track_id, fields in merged.items():
            values = {name: value for name, value in fields.items() if value is not None}
            assignments = "".join(f", {name} = ?" for name in values)
            conn.execute(
                f"UPDATE tracks SET owned = 1{assignments}, updated_at = ? WHERE id = ?",  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.
                (*values.values(), timestamp, track_id),
            )
        return len(merged)
