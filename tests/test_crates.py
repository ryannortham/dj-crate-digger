from pathlib import Path

import pytest
from conftest import (
    FakeApi,
    add_set,
    cache_assessments,
    enable,
    judge,
    legacy_track,
    own,
    track_id,
    tracklist,
)

from crate_digger.app.config import AppConfig
from crate_digger.app.runner import Runner
from crate_digger.app.services import Services
from crate_digger.db import Database
from crate_digger.db.migrations import MIGRATIONS


@pytest.fixture
def services(tmp_path: Path) -> Services:
    return Services(
        AppConfig.model_validate(
            {"database": {"path": str(tmp_path / "db")}, "api": {"base_url": "https://music.test"}}
        )
    )


def seed(services):
    db = services.db
    first = tracklist(
        "https://test/1",
        ["Selector"],
        ["A - One", "B - Two"],
        title="Selector @ Festival 2026-10-01",
    )
    first.genres = ["Drum & Bass"]
    with db.connect() as conn:
        db.tracklists.save(conn, first)
    add_set(db, "https://test/2", ["Other"], ["B - Two", "C - Three"])
    return [track_id(db, name) for name in ["A - One", "B - Two", "C - Three"]]


def test_requested_crates_exclude_collection_metadata_variants(services):
    own(services.db, "John Summit, Venbee - Palm of My Hands (Odd Mob Extended Remix)")
    add_set(
        services.db,
        "https://test/owned-variant",
        ["Selector"],
        ["John Summit & venbee - Palm of My Hands (Odd Mob Remix)", "Other - New song"],
    )
    crate = services.crates_create(selector="Selector")
    assert [item["title"] for item in crate["items"]] == ["New song"]


def test_requested_crate_intent_cannot_reintroduce_global_plays(services, monkeypatch):
    ids = seed(services)
    enable(services.db)
    with services.db.connect() as conn:
        services.db.signals.observe(conn, ids[0], "1001tracklists", "plays", 999999)
    api = FakeApi()
    monkeypatch.setattr(services, "judge", lambda **kwargs: judge(services.db, api, **kwargs))
    first = services.crates_create(selector="Selector", intent="sunset set")
    requests = len(api.requests)
    assert requests > 0
    assert all("Plays across all 1001tracklists sets" not in str(r) for r in api.requests)
    with services.db.connect() as conn:
        services.db.signals.observe(conn, ids[0], "1001tracklists", "plays", 0)
    second = services.crates_create(selector="Selector", intent="sunset set")
    assert len(api.requests) == requests
    assert [i["track_id"] for i in first["items"]] == [i["track_id"] for i in second["items"]]


@pytest.mark.parametrize(
    "filters",
    [
        {"selector": "selector"},
        {"event": "festival"},
        {"event": "selector @"},
        {"genre": "drum & bass"},
        {"selector": "Selector", "genre": "Drum & Bass", "event": "Festival"},
    ],
)
def test_requests_select_stored_counted_tracklists(services, filters):
    ids = seed(services)
    crate = services.crates_create(**filters)
    assert {i["track_id"] for i in crate["items"]} == set(ids[:2])
    assert (
        crate["kind"] == "requested" and crate["url"] == f"https://music.test/crates/{crate['id']}"
    )
    assert not any(i["exploration"] for i in crate["items"])
    assert services.crates_list()["total"] == 1


def test_crate_keeps_order_request_and_tracks_after_reviews_and_queue_changes(services):
    ids = seed(services)
    crate = services.crates_create(selector="Selector", name="Keep me")
    services.tracks_review(ids[0], "up", crate_id=crate["id"])
    services.queue_list(1)
    current = services.crates_show(crate["id"])
    assert [i["track_id"] for i in current["items"]] == [i["track_id"] for i in crate["items"]]
    assert current["request"] == crate["request"] and current["name"] == "Keep me"
    assert next(i for i in current["items"] if i["track_id"] == ids[0])["verdict"] == "up"
    event = services.tracks_history(track_id=ids[0])["items"][0]
    assert event["crate_id"] == crate["id"] and event["queue_slot"] is None
    with pytest.raises(ValueError, match="not in crate"):
        services.tracks_review(ids[2], "up", crate_id=crate["id"])
    assert services.tracks_history(track_id=ids[2])["total"] == 0


