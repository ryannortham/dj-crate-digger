from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from conftest import add_set, own, review, track_id

from crate_digger.db import Database
from crate_digger.discovery.search_plan import plan_searches, search_candidates
from crate_digger.discovery.source import FetchConfig

CONFIG = FetchConfig()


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


def plan(
    db: Database,
    limit: int = 10,
    at: datetime | None = None,
    source: str = "1001tracklists",
    **settings,
) -> list[dict]:
    with db.connect() as conn:
        for key, value in settings.items():
            db.settings.set_taste(conn, key, value)
        return plan_searches(conn, CONFIG, db.settings.taste(conn), limit, source, at)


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


def test_cold_start_uses_collection_support_and_explicit_preferences(db: Database) -> None:
    own(db, "Collection Star - One", "Collection Star - Two", "Minor - One", "Blocked DJ - One")
    with db.connect() as conn:
        db.people.set_pref(conn, "Favourite DJ", "dj", "favourite")
        db.people.set_pref(conn, "Blocked DJ", "dj", "block")
        db.people.record_search_target_check(
            conn, db.people.find(conn, "Minor")["id"], "1001tracklists", "empty"
        )

    now = [a["name"] for a in plan(db)]
    later = [a["name"] for a in plan(db, at=datetime.now(UTC) + timedelta(days=30))]

    assert now == ["Collection Star", "Favourite DJ"]
    assert later == ["Collection Star", "Favourite DJ", "Minor"]


def test_yield_counts_good_new_finds_with_shrinkage(db: Database) -> None:
    seed_yield(db)

    ranked = plan(db, search_target_exploration_share=0.0)

    by_name = {a["name"]: a for a in ranked}
    assert [a["name"] for a in ranked] == ["Good DJ", "Collection Artist"]
    # Shared - Track was first seen in Good DJ's set, so Plain DJ gets no credit for it.
    assert by_name["Good DJ"]["good_finds"] == 5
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

    picks = plan(db, limit=2, search_target_exploration_share=0.5)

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

    picks = plan(db, limit=4, search_target_exploration_share=0.5)

    assert [(a["name"], a["pool"]) for a in picks] == [
        ("Second DJ", "yield"),
        ("Collection Artist", "explore"),
        ("Good DJ", "yield"),
        ("Stranger", "explore"),
    ]


def test_a_track_in_both_sources_is_credited_to_each_sources_first_set(db: Database) -> None:
    add_set(db, "https://a.test/1", ["DJ One"], ["New - Tune"])
    add_set(db, "https://b.test/1", ["DJ Two"], ["New - Tune"], source="crates")
    add_set(db, "https://a.test/2", ["DJ Two"], ["New - Tune"])
    fit(db, "New - Tune", 0.9)

    tracklists = {a["name"]: a for a in plan(db, search_target_exploration_share=0.0)}
    crates = {a["name"]: a for a in plan(db, source="crates", search_target_exploration_share=0.0)}

    assert (tracklists["DJ One"]["good_finds"], tracklists["DJ One"]["tracklists"]) == (1, 1)
    with db.read() as conn:
        candidates = search_candidates(conn, CONFIG, db.settings.taste(conn), "1001tracklists")
    two = next(r for r in candidates if r["name"] == "DJ Two")
    assert (two["good_finds"], two["tracklists"]) == (0, 1)
    assert "DJ Two" not in tracklists  # no collection support or demonstrated finds here
    assert set(crates) == {"DJ Two"} and crates["DJ Two"]["good_finds"] == 1


def test_unsearched_people_get_collection_support_but_no_inherited_success(db):
    seed_yield(db)
    own(db, "Collection Star - One", "Collection Star - Two")
    ranked = plan(db, search_target_exploration_share=0)
    star = next(r for r in ranked if r["name"] == "Collection Star")
    assert ranked[0]["name"] == "Collection Star"
    assert star["good_finds"] == 0 and star["yield"] > 0
    assert star["score"] == star["collection"]


def test_source_only_unknowns_appear_only_in_explicit_exploration_slots(db):
    for n in range(8):
        add_set(db, f"unknown:{n}", [f"Stranger {n}"], [f"Unowned {n} - Tune"])
    assert plan(db, search_target_exploration_share=0) == []
    picks = plan(db, limit=8, search_target_exploration_share=0.5)
    assert len(picks) == 4
    assert all(r["pool"] == "explore" and r["collection"] == 0 for r in picks)


def test_collection_exploration_respects_negative_dj_feedback(db):
    own(db, "Earlier - One", "Later - One", "Strong - One", "Strong - Two")
    with db.connect() as conn:
        db.people.set_pref(conn, "Earlier", "dj", "less")
    picks = plan(db, limit=3, search_target_exploration_share=0.5)
    assert picks[0]["name"] == "Strong"
    assert picks[1]["name"] == "Later" and picks[1]["pool"] == "explore"
    assert picks[2]["name"] == "Earlier"  # less remains a soft preference, not a block


def test_owned_remix_supports_its_remixer_not_the_original_artists_sets(db):
    own(db, "Original Artist - Song (Remixer Remix)", "Uncredited Artist - Song (Remix)")
    picks = plan(db, search_target_exploration_share=0)
    assert [r["name"] for r in picks] == ["Remixer"]
    with db.read() as conn:
        population = search_candidates(conn, CONFIG, db.settings.taste(conn), "1001tracklists")
    assert {r["name"] for r in population} == {"Original Artist", "Uncredited Artist", "Remixer"}
    own(db, "Original Artist - Their Own Track")
    assert "Original Artist" in {r["name"] for r in plan(db, search_target_exploration_share=0)}
