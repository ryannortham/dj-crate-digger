"""Exact per-person search receipts, independent of ranking and taste."""

from __future__ import annotations

import json
import sqlite3

from crate_digger.db.identity import TrackIdentity
from crate_digger.db.outcomes import CURRENT_RUN
from crate_digger.db.source_identity import canonical_url
from crate_digger.text.normalise import clean_token
from crate_digger.text.timeutil import parse


def legacy_details(
    conn: sqlite3.Connection,
    checks: list[dict],
    people: dict[int, str],
    identity: TrackIdentity,
) -> dict[tuple[int, str], dict]:
    """Read old run receipts without inventing attribution from set curators or dates."""
    result = {}
    missing = [c for c in checks if c["search_id"] is None]
    if not missing:
        return result
    tracklists = {
        (r["source"], canonical_url(r["source"], r["url"])): dict(r)
        for r in conn.execute("SELECT id, source, url, title, recorded_at FROM tracklists")
    }
    for run in conn.execute(
        "SELECT * FROM runs WHERE kind IN ('sync', 'tracklists-fetch') "
        "AND finished_at IS NOT NULL ORDER BY id DESC"
    ):
        started, finished = parse(run["started_at"]), parse(run["finished_at"])
        candidates = [
            c
            for c in missing
            if (c["person_id"], c["source"]) not in result
            and started <= parse(c["checked_at"]) <= finished
        ]
        if not candidates:
            continue
        saved = json.loads(run["result"])
        fetched = saved.get("tracklists", saved)
        if not isinstance(fetched, dict):
            continue
        sources = fetched.get("sources", {})
        events = [
            (row["event"], json.loads(row["payload"]))
            for row in conn.execute(
                "SELECT event, payload FROM run_events WHERE run_id = ? ORDER BY sequence",
                (run["id"],),
            )
        ]
        loaded = {
            source: _loaded_sets(events, source, len(sources) == 1, tracklists)
            for source in {c["source"] for c in candidates}
        }
        for check in candidates:
            source = check["source"]
            name = clean_token(people[check["person_id"]])
            receipt = next(
                (
                    r
                    for r in sources.get(source, {}).get("searched", [])
                    if clean_token(r["artist"]) == name and r["outcome"] == check["outcome"]
                ),
                None,
            )
            if receipt is None or not isinstance(receipt.get("loaded"), int):
                continue
            count = receipt["loaded"]
            found = loaded.get(source, {}).get(name, {})
            # A pruned event tail cannot establish the complete set list.
            sets = list(found.values()) if len(found) == count else None
            ids = None
            crate = saved.get("crate")
            if sets is not None and run["status"] == "done":
                if not sets:
                    ids = []
                elif isinstance(crate, dict) and isinstance(crate.get("items"), list):
                    ids = _recommendation_ids(conn, sets, crate["items"], identity)
            result[(check["person_id"], source)] = {
                "sets": sets,
                "recommendations": ids,
                "set_count": count,
            }
    return result


def _loaded_sets(
    events: list[tuple[str, dict]], source: str, single_source: bool, tracklists: dict
) -> dict[str, dict]:
    """Associate successful loads with search targets, retaining old unlabelled events."""
    result = {}
    artist, pending = None, None
    for kind, payload in events:
        event_source = payload.get("source")
        if event_source != source and (event_source is not None or not single_source):
            continue
        if kind == "artist_start":
            artist, pending = clean_token(payload["artist"]), None
        elif kind == "artist_done":
            artist, pending = None, None
        elif kind == "set_loading":
            pending = payload.get("url")
        elif kind == "set_skipped":
            pending = None
        elif kind == "set_loaded":
            target = clean_token(payload["artist"]) if payload.get("artist") else artist
            url = payload.get("url") or pending
            pending = None
            if not target or not url:
                continue
            key = canonical_url(source, url)
            stored = tracklists.get((source, key))
            if stored:
                result.setdefault(target, {})[key] = {
                    "tracklist_id": stored["id"],
                    "url": stored["url"],
                    "title": stored["title"],
                    "recorded_at": stored["recorded_at"],
                }
    return result


def _recommendation_ids(
    conn: sqlite3.Connection, sets: list[dict], items: list[dict], identity: TrackIdentity
) -> list[int]:
    """Intersect saved recommendations with exact sets, once per recording in order."""
    representatives = identity.representative
    members = {
        representatives[row[0]]
        for item in sets
        for row in conn.execute(
            "SELECT track_id FROM tracklist_tracks WHERE tracklist_id = ?",
            (item.get("tracklist_id"),),
        )
    }
    return list(
        dict.fromkeys(
            representatives[item["track_id"]]
            for item in items
            if item["track_id"] in representatives and representatives[item["track_id"]] in members
        )
    )


def record(
    conn: sqlite3.Connection, person_id: int, source: str, checked_at: str, check: dict
) -> int:
    sets = check.get("sets")
    if sets is not None:
        sets = list({canonical_url(source, s["url"]): dict(s) for s in sets}.values())
        stored = {}
        for row in conn.execute(
            "SELECT id, title, recorded_at, url FROM tracklists WHERE source = ?", (source,)
        ):
            stored.setdefault(canonical_url(source, row["url"]), row)
        for item in sets:
            row = stored.get(canonical_url(source, item["url"]))
            if row:
                item.update(
                    tracklist_id=row["id"], title=row["title"], recorded_at=row["recorded_at"]
                )
    cursor = conn.execute(
        "INSERT INTO person_searches (person_id, source, checked_at, outcome, run_id, sets) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            person_id,
            source,
            checked_at,
            check["outcome"],
            CURRENT_RUN.get(),
            json.dumps(sets) if sets is not None else None,
        ),
    )
    return cursor.lastrowid


def recommendations(
    conn: sqlite3.Connection, search_ids: list[int], items: list[dict], identity: TrackIdentity
) -> None:
    """Freeze eligible recommendations from these exact sets, once per recording."""
    for search_id in search_ids:
        row = conn.execute("SELECT sets FROM person_searches WHERE id = ?", (search_id,)).fetchone()
        if row is None or row["sets"] is None:
            continue
        selected = _recommendation_ids(conn, json.loads(row["sets"]), items, identity)
        conn.execute(
            "UPDATE person_searches SET recommendations = ? WHERE id = ?",
            (json.dumps(selected), search_id),
        )