def test_no_matches_blocked_and_excluded_never_save(services):
    ids = seed(services)
    with pytest.raises(ValueError, match="No matching"):
        services.crates_create(selector="Selector", event="Other")
    with services.db.connect() as conn:
        services.db.people.set_pref(conn, "Selector", "dj", "block")
    with pytest.raises(ValueError, match="No matching"):
        services.crates_create(selector="Selector")
    with services.db.connect() as conn:
        services.db.people.clear_pref(conn, "Selector", "dj")
        services.db.people.set_pref(conn, "A", "producer", "block")
    services.tracks_review(ids[1], "up")
    with pytest.raises(ValueError, match="No matching"):
        services.crates_create(selector="Selector")
    assert services.crates_list()["total"] == 0


@pytest.mark.parametrize("status,refuse", [(401, False), (500, False), (200, True)])
def test_intent_failure_or_refusal_saves_no_crate(services, monkeypatch, status, refuse):
    seed(services)
    enable(services.db)
    api = FakeApi(status=status, refuse=refuse)
    monkeypatch.setattr(services, "judge", lambda **kwargs: judge(services.db, api, persist=False))
    with pytest.raises(ValueError, match="Intent could not be applied"):
        services.crates_create(intent="new drum and bass")
    assert services.crates_list()["total"] == 0
    with services.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM judgements").fetchone()[0] == 0


def test_intent_requires_available_judge_and_success_judges_all_before_limit(services, monkeypatch):
    seed(services)
    with pytest.raises(ValueError, match="unavailable or disabled"):
        services.crates_create(intent="new drum and bass")
    enable(services.db)
    api = FakeApi()
    monkeypatch.setattr(services, "judge", lambda **kwargs: judge(services.db, api, persist=False))
    crate = services.crates_create(intent="new drum and bass", limit=1)
    assert len(crate["items"]) == 1 and len(api.requests) == 6
    assert crate["request"]["intent"] == "new drum and bass"
    assert services.settings_list()["notes"] == ""


def test_history_preserves_set_clear_slot_and_current_training_view(services):
    ids = seed(services)
    services.queue_list()
    services.tracks_review(ids[0], "up")
    services.tracks_review(ids[0], "down")
    services.tracks_review(ids[0], "clear")
    events = services.tracks_history(track_id=ids[0])
    assert [e["verdict"] for e in events["items"]] == ["clear", "down", "up"]
    assert len({e["queue_slot"] for e in events["items"]}) == 1
    assert all(e["current_verdict"] is None for e in events["items"])
    assert events["summary"]["then"]["clear"] == 1
    assert events["summary"]["now"]["unreviewed"] == 1
    assert services.ranker().labelled() == []
    assert services.tracks_history(verdict="up", limit=1)["total"] == 1
    assert services.tracks_history(limit=1, offset=1)["items"][0]["verdict"] == "down"
    assert services.tracks_history(month="1999-01")["total"] == 0
    with pytest.raises(ValueError, match="YYYY-MM"):
        services.tracks_history(month="2026-13")


def test_migration_backfills_without_changing_current_reviews(tmp_path):
    db = Database(tmp_path / "old.db")
    with db.connect() as conn:
        for script in MIGRATIONS[:7]:
            conn.executescript(script)
        conn.execute("PRAGMA user_version = 7")
        tid = legacy_track(conn, "Artist", "Title")
        conn.execute("INSERT INTO reviews VALUES (?, 'up', 'exploration', '2025-04-01')", (tid,))
        before = tuple(conn.execute("SELECT * FROM reviews").fetchone())
    db.migrate()
    db.migrate()
    with db.connect() as conn:
        assert tuple(conn.execute("SELECT * FROM reviews").fetchone()) == before
        events = conn.execute("SELECT * FROM review_history").fetchall()
        assert len(events) == 1 and events[0]["reviewed_at"] == "2025-04-01"
        assert events[0]["queue_slot"] == "exploration" and events[0]["crate_id"] is None


