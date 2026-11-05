"""Durable, unimported set contents and per-selector discovery caches."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict

from crate_digger.models.tracklist import Tracklist, TracklistEntry, TrackRef
from crate_digger.text.timeutil import now


def sets(
    conn: sqlite3.Connection, source: str, config_hash: str | None = None
) -> dict[str, Tracklist]:
    result = {}
    for row in conn.execute(
        "SELECT url, payload FROM dig_set_cache WHERE source = ? AND (? IS NULL OR config_hash=?)",
        (source, config_hash, config_hash),
    ):
        payload = json.loads(row["payload"])
        payload["entries"] = [
            TracklistEntry(**(entry | {"track": TrackRef(**entry["track"])}))
            for entry in payload["entries"]
        ]
        result[row["url"]] = Tracklist(**payload)
    return result


def save_set(conn: sqlite3.Connection, tracklist: Tracklist, url: str, config_hash: str) -> None:
    conn.execute(
        "INSERT INTO dig_set_cache (source, url, payload, fetched_at, config_hash) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(source, url) DO UPDATE SET payload=excluded.payload, "
        "fetched_at=excluded.fetched_at, config_hash=excluded.config_hash",
        (tracklist.source, url, json.dumps(asdict(tracklist)), now(), config_hash),
    )


def selectors(conn: sqlite3.Connection, source: str) -> list[dict]:
    return [
        dict(row)
        for row in conn.execute(
            "SELECT d.*, p.name FROM dig_selectors d JOIN people p ON p.id=d.person_id "
            "WHERE source=? ORDER BY position, person_id",
            (source,),
        )
    ]


def search(conn: sqlite3.Connection, source: str, person_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM dig_search_cache WHERE source=? AND person_id=?", (source, person_id)
    ).fetchone()
    return dict(row) if row else None


def pending_sources(conn: sqlite3.Connection) -> list[str]:
    return [
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT s.source FROM dig_selectors s JOIN dig_drafts d "
            "ON d.source=s.source WHERE s.status='queued' "
            "AND s.included=1 AND s.removed=0 AND d.starting=0 "
            "AND d.commit_result IS NULL ORDER BY s.source"
        )
    ]
