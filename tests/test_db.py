from __future__ import annotations

import pytest
from conftest import add_set, legacy_track, own, track_id, tracklist

from crate_digger.db import Database
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.db.tracks import parse_credits
from crate_digger.text.set_titles import event_from_title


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
        legacy_track(conn, "Owned", "Tune", owned=True, genre="UKG", rating=4)
        legacy_track(conn, "Unowned", "Tune")
        conn.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES ('decisions_enabled', 'false', '')"
        )

    db.migrate()

    with db.connect() as conn:
        copies = conn.execute("SELECT collection, genre, rating FROM owned_copies").fetchall()
        assert [tuple(row) for row in copies] == [("legacy", "UKG", 4)]
        assert db.settings.taste(conn).judge_enabled is False


def test_migration_moves_set_source_state_under_its_source(tmp_path) -> None:
    db = Database(tmp_path / "old.db")
    with db.connect() as conn:
        for number, script in enumerate(MIGRATIONS[:4], start=1):
            conn.executescript(f"{script}\nPRAGMA user_version = {number};")
        conn.executescript(
            """
            INSERT INTO tracks (id, artist, title, canonical_key, plays, created_at, updated_at)
            VALUES (1, 'A', 'B', 'a:b', 2974, 'x', '2026-10-01'),
                   (2, 'C', 'D', 'c:d', NULL, 'x', 'x');
            INSERT INTO people (id, name, canonical_name, anchor_checked_at, anchor_outcome)
            VALUES (1, 'DJ', 'dj', '2026-10-02T00:00:00+00:00', 'empty'), (2, 'Other', 'other', NULL, NULL);
            INSERT INTO sets (source, url, title, recorded_at, fetched_at) VALUES
                ('1001tracklists', 'u1', 'DJ @ Club, City 2026-10-07', NULL, 'x'),
                ('1001tracklists', 'u2', 'DJ @ Club 2026-10-07', '2026-09-30', 'x'),
                ('manual', 'u3', 'Radio Show', NULL, 'x');
            INSERT INTO settings (key, value, updated_at) VALUES
                ('model', '{"weights": {"popularity": 0.5, "djs": 0.2}, "version": 3}', 'x');
            """
        )

    db.migrate()

    with db.connect() as conn:
        signals = conn.execute("SELECT track_id, source, name, value FROM track_signals")
        assert [tuple(row) for row in signals] == [(1, "1001tracklists", "plays", 2974)]
        checks = conn.execute("SELECT person_id, source, outcome FROM search_target_checks")
        assert [tuple(row) for row in checks] == [(1, "1001tracklists", "empty")]
        dates = conn.execute("SELECT url, recorded_at, kind FROM tracklists ORDER BY url")
        assert [tuple(row) for row in dates] == [
            ("u1", "2026-10-07", "set"),
            ("u2", "2026-09-30", "set"),
            ("u3", None, "set"),
        ]
        assert db.settings.get(conn, "model")["weights"] == {
            "popularity_1001tracklists": 0.5,
            "djs": 0.2,
        }
        assert "plays" not in {row["name"] for row in conn.execute("PRAGMA table_info(tracks)")}


def test_migration_keeps_tidal_matches_and_misses_as_links(tmp_path) -> None:
    db = Database(tmp_path / "old.db")
    with db.connect() as conn:
        for number, script in enumerate(MIGRATIONS[:5], start=1):
            conn.executescript(f"{script}\nPRAGMA user_version = {number};")
        conn.executescript(
            """
            INSERT INTO tracks (id, artist, title, canonical_key, tidal_id, tidal_url,
                                tidal_checked_at, created_at, updated_at)
            VALUES (1, 'A', 'B', 'a:b', '42', 'https://tidal.com/browse/track/42', 't1', 'x', 'x'),
                   (2, 'C', 'D', 'c:d', NULL, NULL, 't2', 'x', 'x'),
                   (3, 'E', 'F', 'e:f', NULL, NULL, NULL, 'x', 'x');
            """
        )

    db.migrate()

    with db.connect() as conn:
        rows = conn.execute(
            "SELECT track_id, provider, external_id, url, checked_at FROM track_links"
        ).fetchall()
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(tracks)")}
    assert [tuple(row) for row in rows] == [
        (1, "tidal", "42", "https://tidal.com/browse/track/42", "t1"),
        (2, "tidal", None, None, "t2"),
    ]
    assert not {"tidal_id", "tidal_url", "tidal_checked_at"} & columns


