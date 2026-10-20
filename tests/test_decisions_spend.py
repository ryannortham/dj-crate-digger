"""Count actual mock Decisions requests through the owner-facing service paths."""

import pytest
from conftest import FakeApi, add_set, judge, legacy_track, track_id
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.db import Database
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.interfaces.api.app import create_app
from crate_digger.judging.questions import FIT
from crate_digger.ranking.cards import taste_card
from crate_digger.ranking.scorer import Ranker


@pytest.fixture
def library(tmp_path, monkeypatch):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    services.settings_set("judge_enabled", True)
    api = FakeApi()
    monkeypatch.setattr(services, "judge", lambda **kwargs: judge(services.db, api, **kwargs))
    add_set(
        services.db,
        "https://fixture.test/set",
        ["Selector"],
        [f"Artist {i} - Track {i}" for i in range(7)],
    )
    ids = [track_id(services.db, f"Artist {i} - Track {i}") for i in range(7)]
    return services, api, ids


def test_inspector_and_review_reads_never_judge_even_with_cold_cache(library):
    services, api, ids = library
    with TestClient(create_app(services, token="fixture")) as client:
        headers = {"Authorization": "Bearer fixture"}
        for tid in ids:
            detail = client.get(f"/api/tracks/{tid}", headers=headers).json()
            assert detail["appearances"] and detail["facts"]["sets"] == 1
            assert detail["values"].get("fit") is None
        response = client.post(
            f"/api/tracks/{ids[0]}/review", headers=headers, json={"verdict": "up"}
        )
        assert response.status_code == 200
        assert client.get(f"/api/tracks/{ids[0]}", headers=headers).json()["review"] == "up"
        for path in ("/api/tracks/reviewed", "/api/tracks/history", "/api/people"):
            assert client.get(path, headers=headers).status_code == 200
    assert api.requests == []


def test_reviews_evaluate_immediately_without_invalidating_cached_fit(library):
    services, api, ids = library
    services.traits_set(name="vocals", question="Does it have vocals?", weight=0.3)
    services.queue_list()
    assert len(api.requests) == 14  # fit and bundled trait questions per candidate
    for index, tid in enumerate(ids[:6]):
        result = services.tracks_review(tid, "up" if index < 3 else "down")
        services.tracks_show(ids[index + 1])
        services.queue_list()
        assert len(api.requests) == 14
    assert result["model"]["status"] == "neutral"
    assert result["model"]["validation"]["reason"] == "no_reliable_improvement"
    assert result["model"]["labels"] == {"up": 3, "down": 3, "dismiss": 0}
    assert all(
        value["fit"] == 0.5
        for value in services.ranker(services.judge(offline=True)).judgements(ids).values()
    )
    services.tracks_review(ids[0], "clear")
    services.tracks_review(ids[1], "dismiss")
    services.queue_list()
    assert len(api.requests) == 14


def test_explicit_training_refreshes_examples_once_and_never_leaks_self(library):
    services, api, ids = library
    services.queue_list()
    for index, tid in enumerate(ids[:6]):
        services.tracks_review(tid, "up" if index < 3 else "down")
    assert len(api.requests) == 7
    model = services.model_train()
    assert model["spend"]["requests"] == 6
    assert "Artist 0 - Track 0" in services.ranker().taste(None)
    assert "Artist 0 - Track 0" not in services.ranker().taste(ids[0])
    services.queue_list()
    assert len(api.requests) == 14  # six training tracks and the remaining candidate
    assert services.model_train()["spend"]["requests"] == 0
    assert services.queue_list()["spend"]["requests"] == 0
    # A cleared example still must not see itself in its frozen taste snapshot.
    services.tracks_review(ids[0], "clear")
    assert "Artist 0 - Track 0" not in services.ranker().taste(ids[0])
    assert services.queue_list()["spend"]["requests"] == 0
    services.model_train()
    assert "Artist 0 - Track 0" not in services.ranker().taste(None)


def test_training_below_minimum_labels_does_not_buy_unused_answers(library):
    services, api, ids = library
    for tid in ids[:3]:
        services.tracks_review(tid, "up")
    assert services.model_train()["status"] == "neutral"
    assert api.requests == []


def test_explicit_refresh_uses_current_feedback_without_restoring_cleared_dislikes(library):
    from crate_digger.ranking.taste import load

    services, api, ids = library
    services.settings_set("taste_model", "activity")
    services.tracks_review(ids[0], "down")
    services.model_train()
    services.tracks_review(ids[0], "clear")
    services.tracks_review(ids[1], "up")
    services.tracks_review(ids[2], "dismiss")
    with services.db.read() as conn:
        assert {r["track_id"]: r["review"] for r in load(conn)["recordings"]} == {ids[0]: "down"}
        history = [tuple(r) for r in conn.execute("SELECT * FROM review_history ORDER BY id")]
    services.model_train()
    with services.db.read() as conn:
        assert {r["track_id"]: r["review"] for r in load(conn)["recordings"]} == {ids[1]: "up"}
        assert [
            tuple(r) for r in conn.execute("SELECT * FROM review_history ORDER BY id")
        ] == history
    candidates = services.ranker().corpus.candidates()
    assert ids[0] in candidates
    assert ids[1] not in candidates and ids[2] not in candidates
    assert api.requests == []


