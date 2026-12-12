"""Library filtering preserves eligibility, ordering and fresh cached facts."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from auth_helpers import create_owner_app as create_app
from conftest import add_set, cache_assessments, review, track_id
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services


@pytest.fixture
def services(tmp_path: Path):
    return Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))


def test_track_filters_search_all_artist_roles_and_text_before_paging(services):
    db = services.db
    names = ["Producer - Midnight (Remixer Remix)", "Other - Daylight"]
    add_set(db, "https://test/night", ["Selector", *[f"DJ {i}" for i in range(8)]], names)
    first = track_id(db, names[0])
    with db.connect() as conn:
        conn.execute("UPDATE tracks SET genre='Deep House' WHERE id=?", (first,))
        conn.execute("UPDATE tracklists SET title='Warehouse Sessions', event='Festival'")
    cache_assessments(services)
    full = services.queue_list(offline=True)
    ids = [row["track_id"] for row in full["items"]]
    for name in ("Producer", "Remixer", "Selector", "DJ 7"):
        with db.read() as conn:
            pid = db.people.find(conn, name)["id"]
        result = services.queue_list(1, offline=True, artists=[pid])
        assert result["items"] and result["total"] == (1 if name in ("Producer", "Remixer") else 2)
    for term in ("MIDNIGHT", " remixer ", "deep house"):
        result = services.queue_list(offline=True, contains=[term])
        assert [row["track_id"] for row in result["items"]] == [first]
    for term in ("warehouse sessions", "festival", "DJ 7"):
        result = services.queue_list(1, offline=True, offset=1, contains=[term])
        assert result["total"] == 2
        assert [row["track_id"] for row in result["items"]] == ids[1:]
        assert result["items"][0]["score"] == full["items"][1]["score"]
    assert services.queue_list(offline=True, contains=["missing", "midnight"])["total"] == 1
    options = services.queue_list(1, offline=True, filter_options=True)["filter_options"]
    assert {"Producer", "Remixer", "Selector", "DJ 7"} <= {a["name"] for a in options["artists"]}


def test_warm_filters_do_not_rerank_and_delivery_does_not_invalidate(services, monkeypatch):
    add_set(services.db, "https://test/one", ["Selector"], ["Producer - Song"])
    cache_assessments(services)
    first = services.queue_list(offline=True)
    monkeypatch.setattr(
        services, "_queue_list", lambda *a, **kw: pytest.fail("Unexpected reranking")
    )
    services.delivered(first, "web", session="test")
    with services.db.connect() as conn:
        services.db.runs.start(conn, "digs-prepare", {})
    result = services.queue_list(1, offline=True, contains=["song"])
    result["items"][0]["title"] = "Mutated client response"
    assert services.queue_list(offline=True)["items"][0]["title"] == "Song"


def test_review_and_metadata_changes_invalidate_both_views(services):
    db = services.db
    add_set(db, "https://test/one", ["Selector"], ["Producer - Song"])
    cache_assessments(services)
    assert services.queue_list(offline=True)["total"] == 1
    assert services.tracks_reviewed()["total"] == 0
    review(db, "Producer - Song", "up")
    assert services.queue_list(offline=True)["total"] == 0
    assert services.tracks_reviewed(verdicts=["up", "down"])["total"] == 1
    assert services.tracks_reviewed(verdicts=["dismiss"])["total"] == 0
    with db.connect() as conn:
        conn.execute("UPDATE tracks SET genre='Techno'")
    assert services.tracks_reviewed(contains=["techno"])["total"] == 1
    review(db, "Producer - Song", "down")
    assert services.tracks_reviewed(verdicts=["up"])["total"] == 0
    assert services.tracks_reviewed(verdicts=["down"])["total"] == 1
    with db.connect() as conn:
        db.reviews.clear(conn, track_id(db, "Producer - Song"))
    assert services.tracks_reviewed()["total"] == 0
    assert services.queue_list(offline=True)["total"] == 1


def test_filter_api_and_review_status_validation(services):
    add_set(services.db, "https://test/one", ["Selector"], ["Producer - Song"])
    review(services.db, "Producer - Song", "dismiss")
    with TestClient(create_app(services, token="test")) as client:
        headers = {"Authorization": "Bearer test"}
        result = client.get(
            "/api/tracks/reviewed?verdicts=dismiss&contains=selector", headers=headers
        )
        assert result.status_code == 200 and result.json()["total"] == 1
        assert client.get("/api/tracks/reviewed?verdicts=clear", headers=headers).status_code == 422
        assert client.get("/api/queue?artists=1").status_code == 401


def test_a_write_during_snapshot_build_cannot_publish_a_stale_cache(services, monkeypatch):
    db = services.db
    add_set(db, "https://test/one", ["Selector"], ["Producer - Song"])
    cache_assessments(services)
    original = services._queue_list

    def build(*args, **kwargs):
        result = original(*args, **kwargs)
        review(db, "Producer - Song", "up")
        return result

    monkeypatch.setattr(services, "_queue_list", build)
    services.queue_list(offline=True)
    monkeypatch.setattr(services, "_queue_list", original)
    assert services.queue_list(offline=True)["total"] == 0


def test_saved_genres_are_searchable_and_filterable_before_paging(services):
    db = services.db
    add_set(db, "https://test/one", ["Selector"], ["Producer - Song", "Other - Song"])
    cache_assessments(services)
    tid = track_id(db, "Producer - Song")
    with db.connect() as conn:
        bid = db.genres.bucket(conn, None, {"name": "House"})
        db.genres.assign(conn, [tid], bid, "exact_provider_bucket", {})
    result = services.queue_list(
        1, offline=True, genres=[bid], contains=["house"], filter_options=True
    )
    assert result["total"] == 1 and result["items"][0]["track_id"] == tid
    assert result["filter_options"]["genres"] == [{"id": bid, "name": "House"}]
    assert services.queue_list(offline=True, genres=[0])["total"] == 1


def test_prepared_queue_survives_restart_and_tracks_external_changes(services, monkeypatch):
    names = ["Producer - First", "Producer - Second", "Other - Third"]
    add_set(services.db, "test:cache", ["DJ"], names)
    cache_assessments(services)
    before = services.queue_list(offline=True, filter_options=True)
    services.prepare_library()
    restarted = Services(services.config)
    assert restarted.queue_list(offline=True, filter_options=True) == before

    first = before["items"][0]["track_id"]
    expected_track = services.tracks_show(first)
    with monkeypatch.context() as patch:

        def unexpected_rebuild(*args):
            pytest.fail("Serving a saved first page should not reconstruct the catalogue")

        patch.setattr(restarted._library_cache, "_load_catalogue", unexpected_rebuild)
        assert restarted.tracks_show(first) == expected_track
        delivery = restarted.delivered(before, "web", session="restart")
        with restarted.db.read() as conn:
            receipt = conn.execute(
                "SELECT identity FROM recommendation_exposures WHERE presentation_id=? AND track_id=?",
                (delivery["presentation_id"], first),
            ).fetchone()
        assert json.loads(receipt[0]) == expected_track["identity"]

    tid = track_id(services.db, names[0])
    services.tracks_review(tid, "up")
    changed = restarted.queue_list(offline=True, filter_options=True)
    assert tid not in {r["track_id"] for r in changed["items"]}
    detail = restarted.tracks_show(track_id(services.db, names[1]))

    # Rebuild from just the source tables to check the incremental result, including
    # shared producer feedback, the selection order, facets and the complete breakdown.
    with services.db.connect() as conn:
        conn.execute("DELETE FROM prepared_queue")
    fresh = Services(services.config)
    assert changed == fresh.queue_list(offline=True, filter_options=True)
    assert detail == fresh.tracks_show(track_id(services.db, names[1]))
    services.tracks_review(tid, "clear")
    assert restarted.queue_list(offline=True, filter_options=True) == before


def test_damaged_derived_queue_is_rebuilt_from_library(services):
    add_set(services.db, "test:cache", ["DJ"], ["Artist - Tune"])
    cache_assessments(services)
    expected = services.queue_list(offline=True)
    services.prepare_library()
    with services.db.connect() as conn:
        conn.execute("UPDATE prepared_queue SET payload=x'01', ranking=x'02'")
    restarted = Services(services.config)
    restarted.prepare_library()
    assert restarted.queue_list(offline=True) == expected


def test_rolled_back_facts_cannot_enter_shared_catalogue(services):
    db = services.db
    add_set(db, "test:rollback", ["DJ"], ["Artist - Original"])
    tid = track_id(db, "Artist - Original")
    with db.connect() as conn:
        conn.execute("UPDATE tracks SET title='Temporary' WHERE id=?", (tid,))
        assert services._library_cache.catalogue(conn).tracks[tid]["title"] == "Temporary"
        conn.rollback()
    with db.connect() as conn:
        conn.execute("UPDATE tracks SET title='Committed' WHERE id=?", (tid,))
    with db.read() as conn:
        assert services._library_cache.catalogue(conn).tracks[tid]["title"] == "Committed"


def test_next_day_reuses_assessments_and_recomputes_dated_scores(services, monkeypatch):
    from crate_digger.app import library_filters
    from crate_digger.ranking import corpus

    add_set(services.db, "test:dated", ["Selector"], ["Artist - Earlier"])
    add_set(services.db, "test:future", ["Selector"], ["Artist - Later"])
    add_set(services.db, "test:unknown", ["Selector"], ["Artist - Undated"])
    with services.db.connect() as conn:
        today = datetime.now(UTC).date()
        conn.executemany(
            "UPDATE tracklists SET recorded_at=? WHERE url=?",
            [
                (today.isoformat(), "test:dated"),
                ((today + timedelta(days=1)).isoformat(), "test:future"),
                (None, "test:unknown"),
            ],
        )
    cache_assessments(services)
    services.prepare_library()
    original = services.queue_list(offline=True)

    class Tomorrow(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(days=1)

    monkeypatch.setattr(library_filters, "datetime", Tomorrow)
    monkeypatch.setattr(corpus, "datetime", Tomorrow)
    restarted = Services(services.config)
    with monkeypatch.context() as patch:

        def unexpected_scoring(*args, **kwargs):
            pytest.fail("Advancing the date should preserve each saved assessment batch")

        patch.setattr(restarted._library_cache, "_load_catalogue", unexpected_scoring)
        updated = restarted.queue_list(offline=True)
        first = original["items"][0]["track_id"]
        detail = restarted.tracks_show(first)
    assert updated["total"] == original["total"] == 3
    assert original["items"][0]["title"] == "Earlier"
    assert updated["items"][0]["title"] == "Later"
    assert updated["items"][1]["score"] < original["items"][0]["score"]
    with services.db.connect() as conn:
        conn.execute("DELETE FROM prepared_queue")
    rebuilt = Services(services.config)
    assert rebuilt.queue_list(offline=True) == updated
    assert rebuilt.tracks_show(first) == detail
