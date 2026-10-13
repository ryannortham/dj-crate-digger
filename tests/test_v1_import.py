from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from crate_digger.db import Database
from crate_digger.v1_import import import_v1

V1_SCHEMA = """
CREATE TABLE entities (id INTEGER PRIMARY KEY, name TEXT, canonical_name TEXT);
CREATE TABLE entity_role_overrides (entity_id INTEGER, role TEXT, preference TEXT, updated_at TEXT);
CREATE TABLE candidate_tracks (id INTEGER PRIMARY KEY, artist TEXT, title TEXT, genre TEXT,
    bpm REAL, key TEXT);
CREATE TABLE source_sets (id INTEGER PRIMARY KEY, raw_url TEXT, raw_title TEXT,
    raw_context_json TEXT);
CREATE TABLE source_selectors (source_set_id INTEGER, entity_id INTEGER);
CREATE TABLE discoveries (id INTEGER PRIMARY KEY, candidate_id INTEGER, source_url TEXT,
    context_json TEXT);
CREATE TABLE candidate_reviews (candidate_id INTEGER, state TEXT, updated_at TEXT);
CREATE TABLE evaluations (candidate_id INTEGER, score INTEGER, model_id TEXT, fallback INTEGER);
CREATE TABLE tidal_matches (candidate_id INTEGER, tidal_track_id TEXT, tidal_url TEXT);
CREATE TABLE anchor_search_checks (display_artist TEXT, checked_at TEXT, outcome TEXT);
"""


def build_v1(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(V1_SCHEMA)
    conn.executemany(
        "INSERT INTO entities VALUES (?, ?, ?)",
        [(1, "John Summit", "john summit"), (2, "Wongo", "wongo")],
    )
    conn.executemany(
        "INSERT INTO entity_role_overrides VALUES (?, ?, ?, 'now')",
        [(1, "producer", "less"), (2, "selector", "favorite")],
    )
    conn.executemany(
        "INSERT INTO candidate_tracks VALUES (?, ?, ?, NULL, NULL, NULL)",
        [(1, "John Summit", "Where You Are"), (2, "Other", "Deep One"), (3, "Third", "Tune")],
    )
    url = "https://www.1001tracklists.com/tracklist/1/wongo.html"
    context = json.dumps({"cue": "", "genres": ["House"], "recorded_at": None})
    conn.execute(
        "INSERT INTO source_sets VALUES (1, ?, 'Wongo @ Club 2026-05-01', ?)", (url, context)
    )
    conn.execute("INSERT INTO source_selectors VALUES (1, 2)")
    conn.executemany(
        "INSERT INTO discoveries VALUES (?, ?, ?, ?)",
        [(i, i, url, json.dumps({"cue": f"0{i}:00"})) for i in (1, 2, 3)],
    )
    conn.executemany(
        "INSERT INTO candidate_reviews VALUES (?, ?, '2026-07-19T00:00:00')",
        [(1, "negative"), (2, "positive"), (3, "pending")],
    )
    conn.executemany(
        "INSERT INTO evaluations VALUES (?, ?, ?, ?)",
        [(1, 88, "gemini", 0), (2, 70, "deterministic-fallback-v1", 1)],
    )
    conn.execute(
        "INSERT INTO tidal_matches VALUES (2, '123', 'https://tidal.com/browse/track/123')"
    )
    conn.execute(
        "INSERT INTO anchor_search_checks VALUES ('Wongo', '2026-07-01T00:00:00+00:00', 'empty')"
    )
    conn.commit()
    conn.close()


def checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_import_is_read_only_and_idempotent(db: Database, tmp_path: Path) -> None:
    v1 = tmp_path / "v1.db"
    build_v1(v1)
    before = checksum(v1)

    first = import_v1(db, v1)
    second = import_v1(db, v1)

    assert checksum(v1) == before
    assert not list(tmp_path.glob("v1.db-*"))
    assert first["totals"] == second["totals"]
    assert first["totals"]["reviews"] == {"up": 1, "down": 1, "dismiss": 0}
    assert first["totals"]["sets"] == 1 and second["sets_skipped"] == 1
    with db.connect() as conn:
        prefs = {(p["name"], p["role"], p["preference"]) for p in db.people.prefs(conn)}
        set_tracks = conn.execute("SELECT COUNT(*) FROM set_tracks").fetchone()[0]
        reference = db.judgements.reference(conn, "v1:")
        tidal = conn.execute("SELECT tidal_id FROM tracks WHERE tidal_id IS NOT NULL").fetchall()
        wongo = db.people.find(conn, "Wongo")
    assert prefs == {("John Summit", "producer", "less"), ("Wongo", "dj", "favourite")}
    assert set_tracks == 3
    assert list(reference.values()) == [0.88]
    assert [row[0] for row in tidal] == ["123"]
    assert wongo["anchor_outcome"] == "empty"
