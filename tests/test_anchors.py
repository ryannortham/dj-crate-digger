from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import FakeApi, add_set, judge, own, review, track_id

from crate_digger.anchors import select_anchors
from crate_digger.config import AppConfig, Tracklists1001Config
from crate_digger.db import Database
from crate_digger.ranking import Ranker
from crate_digger.services import Services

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


def anchors(db: Database, limit: int = 10, at: datetime | None = None, **settings) -> list[dict]:
    with db.connect() as conn:
        for key, value in settings.items():
            db.settings.set_taste(conn, key, value)
        return select_anchors(conn, CONFIG, db.settings.taste(conn), limit, at)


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

    now = [a["name"] for a in anchors(db)]
    later = [a["name"] for a in anchors(db, at=datetime.now(UTC) + timedelta(days=30))]

    assert now == ["Favourite DJ", "Collection Star"]
    assert later == ["Favourite DJ", "Collection Star", "Minor"]


def test_yield_counts_good_new_finds_with_shrinkage(db: Database) -> None:
    seed_yield(db)

    ranked = anchors(db, anchor_exploration_share=0.0)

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

    good = {a["name"]: a["good_finds"] for a in anchors(db)}

    assert good["Good DJ"] == 1


def test_exploration_slots_go_to_the_least_known(db: Database) -> None:
    seed_yield(db)

    picks = anchors(db, limit=2, anchor_exploration_share=0.5)

    assert [(a["name"], a["pool"]) for a in picks] == [
        ("Good DJ", "yield"),
        ("Collection Artist", "explore"),
    ]


def test_decisions_switch_on_when_a_key_is_configured(db: Database, monkeypatch) -> None:
    assert Ranker(db, judge(db, FakeApi())).judge is not None
    with db.connect() as conn:
        db.settings.set_taste(conn, "decisions_enabled", False)
    assert Ranker(db, judge(db, FakeApi())).judge is None

    with db.connect() as conn:
        db.settings.set_taste(conn, "decisions_enabled", None)
    monkeypatch.delenv("CRATE_DIGGER_TEST_KEY")
    assert Ranker(db, judge(db, FakeApi())).judge is None


def test_clean_install_status_lists_next_steps(tmp_path: Path) -> None:
    config = AppConfig.model_validate(
        {
            "database": {"path": str(tmp_path / "db")},
            "tracklists_1001": {"user_data_dir": str(tmp_path / "profile")},
            "tidal": {"session_path": str(tmp_path / "tidal.json")},
        }
    )

    steps = " ".join(Services(config).status()["next_steps"])

    for expected in (
        "crate-digger sync",
        "harvest --interactive",
        "CRATE_DIGGER_OPENAI_API_KEY",
        "tidal-login",
    ):
        assert expected in steps


def test_reviews_record_their_queue_slot_for_eval(tmp_path: Path) -> None:
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    for index in range(20):
        add_set(services.db, f"https://example.test/{index}", [f"DJ {index}"], [f"A{index} - T"])
    with services.db.connect() as conn:
        services.db.settings.set_taste(conn, "queue_size", 10)
    items = services.queue()["items"]
    top = next(i for i in items if not i["exploration"])
    explore = next(i for i in items if i["exploration"])

    services.review(top["track_id"], "up")
    services.review(explore["track_id"], "down")

    report = services.evaluate(decisions=False)["queue_reviews"]
    assert report == {
        "top": {"reviews": 1, "up_rate": 1.0},
        "exploration": {"reviews": 1, "up_rate": 0.0},
    }


def test_exploration_alternates_collection_artists_and_discovered_djs(db: Database) -> None:
    seed_yield(db)
    add_set(db, "https://example.test/new-dj", ["Stranger"], ["Stranger - Track"])
    fit(db, "Stranger - Track", 0.3)
    for index in range(3):
        tracks = [f"Second {index}a - Track", f"Second {index}b - Track"]
        add_set(db, f"https://example.test/second/{index}", ["Second DJ"], tracks)
        for track in tracks:
            fit(db, track, 0.9)

    picks = anchors(db, limit=4, anchor_exploration_share=0.5)

    assert [(a["name"], a["pool"]) for a in picks] == [
        ("Second DJ", "yield"),
        ("Collection Artist", "explore"),
        ("Good DJ", "yield"),
        ("Stranger", "explore"),
    ]
