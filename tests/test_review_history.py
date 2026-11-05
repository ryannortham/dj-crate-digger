from pathlib import Path

import pytest
from conftest import (
    add_set,
    enable,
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
    return Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))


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
        assert events[0]["queue_slot"] == "exploration"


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
    assert len(services.runs_list()) == 1
    if outcome in ("done", "empty"):
        queue = run["result"]["queue"]
        assert queue["total"] == len(services.queue_list(offline=True)["items"])
        assert "crate" not in run["result"]
        if queue["items"]:
            services.tracks_review(queue["items"][0]["track_id"], "up")
            event = services.tracks_history()["items"][0]
            assert event["queue_slot"] == "top"


def test_sync_queue_failure_saves_no_crate(services, monkeypatch):
    seed(services)
    monkeypatch.setattr(services, "collection_sync", lambda **kwargs: {})
    monkeypatch.setattr(services, "tracklists_fetch", lambda **kwargs: {"status": "done"})

    def failed_queue(**kwargs):
        raise RuntimeError("Queue unavailable")

    monkeypatch.setattr(services, "queue_list", failed_queue)
    result = Runner(services).run("sync", {})
    assert result["status"] == "failed"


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


def test_empty_sync_selection_rejected_before_collection_writes(services, monkeypatch):
    monkeypatch.setattr(
        services, "collection_sync", lambda **kwargs: pytest.fail("Must validate first")
    )
    with pytest.raises(ValueError, match="Choose at least one"):
        services.sync(artists=[])


def test_preparation_updates_collection_without_judging_training_or_searching(
    services, monkeypatch
):
    from test_tracklists import OneSource

    from crate_digger.discovery.source import SearchResult

    source = OneSource(SearchResult())
    monkeypatch.setattr(services, "tracklist_sources", lambda *args: [source])
    monkeypatch.setattr(services, "judge", lambda **kw: pytest.fail("No selector judging"))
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
    assert source.calls == []
    assert run["result"]["prepared"]
    monkeypatch.setattr(
        services, "collection_sync", lambda **kw: pytest.fail("Validate before writes")
    )
    with pytest.raises(ValueError, match="explicit artist list"):
        services.sync(artists=["Named"], prepare_only=True)