@pytest.mark.parametrize("outcome", ["done", "blocked", "failed", "empty"])
def test_sync_updates_current_ranking_without_saving_crates(services, monkeypatch, outcome):
    if outcome != "empty":
        seed(services)
    monkeypatch.setattr(services, "collection_sync", lambda **kwargs: {})

    def fetch(**kwargs):
        if outcome == "failed":
            raise RuntimeError("Fetch failed")
        return {"status": "blocked" if outcome == "blocked" else "done"}

    monkeypatch.setattr(services, "tracklists_fetch", fetch)
    run = Runner(services).run("sync", {})
    assert services.crates_list()["total"] == 0
    assert len(services.runs_list()) == 1
    if outcome in ("done", "empty"):
        queue = run["result"]["queue"]
        assert queue["total"] == len(services.queue_list(offline=True)["items"])
        assert "crate" not in run["result"]
        if queue["items"]:
            services.tracks_review(queue["items"][0]["track_id"], "up")
            event = services.tracks_history()["items"][0]
            assert event["queue_slot"] == "top" and event["crate_id"] is None


def test_crate_storage_rolls_back_header_and_items_on_failure(services):
    import sqlite3

    ids = seed(services)
    item = {"track_id": ids[0], "exploration": False}
    with pytest.raises(sqlite3.IntegrityError), services.db.connect() as conn:
        services.db.crates.save(conn, "Duplicate", "requested", {}, [item, item])
    assert services.crates_list()["total"] == 0


def test_sync_queue_failure_saves_no_crate(services, monkeypatch):
    seed(services)
    monkeypatch.setattr(services, "collection_sync", lambda **kwargs: {})
    monkeypatch.setattr(services, "tracklists_fetch", lambda **kwargs: {"status": "done"})

    def failed_queue(**kwargs):
        raise RuntimeError("Queue unavailable")

    monkeypatch.setattr(services, "queue_list", failed_queue)
    result = Runner(services).run("sync", {})
    assert result["status"] == "failed" and services.crates_list()["total"] == 0


def test_request_crate_does_not_borrow_last_live_queue_slot(services):
    ids = seed(services)
    services.queue_list()
    crate = services.crates_create(selector="Selector")
    services.tracks_review(ids[0], "up", crate_id=crate["id"])
    assert services.tracks_history(track_id=ids[0])["items"][0]["queue_slot"] is None
    with services.db.connect() as conn:
        assert (
            conn.execute("SELECT queue_slot FROM reviews WHERE track_id = ?", (ids[0],)).fetchone()[
                0
            ]
            is None
        )


def test_offline_intent_request_never_calls_backend(services, monkeypatch):
    seed(services)
    enable(services.db)
    api = FakeApi()
    monkeypatch.setattr(
        services, "judge", lambda **kwargs: judge(services.db, api, offline=True, persist=False)
    )
    with pytest.raises(ValueError, match="Intent could not be applied"):
        services.crates_create(intent="sunset")
    assert api.requests == [] and services.crates_list()["total"] == 0


def test_edit_preserves_original_requested_origin_even_from_regular_crate(services):
    ids = seed(services)
    cache_assessments(services)
    queue = services.queue_list()
    with services.db.connect() as conn:
        regular = services.db.crates.save(conn, "Regular", "regular", {}, queue["items"])
    requested = services.crates_create(selector="Selector")
    services.tracks_review(ids[0], "up", crate_id=requested["id"])
    services.tracks_review(ids[0], "down", crate_id=regular)
    with services.db.connect() as conn:
        assert (
            conn.execute("SELECT queue_slot FROM reviews WHERE track_id = ?", (ids[0],)).fetchone()[
                0
            ]
            is None
        )
    events = services.tracks_history(track_id=ids[0])["items"]
    assert events[0]["crate_id"] == regular and events[0]["queue_slot"] is None


