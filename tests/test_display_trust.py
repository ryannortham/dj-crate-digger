"""People trust is a read-only projection; assessment contracts remain unchanged."""

import json

import pytest
from conftest import FakeApi, add_set, judge, legacy_track, track_id
from fastapi.testclient import TestClient
from test_artist_taste import collect
from test_evolving_taste import entry, save_history

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.interfaces.api.app import create_app
from crate_digger.models.owned import OwnedTrack
from crate_digger.ranking.requests import fit_requests


@pytest.fixture
def library(tmp_path, monkeypatch):
    app = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    app.settings_set("taste_model", "activity")
    app.settings_set("judge_enabled", True)
    add_set(app.db, "set", ["Selector"], ["Maker - Owned", "Maker - Candidate", "Maker - Vote"])
    collect(app.db, [OwnedTrack("rekordbox", "Maker", "Owned", play_count=0)])
    with app.db.connect() as conn:
        app.db.reviews.refresh_taste(conn)
        maker = app.db.people.find(conn, "Maker")["id"]
        selector = app.db.people.find(conn, "Selector")["id"]
    api = FakeApi()
    monkeypatch.setattr(app, "judge", lambda **kwargs: judge(app.db, api, **kwargs))
    return app, api, maker, selector


def display(app, person, role):
    detail = app.affinities_show(person, display=True)
    return detail.get("display_roles", detail["roles"])[role]


def assessment_keys(app):
    ranker = app.ranker(app.judge(offline=True))
    return {
        q.name: ranker.judge.input_hash(q, shared)
        for _, shared, questions in fit_requests(ranker, ranker.corpus.candidates())
        for q in questions
    }


def test_collection_supports_both_relevant_roles_without_changing_underlying_affinity(library):
    app, _, maker, selector = library
    assert app.affinities_show(maker)["roles"]["producer"]["value"] == 0
    assert display(app, maker, "producer")["value"] == pytest.approx(1 / 9)
    assert display(app, selector, "selector")["value"] == pytest.approx(1 / 9)
    assert display(app, maker, "selector")["value"] == 0
    assert display(app, selector, "producer")["value"] == 0
    assert display(app, maker, "producer")["evidence"]["collection_recordings"] == 1
    rows = app.people_list(role="dj")["items"]
    assert all(p["affinities"] == app.affinities_show(p["person_id"], display=True) for p in rows)


def test_listening_strengthens_trust_and_counts_each_person_once_per_session(library):
    app, _, maker, selector = library
    owned = track_id(app.db, "Maker - Owned")
    before = display(app, selector, "selector")["value"]
    save_history(app.db, [entry(owned, "s", "2026-10-01")])
    after = display(app, selector, "selector")
    assert after["value"] > before
    assert after["evidence"]["listening_sessions"] == 1
    collect(
        app.db,
        [
            OwnedTrack("rekordbox", "Maker", "Owned", play_count=0),
            OwnedTrack("rekordbox", "Maker", "Vote", play_count=0),
        ],
    )
    vote = track_id(app.db, "Maker - Vote")
    save_history(app.db, [entry(owned, "s", "2026-10-01"), entry(vote, "s", "2026-10-01")])
    both = display(app, maker, "producer")
    assert both["evidence"]["listening_sessions"] == 1
    assert both["evidence"]["listening_support"] == after["evidence"]["listening_support"]
    save_history(app.db, [entry(owned, "s", "2026-10-01"), entry(owned, "next", "2026-10-02")])
    assert display(app, maker, "producer")["evidence"]["listening_sessions"] == 2


def test_reviews_remain_live_and_unknown_or_dismissed_is_not_negative(library):
    app, api, maker, selector = library
    vote = track_id(app.db, "Maker - Vote")
    baseline = display(app, maker, "producer")["value"]
    app.tracks_review(vote, "up")
    assert display(app, maker, "producer")["value"] > baseline
    assert display(app, selector, "selector")["likes"] == 1
    app.tracks_review(vote, "down")
    assert display(app, maker, "producer")["value"] < 0
    app.tracks_review(vote, "dismiss")
    assert display(app, maker, "producer")["value"] == baseline
    app.tracks_review(vote, "clear")
    assert display(app, maker, "producer")["value"] == baseline
    assert api.requests == []