def test_migration_renames_sets_to_tracklists_and_keeps_them(tmp_path) -> None:
    db = Database(tmp_path / "old.db")
    with db.connect() as conn:
        for number, script in enumerate(MIGRATIONS[:6], start=1):
            conn.executescript(f"{script}\nPRAGMA user_version = {number};")
        conn.executescript(
            """
            INSERT INTO tracks (id, artist, title, canonical_key, created_at, updated_at)
            VALUES (1, 'A', 'B', 'a:b', 'x', 'x');
            INSERT INTO people (id, name, canonical_name) VALUES (1, 'DJ', 'dj');
            INSERT INTO sets (id, source, url, title, fetched_at) VALUES (7, 's', 'u', 'T', 'x');
            INSERT INTO set_tracks (set_id, position, track_id) VALUES (7, 1, 1);
            INSERT INTO set_djs (set_id, person_id) VALUES (7, 1);
            """
        )

    db.migrate()

    with db.connect() as conn:
        assert [tuple(r) for r in conn.execute("SELECT id, kind, feed FROM tracklists")] == [
            (7, "set", None)
        ]
        assert db.tracklists.tracks_in(conn, 7)[0]["artist"] == "A"
        curators = conn.execute("SELECT tracklist_id, person_id FROM tracklist_curators")
        assert [tuple(r) for r in curators] == [(7, 1)]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        conn.execute("DELETE FROM tracklists WHERE id = 7")
        assert conn.execute("SELECT COUNT(*) FROM tracklist_tracks").fetchone()[0] == 0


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
        stored = db.tracklists.tracks_in(conn, first)
        djs = conn.execute("SELECT COUNT(*) FROM tracklist_curators").fetchone()[0]
    assert first == second
    assert [(t["artist"], t["owned"]) for t in stored] == [("Owned", 1), ("New", 0), ("New", 0)]
    assert djs == 2


def test_signals_keep_one_current_value_per_source(db: Database) -> None:
    with db.connect() as conn:
        for url, plays, source in (("a", 10, "x"), ("b", None, "x"), ("c", 12, "x"), ("d", 3, "y")):
            db.tracklists.save(
                conn,
                tracklist(url, ["DJ"], ["New - Tune"], source=source, plays={"New - Tune": plays}),
            )
            if url == "b":
                assert db.signals.all(conn)[1] == {("x", "plays"): 10}
        assert db.signals.all(conn) == {1: {("x", "plays"): 12, ("y", "plays"): 3}}
        assert conn.execute("SELECT COUNT(*) FROM track_signals").fetchone()[0] == 2


def test_event_comes_from_set_title() -> None:
    title = "Disco Lines @ Desert Sky, Coachella Festival Weekend 1, United States 2026-04-09"
    assert event_from_title(title) == "Desert Sky, Coachella Festival Weekend 1, United States"
    assert event_from_title("Radio Show 123") is None


