from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from conftest import add_set, own, review, track_id

from crate_digger.app.config import Tracklists1001Config
from crate_digger.db import Database
from crate_digger.discovery.search_plan import plan_searches

CONFIG = Tracklists1001Config()


def fit(db: Database, track: str, value: float) -> None:
    with db.connect() as conn:
        db.judgements.put(
            conn,
            f"test:{track}",
            track_id=track_id(db, track),
            model="gpt-6-luna",
            question="fit",
            value=value,
        )


def plan(db: Database, limit: int = 10, at: datetime | None = None, **settings) -> list[dict]:
    with db.connect() as conn:
        for key, value in settings.items():
            db.settings.set_taste(conn, key, value)
        return plan_searches(conn, CONFIG, db.settings.taste(conn), limit, at)


def seed_yield(db: Database) -> None:
    own(db, "Collection Artist - Owned")
    for index in range(2):
        tracks = [f"Gem {index}a - Track", f"Gem {index}b - Track"]
        add_set(db, f"https://example.test/good/{index}", ["Good DJ"], tracks)
        for track in tracks:
            fit(db, track, 0.9)
    add_set(db, "https://example.test/good/shared", ["Good DJ"], ["Shared - Track"])
    fit(db, "Shared - Track", 0.9)
    for index in range(3):
        add_set(
            db,
            f"https://example.test/plain/{index}",
            ["Plain DJ"],
            [f"Filler {index} - Track", "Shared - Track"],
        )
        fit(db, f"Filler {index} - Track", 0.3)


def test_cold_start_uses_preferences_then_the_collection(db: Database) -> None:
    own(db, "Collection Star - One", "Collection Star - Two", "Minor - One", "Blocked DJ - One")
    with db.connect() as conn:
        db.people.set_pref(conn, "Favourite DJ", "dj", "favourite")
        db.people.set_pref(conn, "Blocked DJ", "dj", "block")
        db.people.record_anchor_check(conn, db.people.find(conn, "Minor")["id"], "empty")

    now = [a["name"] for a in plan(db)]
    later = [a["name"] for a in plan(db, at=datetime.now(UTC) + timedelta(days=30))]

    assert now == ["Favourite DJ", "Collection Star"]
    assert later == ["Favourite DJ", "Collection Star", "Minor"]


def test_yield_counts_good_new_finds_with_shrinkage(db: Database) -> None:
    seed_yield(db)

    ranked = plan(db, anchor_exploration_share=0.0)

    by_name = {a["name"]: a for a in ranked}
    assert [a["name"] for a in ranked] == ["Good DJ", "Collection Artist", "Plain DJ"]
    # Shared - Track was first seen in Good DJ's set, so Plain DJ gets no credit for it.
    assert by_name["Good DJ"]["good_finds"] == 5 and by_name["Plain DJ"]["good_finds"] == 0
    average = 5 / 6
    assert by_name["Good DJ"]["yield"] == pytest.approx((5 + 3 * average) / (3 + 3), abs=1e-3)
    assert by_name["Collection Artist"]["yield"] == pytest.approx(average, abs=1e-3)


def test_reviews_override_fit_in_yield(db: Database) -> None:
    seed_yield(db)
    for track in ("Gem 0a - Track", "Gem 0b - Track", "Gem 1a - Track", "Gem 1b - Track"):
        review(db, track, "down")

    good = {a["name"]: a["good_finds"] for a in plan(db)}

    assert good["Good DJ"] == 1


def test_exploration_slots_go_to_the_least_known(db: Database) -> None:
    seed_yield(db)

    picks = plan(db, limit=2, anchor_exploration_share=0.5)

    assert [(a["name"], a["pool"]) for a in picks] == [
        ("Good DJ", "yield"),
        ("Collection Artist", "explore"),
    ]


def test_exploration_alternates_collection_artists_and_discovered_djs(db: Database) -> None:
    seed_yield(db)
    add_set(db, "https://example.test/new-dj", ["Stranger"], ["Stranger - Track"])
    fit(db, "Stranger - Track", 0.3)
    for index in range(3):
        tracks = [f"Second {index}a - Track", f"Second {index}b - Track"]
        add_set(db, f"https://example.test/second/{index}", ["Second DJ"], tracks)
        for track in tracks:
            fit(db, track, 0.9)

    picks = plan(db, limit=4, anchor_exploration_share=0.5)

    assert [(a["name"], a["pool"]) for a in picks] == [
        ("Second DJ", "yield"),
        ("Collection Artist", "explore"),
        ("Good DJ", "yield"),
        ("Stranger", "explore"),
    ]
