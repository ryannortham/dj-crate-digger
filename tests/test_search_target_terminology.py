from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from conftest import add_set, own, review, track_id

from crate_digger.app.config import AppConfig
from crate_digger.db import Database
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.discovery.search_plan import plan_searches
from crate_digger.discovery.source import FetchConfig


@pytest.fixture
def previous_db(tmp_path) -> Database:
    db = Database(tmp_path / "previous.db")
    with db.connect() as conn:
        for number, script in enumerate(MIGRATIONS[:12], start=1):
            conn.executescript(f"{script}\nPRAGMA user_version = {number};")
    return db


def snapshot(db: Database) -> dict[str, list[tuple]]:
    with db.connect() as conn:
        tables = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        return {
            row[0]: [tuple(r) for r in conn.execute(f'SELECT * FROM "{row[0]}" ORDER BY rowid')]
            for row in tables
        }


def test_search_target_migration_preserves_custom_settings_and_populated_history(
    previous_db, monkeypatch
):
    db = previous_db
    own(db, "Collection Artist - Owned")
    # Seed the old schema without invoking hooks added for later tables.
    with monkeypatch.context() as patch:
        patch.setattr("crate_digger.db.tracklists.outcomes.discover", lambda *args: None)
        add_set(db, "https://example.test/1", ["DJ"], ["Collection Artist - Owned", "New - Find"])
    tid = track_id(db, "New - Find")
    review(db, "New - Find", "up")
    custom = {
        "anchor_good_fit": 0.61,
        "anchor_prior_sets": 7.5,
        "anchor_exploration_share": 0.37,
        "anchor_dj_adjustments": {"less": -0.7, "more": 0.4, "favourite": 1.3},
    }
    with db.connect() as conn:
        person = db.people.find(conn, "DJ")["id"]
        conn.executemany(
            "INSERT INTO anchor_checks VALUES (?, ?, ?, ?)",
            [
                (person, "1001tracklists", "2026-10-15", "empty"),
                (person, "other", "2026-10-01", "productive"),
            ],
        )
        for key, value in custom.items():
            db.settings.put(conn, key, value)
        db.settings.put(conn, "search_target_unrelated", {"keep": True})
        db.settings.put(conn, "model", {"weights": {"fit": 0.9}})
        db.judgements.put(
            conn, "cached-input", track_id=tid, model="test", question="fit", value=0.8
        )
        conn.execute("INSERT INTO person_prefs VALUES (?, 'dj', 'more', 'then')", (person,))
        conn.execute("INSERT INTO taste_reviews SELECT track_id, verdict, reviewed_at FROM reviews")
        conn.execute(
            "INSERT INTO track_links (track_id, provider, external_id, url, checked_at, evidence) "
            "VALUES (?, 'test', 'id', 'https://example.test/listen', 'then', '{}')",
            (tid,),
        )
    before = snapshot(db)

    assert db.migrate() == len(MIGRATIONS)

    expected = dict(before)
    expected.pop("crates")
    expected.pop("crate_tracks")
    expected.pop("traits")
    expected["review_history"] = [row[:-1] for row in expected["review_history"]]
    expected["person_prefs"] = [
        (*row, "all_credits" if row[1] == "producer" else row[1])
        for row in expected["person_prefs"]
    ]
    expected["run_events"] = []
    expected["person_artwork"] = []
    expected["search_target_checks"] = expected.pop("anchor_checks")
    expected["settings"] = [
        (key.replace("anchor_", "search_target_", 1) if key in custom else key, value, timestamp)
        for key, value, timestamp in expected["settings"]
        if key != "anchor_prior_sets"
    ]
    actual = snapshot(db)
    expected["library_revision"] = [(1, 0, 0, 0)]
    # Migration 22 additionally materialises the corrected Track age defaults.
    defaults = [
        row
        for row in actual["settings"]
        if row[0] in {"freshness_weight", "freshness_half_life_days"}
    ]
    assert {key: value for key, value, _ in defaults} == {
        "freshness_weight": "1.0",
        "freshness_half_life_days": "180",
    }
    expected["settings"].extend(defaults)
    # Acquisition replay cursors carry a database epoch even before the first job.
    assert len(actual["download_epoch"]) == 1
    assert len(actual["download_epoch"][0][1]) == 32
    expected["download_epoch"] = actual["download_epoch"]
    for table in actual.keys() - expected.keys():
        assert actual[table] == []
        expected[table] = []
    assert actual == expected
    assert db.migrate() == len(MIGRATIONS)
    assert snapshot(db) == expected
    with db.connect() as conn:
        settings = db.settings.taste(conn).model_dump()
        for key, value in custom.items():
            if key == "anchor_prior_sets":
                assert "search_target_prior_sets" not in settings
            else:
                assert settings[key.replace("anchor_", "search_target_", 1)] == value
        assert len(db.people.search_target_checks(conn, "1001tracklists")) == 1
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert (
            conn.execute("SELECT name FROM sqlite_temp_master WHERE type = 'trigger'").fetchall()
            == []
        )


