"""Idempotent, read-only import of a v1 Crate Digger database."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from crate_digger.db import Database
from crate_digger.db.sets import ScrapedSet, SetTrack

VERDICTS = {"positive": "up", "negative": "down", "dismissed": "dismiss"}
ROLES = {"producer": "producer", "selector": "dj"}
PREFERENCES = {"favorite": "favourite"}


def _open_read_only(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(path)
    # immutable=1 stops SQLite creating or touching -wal/-shm files beside the source.
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def import_v1(db: Database, path: Path) -> dict:
    with closing(_open_read_only(path)) as v1:
        candidates = v1.execute(
            "SELECT id, artist, title, genre, bpm, key FROM candidate_tracks"
        ).fetchall()
        prefs = v1.execute(
            """
            SELECT e.name, o.role, o.preference FROM entity_role_overrides o
            JOIN entities e ON e.id = o.entity_id
            """
        ).fetchall()
        sets = v1.execute(
            "SELECT id, raw_url, raw_title, raw_context_json FROM source_sets ORDER BY id"
        ).fetchall()
        selectors = v1.execute(
            "SELECT ss.source_set_id, e.name FROM source_selectors ss "
            "JOIN entities e ON e.id = ss.entity_id ORDER BY ss.source_set_id, e.name"
        ).fetchall()
        discoveries = v1.execute(
            "SELECT candidate_id, source_url, context_json FROM discoveries ORDER BY id"
        ).fetchall()
        reviews = v1.execute(
            "SELECT candidate_id, state, updated_at FROM candidate_reviews WHERE state IN "
            "('positive', 'negative', 'dismissed')"
        ).fetchall()
        scores = v1.execute(
            """
            SELECT candidate_id, score, COALESCE(model_id, 'unknown') AS model_id
            FROM evaluations WHERE fallback = 0 AND COALESCE(model_id, '') NOT LIKE '%fallback%'
            """
        ).fetchall()
        tidal = v1.execute("SELECT candidate_id, tidal_track_id, tidal_url FROM tidal_matches")
        tidal = tidal.fetchall()
        checks = v1.execute(
            "SELECT display_artist, checked_at, outcome FROM anchor_search_checks"
        ).fetchall()

    by_candidate = {row["id"]: row for row in candidates}
    djs: dict[int, list[str]] = {}
    for row in selectors:
        djs.setdefault(row["source_set_id"], []).append(row["name"])
    set_tracks: dict[str, list[SetTrack]] = {}
    for row in discoveries:
        candidate = by_candidate[row["candidate_id"]]
        cue = json.loads(row["context_json"]).get("cue", "")
        set_tracks.setdefault(row["source_url"], []).append(
            SetTrack(candidate["artist"], candidate["title"], cue)
        )

    summary = {"tracks": 0, "prefs": 0, "sets": 0, "sets_skipped": 0, "reviews": 0, "scores": 0}
    with db.connect() as conn:
        track_ids: dict[int, int] = {}
        for row in candidates:
            track_ids[row["id"]] = db.tracks.upsert(
                conn,
                row["artist"],
                row["title"],
                genre=row["genre"],
                bpm=row["bpm"],
                musical_key=row["key"],
            )
        summary["tracks"] = len(set(track_ids.values()))

        for row in prefs:
            preference = PREFERENCES.get(row["preference"], row["preference"])
            db.people.set_pref(conn, row["name"], ROLES[row["role"]], preference)
            summary["prefs"] += 1

        known = {row["url"] for row in conn.execute("SELECT url FROM sets")}
        for row in sets:
            if row["raw_url"] in known:
                summary["sets_skipped"] += 1
                continue
            context = json.loads(row["raw_context_json"])
            db.sets.save(
                conn,
                ScrapedSet(
                    source="1001tracklists",
                    url=row["raw_url"],
                    title=row["raw_title"] or row["raw_url"],
                    tracks=set_tracks.get(row["raw_url"], []),
                    recorded_at=context.get("recorded_at"),
                    genres=context.get("genres") or [],
                    djs=djs.get(row["id"], []),
                    complete=False,
                ),
            )
            summary["sets"] += 1

        for row in reviews:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO reviews (track_id, verdict, source, reviewed_at) "
                "VALUES (?, ?, 'v1', ?)",
                (track_ids[row["candidate_id"]], VERDICTS[row["state"]], row["updated_at"]),
            )
            summary["reviews"] += cursor.rowcount

        for row in scores:
            track_id = track_ids[row["candidate_id"]]
            db.judgements.put(
                conn,
                f"v1:{track_id}",
                track_id=track_id,
                model=f"v1:{row['model_id']}",
                question="fit",
                value=row["score"] / 100,
            )
            summary["scores"] += 1

        for row in tidal:
            conn.execute(
                "UPDATE tracks SET tidal_id = ?, tidal_url = ? WHERE id = ? AND tidal_id IS NULL",
                (row["tidal_track_id"], row["tidal_url"], track_ids[row["candidate_id"]]),
            )

        for row in checks:
            person_id = db.people.get_or_create(conn, row["display_artist"])
            checked = conn.execute(
                "SELECT anchor_checked_at FROM people WHERE id = ?", (person_id,)
            ).fetchone()
            if person_id is not None and not checked["anchor_checked_at"]:
                db.people.record_anchor_check(conn, person_id, row["outcome"], row["checked_at"])

        summary["totals"] = {
            "reviews": db.reviews.counts(conn),
            "dj_prefs": len(db.people.prefs(conn, "dj")),
            "producer_prefs": len(db.people.prefs(conn, "producer")),
            "sets": conn.execute("SELECT COUNT(*) FROM sets").fetchone()[0],
        }
    return summary