def test_remix_ownership_supports_its_maker_and_self_selection_is_excluded(library):
    app, _, _, selector = library
    add_set(app.db, "remix", ["Remixer"], ["Original - Song (Remixer Remix)"])
    collect(app.db, [OwnedTrack("rekordbox", "Original", "Song (Remixer Remix)", play_count=3)])
    with app.db.read() as conn:
        remixer = app.db.people.find(conn, "Remixer")["id"]
        original = app.db.people.find(conn, "Original")["id"]
    assert display(app, remixer, "producer")["value"] > 0
    assert app.affinities_show(remixer, display=True)["display_roles"]["selector"]["value"] == 0
    original_detail = app.affinities_show(original, display=True)
    assert original_detail.get("display_roles", original_detail["roles"])["producer"]["value"] == 0
    assert display(app, selector, "selector")["value"] == 0


def test_equivalent_owned_recordings_count_once_and_unknown_plays_stay_unknown(library):
    app, _, maker, _ = library
    with app.db.connect() as conn:
        legacy_track(conn, "Maker", "Owned (Original Mix)", owned=1)
        conn.execute("UPDATE owned_copies SET play_count=NULL")
    summary = display(app, maker, "producer")
    assert summary["evidence"]["collection_recordings"] == 1
    assert summary["evidence"]["undated_play_support"] == 0


def test_web_nudges_adjust_the_display_in_tenths_and_keep_receipts_idempotent(library):
    app, api, maker, _ = library
    before = display(app, maker, "producer")["value"]
    headers = {"Authorization": "Bearer test"}
    with TestClient(create_app(app, "test")) as client:
        body = {"role": "producer", "direction": 1, "operation_id": "display-step"}
        first = client.post(f"/api/affinities/{maker}/step", headers=headers, json=body).json()
        again = client.post(f"/api/affinities/{maker}/step", headers=headers, json=body).json()
        assert first == again
        assert first["display_roles"]["producer"]["value"] == pytest.approx(before + 0.1)
        assert first["roles"]["producer"]["value"] == pytest.approx(0.1)
        assert client.get(f"/api/affinities/{maker}", headers=headers).json() == first | {
            "applied": False
        }
    for _ in range(20):
        app.affinities_step(maker, "producer", -1, display=True)
    bounded = display(app, maker, "producer")
    assert bounded["value"] == -1
    app.affinities_step(maker, "producer", -1, display=True)
    assert display(app, maker, "producer")["adjustment"] == bounded["adjustment"]
    app.affinities_step(maker, "producer", 1, display=True)
    assert display(app, maker, "producer")["value"] == -0.9
    assert api.requests == []


def test_projection_preserves_assessment_payloads_cache_weights_and_existing_local_tuning(library):
    app, api, maker, _ = library
    app.queue_list()
    keys = assessment_keys(app)
    ranker = app.ranker(app.judge(offline=True))
    shared = ranker.taste(None)
    candidate = track_id(app.db, "Maker - Candidate")
    baseline = app.tracks_show(candidate)
    with app.db.read() as conn:
        saved = {
            table: [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")]
            for table in ("settings", "judgements", "taste_reviews", "reviews")
        }
    calls = len(api.requests)
    app.people_list(role="dj")
    app.affinities_show(maker, display=True)
    assert assessment_keys(app) == keys
    assert app.ranker().taste(None) == shared
    assert app.tracks_show(candidate) == baseline
    app.affinities_step(maker, "producer", 1, display=True)
    changed = app.tracks_show(candidate)
    assert changed["model_fit"] == baseline["model_fit"]
    assert changed["contributions"]["producer_feedback"] == pytest.approx(0.05)
    assert assessment_keys(app) == keys
    assert app.ranker().taste(None) == shared
    assert app.queue_list(offline=True)["assessment"]["withheld"] == 0
    assert len(api.requests) == calls
    assert "display_roles" not in json.dumps(api.requests)
    with app.db.read() as conn:
        assert all(
            [tuple(r) for r in conn.execute(f"SELECT * FROM {table}")] == rows
            for table, rows in saved.items()
        )