def test_genre_request_uses_sets_not_charts(services):
    seed(services)
    chart = tracklist("https://test/chart", [], ["Chart - Only"])
    chart.kind = "chart"
    chart.genres = ["Drum & Bass"]
    with services.db.connect() as conn:
        services.db.tracklists.save(conn, chart)
    crate = services.crates_create(genre="Drum & Bass")
    assert "Chart" not in {item["artist"] for item in crate["items"]}


@pytest.mark.parametrize("key", ["searched", "feeds"])
def test_partial_fetch_errors_suppress_regular_crates(services, monkeypatch, key):
    seed(services)
    monkeypatch.setattr(services, "collection_sync", lambda **kwargs: {})
    monkeypatch.setattr(
        services,
        "tracklists_fetch",
        lambda **kwargs: {
            "status": "done",
            "sources": {
                "source": {
                    "status": "done",
                    key: [
                        {"outcome": "read" if key == "feeds" else "productive"},
                        {"outcome": "error"},
                    ],
                }
            },
        },
    )
    result = Runner(services).run("sync", {})
    assert result["status"] == "done"
    assert "failed" in result["result"]["ranking_skipped"]
    assert services.crates_list()["total"] == 0


def test_regular_crate_uses_current_recommendations(services):
    seed(services)
    cache_assessments(services)
    result = services.crates_create(name="Review now")
    assert result["kind"] == "regular"
    assert result["items"]


def test_sync_preserves_reviewed_search_list_after_collection_update(services, monkeypatch):
    seed(services)
    names = ["Second", "First", "Added"]
    seen = []
    monkeypatch.setattr(
        services,
        "collection_sync",
        lambda **kwargs: own(services.db, "Newly Imported - Song") or {},
    )
    monkeypatch.setattr(
        services, "tracklists_fetch", lambda **kwargs: seen.append(kwargs) or {"status": "done"}
    )
    services.sync(artists=names)
    assert seen[0]["artists"] == names
    assert services.crates_list()["total"] == 0


def test_empty_sync_selection_rejected_before_collection_writes(services, monkeypatch):
    monkeypatch.setattr(
        services, "collection_sync", lambda **kwargs: pytest.fail("Must validate first")
    )
    with pytest.raises(ValueError, match="Choose at least one"):
        services.sync(artists=[])


def test_preparation_updates_collection_before_assessment_without_training_or_crates(
    services, monkeypatch
):
    from test_search_selection import Scores
    from test_tracklists import OneSource

    from crate_digger.discovery.source import SearchResult

    source = OneSource(SearchResult())
    api = Scores()
    monkeypatch.setattr(services, "tracklist_sources", lambda *args: [source])
    monkeypatch.setattr(services, "judge", lambda **kw: judge(services.db, api, **kw))
    monkeypatch.setattr(
        services, "model_train", lambda **kw: pytest.fail("No training in preparation")
    )
    monkeypatch.setattr(
        services, "queue_list", lambda **kw: pytest.fail("No track ranking in preparation")
    )
    monkeypatch.setattr(
        services, "collection_sync", lambda **kw: own(services.db, "Newly Imported - Song") or {}
    )
    enable(services.db)
    run = Runner(services).run("sync", {"prepare_only": True})
    assert run["status"] == "done", run.get("error")
    details = run["result"]["tracklists"]["sources"][source.name]
    assert [r["name"] for r in details["plan"]] == ["Newly Imported"]
    assert source.calls == [] and len(api.requests) == 1
    assert services.crates_list()["total"] == 0
    assert run["result"]["prepared"]
    monkeypatch.setattr(
        services, "collection_sync", lambda **kw: pytest.fail("Validate before writes")
    )
    with pytest.raises(ValueError, match="explicit artist list"):
        services.sync(artists=["Named"], prepare_only=True)
