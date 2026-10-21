from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from conftest import add_set, own, review, track_id

from crate_digger.db import Database
from crate_digger.discovery.search_plan import good_new_finds, plan_searches, search_candidates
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


def test_fetched_sets_and_predicted_finds_never_supply_candidates_or_scores(db):
    own(db, "Collection Artist - Owned")
    before = plan(db)
    seed_yield(db)
    assert plan(db) == before
    assert [r["name"] for r in before] == ["Collection Artist"]
    assert all("good_finds" not in r and "yield" not in r and "tracklists" not in r for r in before)


def test_reviews_of_source_finds_do_not_become_selector_preferences(db):
    seed_yield(db)
    before = plan(db)
    for track in ("Gem 0a - Track", "Gem 0b - Track", "Gem 1a - Track", "Gem 1b - Track"):
        review(db, track, "up")
    assert plan(db) == before


def test_collection_exploration_does_not_depend_on_number_of_fetched_sets(db):
    own(db, "First - Owned", "Second - Owned")
    before = plan(db, limit=2, search_target_exploration_share=0.5)
    assert [(r["name"], r["pool"]) for r in before] == [("First", "yield"), ("Second", "explore")]
    for n in range(10):
        add_set(db, f"set:{n}", ["First", "Stranger"], ["Other - Tune"])
    assert plan(db, limit=2, search_target_exploration_share=0.5) == before


def test_source_only_person_requires_an_explicit_positive_preference(db):
    seed_yield(db)
    assert {r["name"] for r in plan(db)} == {"Collection Artist"}
    with db.connect() as conn:
        db.people.set_pref(conn, "Good DJ", "dj", "more")
    assert {r["name"] for r in plan(db)} == {"Good DJ", "Collection Artist"}


def test_good_finds_remain_a_reporting_fact_without_affecting_selection(db):
    add_set(db, "https://a.test/1", ["DJ One"], ["New - Tune"])
    add_set(db, "https://b.test/1", ["DJ Two"], ["New - Tune"], source="crates")
    fit(db, "New - Tune", 0.9)
    with db.read() as conn:
        assert sum(good_new_finds(conn, db.settings.taste(conn), "1001tracklists").values()) == 1
        assert sum(good_new_finds(conn, db.settings.taste(conn), "crates").values()) == 1
    assert plan(db) == plan(db, source="crates") == []


def test_unsearched_people_get_collection_support_but_no_inherited_success(db):
    seed_yield(db)
    own(db, "Collection Star - One", "Collection Star - Two")
    ranked = plan(db, search_target_exploration_share=0)
    star = next(r for r in ranked if r["name"] == "Collection Star")
    assert ranked[0]["name"] == "Collection Star"
    assert "good_finds" not in star and "yield" not in star
    assert star["score"] == star["collection"]


def test_source_only_unknowns_do_not_enter_automatic_exploration(db):
    for n in range(8):
        add_set(db, f"unknown:{n}", [f"Stranger {n}"], [f"Unowned {n} - Tune"])
    assert plan(db, search_target_exploration_share=0) == []
    picks = plan(db, limit=8, search_target_exploration_share=0.5)
    assert picks == []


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


def test_indirect_collection_credits_can_be_explored_without_inventing_support(db):
    own(db, "Original - Tune (Remixer Remix)", "Uncredited - Tune (Remix)")
    own(db, "Strong A - Song", "Strong B - Song", "Strong C - Song")
    picks = plan(db, limit=6, search_target_exploration_share=0.5)
    assert {"Original", "Remixer", "Uncredited"} <= {r["name"] for r in picks}
    assert all(r["pool"] == "explore" for r in picks if r["name"] in {"Original", "Uncredited"})
    assert all(r["collection"] == 0 for r in picks if r["name"] in {"Original", "Uncredited"})


@pytest.mark.parametrize("share, slots", [(0.1, 1), (0.2, 2), (0.35, 3), (0.5, 5)])
def test_exploration_changes_the_artists_not_just_their_labels(db, share, slots):
    for n in range(15):
        own(db, *(f"Artist {n:02d} - Track {i}" for i in range(15 - n)))
    regular = plan(db, limit=10, search_target_exploration_share=0)
    explored = plan(db, limit=10, search_target_exploration_share=share)
    regular_ids = {r["person_id"] for r in regular}
    picks = [r for r in explored if r["pool"] == "explore"]
    assert len(picks) == slots
    assert all(r["person_id"] not in regular_ids for r in picks)
    assert all(r["collection"] < regular[-1]["collection"] for r in picks)
    assert len({r["person_id"] for r in explored}) == 10
    assert explored == plan(db, limit=10, search_target_exploration_share=share)


def test_exploration_excludes_blocked_and_cooling_unfamiliar_people(db):
    own(db, "Familiar - One", "Familiar - Two", "Available - One", "Cooling - One", "Blocked - One")
    with db.connect() as conn:
        db.people.set_pref(conn, "Blocked", "dj", "block")
        db.people.record_search_target_check(
            conn, db.people.find(conn, "Cooling")["id"], "1001tracklists", "empty"
        )
    picks = plan(db, limit=2, search_target_exploration_share=0.5)
    assert [(r["name"], r["pool"]) for r in picks] == [
        ("Familiar", "yield"),
        ("Available", "explore"),
    ]
