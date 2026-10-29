"""Exact per-person search receipts, independent of ranking and taste."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime

from crate_digger.db.identity import TrackIdentity
from crate_digger.db.outcomes import CURRENT_RUN
from crate_digger.db.source_identity import canonical_url
from crate_digger.text.normalise import clean_token
from crate_digger.text.timeutil import parse


def completed(conn: sqlite3.Connection, people: dict[int, str]) -> list[dict]:
    """Latest per-person receipts from successful digs, independent of newer preparations."""
    names: dict[str, list[int]] = {}
    for person_id, name in people.items():
        names.setdefault(clean_token(name), []).append(person_id)
    latest = {}
    for run in conn.execute(
        "SELECT id, finished_at, json_extract(result, '$.tracklists.sources') AS sources "
        "FROM runs WHERE kind IN ('sync', 'digs-start') AND status = 'done' "
        "AND finished_at IS NOT NULL AND COALESCE(json_extract(result, '$.prepared'), 0) = 0 "
        "ORDER BY julianday(finished_at) DESC, id DESC"
    ):
        sources = json.loads(run["sources"] or "{}")
        for source, details in sources.items():
            for receipt in details.get("searched", []):
                if receipt.get("outcome") not in {"productive", "empty"}:
                    continue
                search_id = receipt.get("search_id")
                stored = None
                if search_id is not None:
                    stored = conn.execute(
                        "SELECT * FROM person_searches WHERE id = ? AND source = ?",
                        (search_id, source),
                    ).fetchone()
                    if stored is None:
                        continue
                    person_id = stored["person_id"]
                else:
                    matches = names.get(clean_token(receipt.get("artist", "")), [])
                    if len(matches) != 1:
                        continue
                    person_id = matches[0]
                    stored = conn.execute(
                        "SELECT * FROM person_searches WHERE run_id = ? "
                        "AND person_id = ? AND source = ? ORDER BY id DESC LIMIT 1",
                        (run["id"], person_id, source),
                    ).fetchone()
                key = (person_id, source)
                if key in latest or person_id not in people:
                    continue
                sets = receipt.get("sets")
                if sets is None and stored is not None and stored["sets"] is not None:
                    sets = json.loads(stored["sets"])
                latest[key] = {
                    "person_id": person_id,
                    "source": source,
                    "checked_at": stored["checked_at"]
                    if stored is not None
                    else run["finished_at"],
                    "completed_at": run["finished_at"],
                    "run_id": run["id"],
                    "outcome": receipt["outcome"],
                    "sets": sets,
                    "set_count": len(sets) if sets is not None else receipt.get("loaded"),
                    "single_source": len(sources) == 1,
                }
    return sorted(
        latest.values(),
        key=lambda row: (
            -(parse(row["completed_at"]) or datetime.min.replace(tzinfo=UTC)).timestamp(),
            row["person_id"],
            row["source"],
        ),
    )


def completed_details(
    conn: sqlite3.Connection, checks: list[dict], people: dict[int, str], identity: TrackIdentity
) -> list[dict]:
    """Recover exact sets and frozen membership from the selected completed dig results."""
    tracklists = {
        (r["source"], canonical_url(r["source"], r["url"])): dict(r)
        for r in conn.execute("SELECT id, source, url, title, recorded_at FROM tracklists")
    }
    queues, model_fits, events = {}, {}, {}
    result = []
    for check in checks:
        run_id, source = check["run_id"], check["source"]
        if run_id not in queues:
            row = conn.execute(
                "SELECT json_extract(result, '$.queue.items') FROM runs WHERE id = ?", (run_id,)
            ).fetchone()
            queues[run_id] = json.loads(row[0]) if row and row[0] is not None else None
            model_fits[run_id] = {}
            for item in queues[run_id] or []:
                track_id = identity.representative.get(item["track_id"])
                if track_id is not None:
                    model_fits[run_id].setdefault(track_id, item.get("model_fit"))
        sets = check["sets"]
        count = check["set_count"]
        if sets is None and count is not None:
            if run_id not in events:
                events[run_id] = [
                    (row["event"], json.loads(row["payload"]))
                    for row in conn.execute(
                        "SELECT event, payload FROM run_events WHERE run_id = ? ORDER BY sequence",
                        (run_id,),
                    )
                ]
            loaded = _loaded_sets(events[run_id], source, check["single_source"], tracklists)
            found = loaded.get(clean_token(people[check["person_id"]]), {})
            # A pruned event tail cannot establish the complete set list.
            if len(found) == count:
                sets = list(found.values())
        if sets is not None:
            sets = [
                item
                | {
                    "tracklist_id": stored["id"],
                    "title": stored["title"],
                    "recorded_at": stored["recorded_at"],
                }
                if (stored := tracklists.get((source, canonical_url(source, item["url"]))))
                else item
                for item in sets
            ]
        ids = None
        if sets == []:
            ids = []
        elif (
            sets is not None
            and queues[run_id] is not None
            and all(item.get("tracklist_id") is not None for item in sets)
        ):
            ids = recommendation_ids(conn, sets, queues[run_id], identity)
        result.append(
            check | {"sets": sets, "recommendations": ids, "model_fits": model_fits[run_id]}
        )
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


def recommendation_ids(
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
    if cursor.lastrowid is None:
        raise RuntimeError("Search receipt insert returned no ID")
    return cursor.lastrowid


def recommendations(
    conn: sqlite3.Connection, search_ids: list[int], items: list[dict], identity: TrackIdentity
) -> None:
    """Freeze eligible recommendations from these exact sets, once per recording."""
    for search_id in search_ids:
        row = conn.execute("SELECT sets FROM person_searches WHERE id = ?", (search_id,)).fetchone()
        if row is None or row["sets"] is None:
            continue
        selected = recommendation_ids(conn, json.loads(row["sets"]), items, identity)
        conn.execute(
            "UPDATE person_searches SET recommendations = ? WHERE id = ?",
            (json.dumps(selected), search_id),
        )