def test_retire_saved_history_preserves_reviews_taste_and_delivery(tmp_path):
    import json

    db = Database(tmp_path / "saved-history.db")
    with db.connect() as conn:
        for number, script in enumerate(MIGRATIONS[:18], 1):
            conn.executescript(f"{script}\nPRAGMA user_version = {number};")
        conn.executescript("""
            INSERT INTO tracks (id, artist, title, canonical_key, created_at, updated_at)
                VALUES (1, 'Artist', 'Title', 'artist:title', 'then', 'then');
            INSERT INTO crates VALUES (1, 'Old selection', 'regular', '{}', 'then');
            INSERT INTO crate_tracks VALUES (1, 1, 1, '{"track_id":1}', 'top');
            INSERT INTO reviews VALUES (1, 'up', 'top', 'then');
            INSERT INTO review_history VALUES (1, 1, 'up', 'then', 'top', 1);
            INSERT INTO taste_reviews VALUES (1, 'up', 'then');
            INSERT INTO settings VALUES ('notes', '"Keep this taste"', 'then');
            INSERT INTO runs (id, kind, status, params, result, started_at)
                VALUES (1, 'crates-create', 'done', '{"name":"Old selection"}',
                        '{"id":1,"items":[{"track_id":1}]}', 'then'),
                       (2, 'sync', 'done', '{}',
                        '{"crate":{"id":1},"collection":{"tracks":1}}', 'then');
            INSERT INTO recommendation_presentations
                VALUES ('receipt', 'web', 'regular', 1, 1, 'then');
            INSERT INTO recommendation_exposures
                VALUES ('receipt', 1, 'delivered', 'then', 'top', '{}');
        """)
        kept = {
            table: [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")]
            for table in (
                "tracks",
                "reviews",
                "taste_reviews",
                "settings",
                "recommendation_exposures",
            )
        }
    db.migrate()
    db.migrate()
    with db.connect() as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert not {"crates", "crate_tracks"} & names
        for table, rows in kept.items():
            actual = [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")]
            if table == "settings":
                # Migration 22 additionally materialises the corrected Track age defaults.
                actual = [
                    r
                    for r in actual
                    if r[0] not in {"freshness_weight", "freshness_half_life_days"}
                ]
            assert actual == rows
        assert tuple(conn.execute("SELECT * FROM review_history").fetchone()) == (
            1,
            1,
            "up",
            "then",
            "top",
        )
        assert tuple(conn.execute("SELECT * FROM recommendation_presentations").fetchone()) == (
            "receipt",
            "web",
            "regular",
            1,
            "then",
        )
        assert tuple(conn.execute("SELECT params, result FROM runs WHERE id=1").fetchone()) == (
            "{}",
            "{}",
        )
        assert json.loads(conn.execute("SELECT result FROM runs WHERE id=2").fetchone()[0]) == {
            "collection": {"tracks": 1}
        }


def test_migration_removes_genre_descriptions_without_changing_mappings(tmp_path):
    db = Database(tmp_path / "old.db")
    with db.connect() as conn:
        for number, script in enumerate(MIGRATIONS[:36], start=1):
            conn.executescript(f"{script}\nPRAGMA user_version = {number};")
        conn.execute(
            "INSERT INTO genre_buckets VALUES (1,'House','house','Custom description',"
            "'active','musical','owner','')"
        )
        conn.execute("INSERT INTO genre_concepts VALUES (1,'House','house','style','owner')")
        conn.execute("INSERT INTO genre_memberships VALUES (1,1,'owner')")
        conn.execute("INSERT INTO genre_aliases VALUES ('house music','',1,'owner')")
        tid = legacy_track(conn, "Maker", "Tune")
        conn.execute("INSERT INTO genre_assignments VALUES (?,1,'collection','{}',1,'')", (tid,))
        before = {
            table: [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")]
            for table in (
                "genre_concepts",
                "genre_memberships",
                "genre_aliases",
                "genre_assignments",
            )
        }
    assert db.migrate() == db.migrate()
    with db.read() as conn:
        assert "definition" not in {
            r["name"] for r in conn.execute("PRAGMA table_info(genre_buckets)")
        }
        assert dict(conn.execute("SELECT * FROM genre_buckets").fetchone()) == {
            "id": 1,
            "name": "House",
            "name_key": "house",
            "state": "active",
            "kind": "musical",
            "origin": "owner",
            "updated_at": "",
        }
        for table, rows in before.items():
            assert [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")] == rows


def test_migration_removes_only_genre_interpretation_preferences(tmp_path):
    db = Database(tmp_path / "old.db")
    with db.connect() as conn:
        for number, script in enumerate(MIGRATIONS[:38], start=1):
            conn.executescript(f"{script}\nPRAGMA user_version = {number};")
        conn.execute(
            "INSERT INTO settings VALUES ('genre_policy', ?, 'original')",
            (
                '{"enabled":false,"minimum_recordings":9,"model_questions":17,'
                '"instructions":"Custom interpretation"}',
            ),
        )
        conn.execute(
            "INSERT INTO settings VALUES ('unrelated', ?, 'original')",
            ('{"instructions":"Keep these"}',),
        )
    assert db.migrate() == len(MIGRATIONS)
    assert db.migrate() == len(MIGRATIONS)
    with db.read() as conn:
        policy = db.genres.policy(conn)
        assert policy.enabled is False
        assert policy.minimum_recordings == 9
        assert policy.model_questions == 17
        assert "instructions" not in policy.model_dump()
        assert (
            conn.execute(
                "SELECT json_type(value,'$.instructions') FROM settings WHERE key='genre_policy'"
            ).fetchone()[0]
            is None
        )
        assert tuple(
            conn.execute("SELECT value,updated_at FROM settings WHERE key='unrelated'").fetchone()
        ) == ('{"instructions":"Keep these"}', "original")