def test_crates_reuse_base_and_intent_answers_without_saving_request_as_taste(library):
    services, api, _ = library
    first = services.crates_create(selector="Selector", limit=1)
    assert first["spend"]["requests"] == 7  # no hidden candidate shortlist
    repeated = services.crates_create(selector="Selector", limit=1)
    assert repeated["id"] != first["id"]
    assert repeated["spend"]["requests"] == 0
    assert services.queue_list()["spend"]["requests"] == 0
    intent = services.crates_create(intent="rolling bass")
    assert intent["spend"]["requests"] == 7
    assert services.crates_create(intent="rolling bass")["spend"]["requests"] == 0
    assert services.crates_create(intent="quiet sunset")["spend"]["requests"] == 7
    assert len(api.requests) == 21
    assert services.settings_list()["notes"] == ""
    services.crates_show(first["id"])
    assert len(api.requests) == 21
    add_set(services.db, "https://fixture.test/new", ["Other DJ"], ["Artist 0 - Track 0"])
    assert services.crates_create(intent="rolling bass")["spend"]["requests"] == 2


@pytest.mark.parametrize("outcome", ["done", "blocked", "partial", "failed", "dry-run"])
def test_only_successful_sync_applies_new_review_examples(library, monkeypatch, outcome):
    services, api, ids = library
    services.queue_list()
    services.tracks_review(ids[0], "up")
    monkeypatch.setattr(services, "collection_sync", lambda **kwargs: {})

    def fetch(**kwargs):
        if outcome == "failed":
            raise RuntimeError("fetch failed")
        return {
            "status": "blocked" if outcome == "blocked" else "done",
            "sources": {"source": {"feeds": [{"outcome": "error"}]}}
            if outcome == "partial"
            else {},
        }

    monkeypatch.setattr(services, "tracklists_fetch", fetch)
    if outcome == "failed":
        with pytest.raises(RuntimeError, match="fetch failed"):
            services.sync()
    else:
        services.sync(dry_run=outcome == "dry-run")
    assert ("Artist 0 - Track 0" in services.ranker().taste(None)) is (outcome == "done")
    assert len(api.requests) == (13 if outcome == "done" else 7)


def test_migration_preserves_reviews_and_seeds_the_existing_taste(tmp_path):
    db = Database(tmp_path / "previous.db")
    with db.connect() as conn:
        for migration in MIGRATIONS[:8]:
            conn.executescript(migration)
        conn.execute("PRAGMA user_version = 8")
        tid = legacy_track(conn, "Liked", "Track")
        db.reviews.set(conn, tid, "up", "top")
        reviews = [tuple(row) for row in conn.execute("SELECT * FROM reviews")]
        history = [tuple(row) for row in conn.execute("SELECT * FROM review_history")]
    with db.connect() as conn:
        candidate = legacy_track(conn, "New", "Track")
        selector = db.people.get_or_create(conn, "Selector")
        producer = db.people.get_or_create(conn, "New")
        conn.execute("INSERT INTO track_credits VALUES (?, ?, 'artist')", (candidate, producer))
        sid = conn.execute(
            "INSERT INTO tracklists(source,url,title,fetched_at) VALUES ('1001tracklists','https://fixture.test/set','Set','x')"
        ).lastrowid
        conn.execute("INSERT INTO tracklist_curators VALUES (?, ?)", (sid, selector))
        conn.executemany(
            "INSERT INTO tracklist_tracks VALUES (?, ?, ?, NULL)",
            [(sid, 1, tid), (sid, 2, candidate)],
        )
    old_card = (
        "Owner notes: none\nCore collection artists: none\nRecent additions: none\n"
        "Liked recommendations: Liked - Track\nAvoid tracks like these: none"
    )
    api = FakeApi()
    cached_judge = judge(db, api)
    with db.connect() as conn:
        old_evidence = (
            "Track: New - Track\nCredits: New (artist)\n"
            "Played in 1 fetched sets by 1 DJs\nDJs: Selector\n"
            "Events and venues: none\nSet genres: unknown\n"
            "Owned tracks played in the same sets: none"
        )
        old_input = f"{old_card}\n\n{old_evidence}"
        db.judgements.put(
            conn,
            cached_judge.input_hash(FIT, old_input),
            track_id=candidate,
            model=cached_judge.backend.model,
            question="fit",
            value=0.75,
        )
    db.migrate()
    db.migrate()
    with db.connect() as conn:
        assert [tuple(row) for row in conn.execute("SELECT * FROM reviews")] == reviews
        assert [tuple(row) for row in conn.execute("SELECT * FROM review_history")] == history
        assert conn.execute("SELECT track_id FROM taste_reviews").fetchone()[0] == tid
    services = Services(AppConfig.model_validate({"database": {"path": str(db.path)}}))
    ranker = services.ranker()
    with db.connect() as conn:
        assert taste_card(conn, ranker.corpus) == old_card
    assert "Liked - Track" not in ranker.taste(tid)
    assert Ranker(db, cached_judge).judgements([candidate])[candidate]["fit"] == 0.75
    assert api.requests == []
