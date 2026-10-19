"""Idempotent collection history snapshots, retaining withdrawn rows and unknown dates."""

from __future__ import annotations

import sqlite3
from dataclasses import asdict

from crate_digger.collection.source import CollectionRead
from crate_digger.text.timeutil import now


def observe(conn: sqlite3.Connection, collection: str, read: CollectionRead, ids: dict) -> dict:
    timestamp = now()
    status = "available" if read.history is not None else "unavailable"
    conn.execute(
        "INSERT INTO listening_sources VALUES (?, ?, ?, ?) ON CONFLICT(collection) "
        "DO UPDATE SET library_id=excluded.library_id, status=excluded.status, "
        "observed_at=excluded.observed_at",
        (collection, read.library_id, status, timestamp),
    )
    if read.history is None:
        return {"status": status}
    if not read.library_id:
        raise ValueError("A history snapshot requires a stable source library_id")
    conn.execute("UPDATE listening_entries SET active=0 WHERE collection=?", (collection,))
    for entry in read.history:
        data = asdict(entry)
        conn.execute(
            """INSERT INTO listening_entries
            (collection, library_id, entry_id, session_id, source_track_id, track_id,
             position, played_on, raw_date, date_precision, first_observed_at, last_observed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(collection, library_id, entry_id) DO UPDATE SET
              session_id=excluded.session_id, source_track_id=excluded.source_track_id,
              track_id=excluded.track_id, position=excluded.position,
              played_on=excluded.played_on, raw_date=excluded.raw_date,
              date_precision=excluded.date_precision, last_observed_at=excluded.last_observed_at,
              active=1""",
            (
                collection,
                read.library_id,
                data["entry_id"],
                data["session_id"],
                data["source_track_id"],
                ids.get(data["source_track_id"]),
                data["position"],
                data["played_on"],
                data["raw_date"],
                data["date_precision"],
                timestamp,
                timestamp,
            ),
        )
    return {
        "status": status,
        "entries": len(read.history),
        "matched": sum(e.source_track_id in ids for e in read.history),
        "dated": sum(e.played_on is not None for e in read.history),
        "latest_session": max((e.played_on for e in read.history if e.played_on), default=None),
    }
