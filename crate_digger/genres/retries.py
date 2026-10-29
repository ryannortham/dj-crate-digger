"""Persist low-confidence inference retries without changing exact-input cache keys."""

from datetime import timedelta

from crate_digger.genres.models import serial
from crate_digger.text.timeutil import now, parse


def clear(conn, track_ids):
    conn.execute(
        "DELETE FROM genre_inference_retries WHERE track_id IN (SELECT value FROM json_each(?))",
        (serial(track_ids),),
    )


def save(conn, track_id, input_hash, attempts, checked_at=None):
    checked = parse(checked_at or now())
    if checked is None:
        raise ValueError("Genre retry requires a valid attempt time")
    days = min(2 ** min(max(attempts - 1, 0), 5), 30)
    retry_at = (checked + timedelta(days=days)).isoformat(timespec="seconds")
    conn.execute(
        "INSERT INTO genre_inference_retries VALUES (?,?,?,?) ON CONFLICT(track_id) DO UPDATE SET input_hash=excluded.input_hash,attempts=excluded.attempts,retry_at=excluded.retry_at",
        (track_id, input_hash, attempts, retry_at),
    )
    return {"attempts": attempts, "retry_at": retry_at}


def seed(conn, track_id, input_hash, checked_at):
    row = conn.execute(
        "SELECT * FROM genre_inference_retries WHERE track_id=? AND input_hash=?",
        (track_id, input_hash),
    ).fetchone()
    return dict(row) if row else save(conn, track_id, input_hash, 1, checked_at)


def due_ids(conn):
    return [
        r[0]
        for r in conn.execute(
            "SELECT track_id FROM genre_inference_retries WHERE retry_at<=?", (now(),)
        )
    ]
