from __future__ import annotations

import pytest
from conftest import add_set, own, track_id

from crate_digger.db import Database
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.db.sets import ScrapedSet, SetTrack, event_from_title
from crate_digger.db.tracks import parse_credits


def test_migrate_is_idempotent(db: Database) -> None:
    assert db.migrate() == db.migrate()
    with db.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.migrate()


def test_migrate_refuses_a_newer_schema(db: Database) -> None:
    with db.connect() as conn:
        conn.execute("PRAGMA user_version = 99")
    with pytest.raises(RuntimeError, match="schema 99"):
        db.migrate()


def test_migration_keeps_owned_tracks_as_legacy_copies_and_renames_the_judge_setting(
    tmp_path,
) -> None:
    db = Database(tmp_path / "old.db")
    with db.connect() as conn:
        for number, script in enumerate(MIGRATIONS[:2], start=1):
            conn.executescript(f"{script}\nPRAGMA user_version = {number};")
        db.tracks.upsert(conn, "Owned", "Tune", owned=True, genre="UKG", rating=4)
        db.tracks.upsert(conn, "Unowned", "Tune")
        conn.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES ('decisions_enabled', 'false', '')"
        )

    db.migrate()

    with db.connect() as conn:
        copies = conn.execute("SELECT collection, genre, rating FROM owned_copies").fetchall()
        assert [tuple(row) for row in copies] == [("legacy", "UKG", 4)]
        assert db.settings.taste(conn).judge_enabled is False


def test_upsert_merges_by_canonical_key_and_keeps_ownership(db: Database) -> None:
    own(db, "Artist A & Artist B - Track (Original Mix)")
    with db.connect() as conn:
        same = db.tracks.upsert(conn, "artist b feat. Artist A", "Track", genre="House")
        row = db.tracks.get(conn, same)
    assert same == track_id(db, "Artist A & Artist B - Track")
    assert row["owned"] == 1 and row["genre"] == "House"


def test_credits_split_artists_and_title_remixers() -> None:
    assert parse_credits("Odd Mob & OMNOM", "Losing It (John Summit Remix)") == [
        ("Odd Mob", "artist"),
        ("OMNOM", "artist"),
        ("John Summit", "remix"),
    ]


def test_set_save_stores_every_track_and_replaces_on_rerun(db: Database) -> None:
    own(db, "Owned - Tune")
    tracks = ["Owned - Tune", "New - Tune", "ID - ID", "New - Tune"]
    first = add_set(db, "https://example.test/set", ["DJ One", "DJ Two"], tracks)
    second = add_set(db, "https://example.test/set", ["DJ One", "DJ Two"], tracks)
    with db.connect() as conn:
        stored = db.sets.tracks_in_set(conn, first)
        djs = conn.execute("SELECT COUNT(*) FROM set_djs").fetchone()[0]
    assert first == second
    assert [(t["artist"], t["owned"]) for t in stored] == [("Owned", 1), ("New", 0), ("New", 0)]
    assert djs == 2


def test_track_keeps_latest_reported_plays(db: Database) -> None:
    with db.connect() as conn:
        for url, plays in (("a", 10), ("b", None), ("c", 12)):
            db.sets.save(
                conn,
                ScrapedSet(
                    "1001tracklists", url, "DJ @ Club", [SetTrack("New", "Tune", plays=plays)]
                ),
            )
            if url == "b":
                assert db.tracks.find(conn, "New", "Tune")["plays"] == 10
        assert db.tracks.find(conn, "New", "Tune")["plays"] == 12


def test_event_comes_from_set_title() -> None:
    title = "Disco Lines @ Desert Sky, Coachella Festival Weekend 1, United States 2026-04-09"
    assert event_from_title(title) == "Desert Sky, Coachella Festival Weekend 1, United States"
    assert event_from_title("Radio Show 123") is None