@pytest.mark.parametrize("suffix", ["good_fit", "exploration_share", "dj_adjustments"])
def test_search_target_migration_conflicts_roll_back_and_can_be_resolved(previous_db, suffix):
    db = previous_db
    with db.connect() as conn:
        db.settings.put(conn, "anchor_prior_sets", 7.5)
        db.settings.put(conn, f"anchor_{suffix}", {"custom": "old"})
        db.settings.put(conn, f"search_target_{suffix}", {"custom": "new"})
        # Neither another renamed setting nor unrelated data may be lost on failure.
        db.settings.put(conn, "anchor_extra", "untouched")
    before = snapshot(db)

    with pytest.raises(sqlite3.IntegrityError, match="resolve duplicate settings before retrying"):
        db.migrate()

    assert snapshot(db) == before
    with db.connect() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 12
        conn.execute("DELETE FROM settings WHERE key = ?", (f"search_target_{suffix}",))
    db.migrate()
    with db.connect() as conn:
        assert db.settings.get(conn, f"search_target_{suffix}") == {"custom": "old"}
        assert db.settings.get(conn, f"anchor_{suffix}") is None


def test_migration_preserves_settings_already_using_search_target_names(previous_db):
    with previous_db.connect() as conn:
        previous_db.settings.put(conn, "search_target_exploration_share", 0.39)
    previous_db.migrate()
    with previous_db.connect() as conn:
        assert previous_db.settings.taste(conn).search_target_exploration_share == 0.39


@pytest.mark.parametrize(
    ("old", "new", "value"),
    [
        ("max_anchor_artists", "max_search_targets", 4),
        ("anchor_cooldown_productive_hours", "search_target_cooldown_productive_hours", 11),
        ("anchor_cooldown_empty_hours", "search_target_cooldown_empty_hours", 12),
        ("anchor_cooldown_error_hours", "search_target_cooldown_error_hours", 13),
    ],
)
def test_old_fetch_config_names_are_rejected_with_replacements(old, new, value):
    for data in ({old: value}, {old: value, new: value + 1}):
        with pytest.raises(ValueError, match=rf"fetch\.{old}.*fetch\.{new}"):
            AppConfig.model_validate({"fetch": data})
    assert getattr(AppConfig.model_validate({"fetch": {new: value}}).fetch, new) == value


def test_migrated_cooldowns_remain_per_source_and_keep_their_boundaries(previous_db):
    db = previous_db
    own(db, "Collection Artist - Owned")
    at = datetime(2026, 10, 16, tzinfo=UTC)
    with db.connect() as conn:
        person = db.people.find(conn, "Collection Artist")["id"]
        conn.execute(
            "INSERT INTO anchor_checks VALUES (?, 'first', ?, 'empty')", (person, at.isoformat())
        )
        db.settings.put(conn, "anchor_exploration_share", 0.37)
    db.migrate()
    config = FetchConfig(search_target_cooldown_empty_hours=12)
    with db.connect() as conn:
        settings = db.settings.taste(conn)
        assert plan_searches(conn, config, settings, 10, "first", at + timedelta(hours=11)) == []
        assert (
            plan_searches(conn, config, settings, 10, "first", at + timedelta(hours=12))[0][
                "person_id"
            ]
            == person
        )
        assert plan_searches(conn, config, settings, 10, "other", at)[0]["person_id"] == person
