"""Incremental assessment budgets, durable fits and bounded external evidence."""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from conftest import FakeApi, add_set, judge, own, track_id

from crate_digger.app.config import AppConfig
from crate_digger.app.runner import Runner
from crate_digger.app.services import Services
from crate_digger.ranking import refresh, taste
from crate_digger.ranking.context import balanced_reviews


@pytest.fixture
def app(tmp_path, monkeypatch):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))

    services.settings_set("judge_enabled", True)
    services.settings_set("freshness_weight", 0)
    api = FakeApi()
    monkeypatch.setattr(services, "judge", lambda **kwargs: judge(services.db, api, **kwargs))
    monkeypatch.setattr("crate_digger.app.services.artwork.optional", lambda *a, **kw: {})
    return services, api


def update(app, previous, progress=None):
    result = {"status": "done"}
    app._refresh_recommendations(result, {}, progress, history=False, previous=previous)
    return result


def test_bootstrap_assesses_every_new_recording_and_no_review_training(app, monkeypatch):
    app, api = app
    previous = refresh.begin(app)
    add_set(app.db, "first", ["Selector"], [f"Maker {i} - Tune" for i in range(701)])
    monkeypatch.setattr(app, "model_train", lambda **kw: pytest.fail("Implicit paid training"))
    result = update(app, previous)
    assert result["status"] == "done"
    assert result["queue"]["assessment"]["refresh"] == {
        "new": 701,
        "existing": 0,
        "limit": 500,
        "refreshed": 701,
        "failed": 0,
    }
    assert len(api.requests) == 4
    assert sum(len(r["questions"]) for r in api.requests) == 701
    for request in api.requests:
        evidence = request["input"][0]["content"][1]["text"]
        for question in request["questions"]:
            tid = int(question["name"].removeprefix("fit_"))
            assert f"recording_id: {tid}\n" in evidence
            assert "Track:" not in question["instructions"]
            assert "independently of other candidates" in question["instructions"]
    assert result["queue"]["assessment"]["current"] == 701
    assert result["queue"]["assessment"]["withheld"] == 0
    with app.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM track_assessments").fetchone()[0] == 701


def test_all_new_plus_previous_top_500_preserves_the_rest_and_excludes_ineligible(app):
    app, api = app
    add_set(app.db, "old", ["Selector"], [f"Maker {i:04} - Tune" for i in range(605)])
    with app.db.connect() as conn:
        app.db.reviews.refresh_taste(conn)
    old = app.queue_list()
    previous = refresh.begin(app)  # Adopt pre-policy exact cached answers.
    with app.db.read() as conn:
        receipts = [dict(r) for r in conn.execute("SELECT * FROM track_assessments")]
    own(app.db, "Maker 0000 - Tune")
    app.tracks_review(track_id(app.db, "Maker 0001 - Tune"), "up")
    app.prefs_set("Maker 0002", "producer", "block")
    add_set(app.db, "new", ["Selector"], [f"New {i} - Tune" for i in range(23)])
    app.settings_set("activity_session_half_life", 7)
    api.requests.clear()
    result = update(app, previous)
    assessment = result["queue"]["assessment"]
    assert assessment["refresh"] == {
        "new": 23,
        "existing": 500,
        "limit": 500,
        "refreshed": 523,
        "failed": 0,
    }
    assert assessment["withheld"] == 0
    assert assessment["retained"] == 102
    asked = {int(q["name"].removeprefix("fit_")) for r in api.requests for q in r["questions"]}
    expected_old = [r["track_id"] for r in old["items"]][3:503]
    assert asked.intersection(previous["before"]) == set(expected_old)
    retained = next(r for r in result["queue"]["items"] if r["assessment"]["status"] == "retained")
    original = next(r for r in receipts if r["track_id"] == retained["track_id"])
    assert retained["assessment"]["assessed_at"] == original["assessed_at"]
    assert retained["assessment"]["context_id"] == original["context_id"]
    calls = len(api.requests)
    assert app.queue_list(offline=True)["assessment"]["retained"] == 102
    assert len(api.requests) == calls
    # Adoption on later runs must not replace a refreshed receipt with the old full context.
    with app.db.read() as conn:
        before = [
            tuple(r) for r in conn.execute("SELECT * FROM track_assessments ORDER BY track_id")
        ]
    refresh.begin(app)
    with app.db.read() as conn:
        assert [
            tuple(r) for r in conn.execute("SELECT * FROM track_assessments ORDER BY track_id")
        ] == before


def test_failed_new_tracks_remain_pending_and_retry_does_not_refresh_every_candidate(
    app, monkeypatch
):
    app, api = app
    previous = refresh.begin(app)
    add_set(app.db, "one", ["Selector"], ["Maker - Old"])
    update(app, previous)
    previous = refresh.begin(app)
    add_set(app.db, "two", ["Selector"], ["New - One", "New - Two"])
    app.settings_set("assessment_refresh_limit", 0)
    api.refuse = True

    def sync(*, progress):
        result = {"status": "done"}
        app._refresh_recommendations(result, {}, progress, history=False, previous=previous)
        return result

    monkeypatch.setattr(app, "sync", sync)
    run = Runner(app).run("sync", {})
    assert run["status"] == "done"
    stage = next(s for s in run["progress"]["stages"] if s["id"] == "recommendations")
    assert stage["status"] == "done"
    assert "no usable answer after one retry" in stage["warning"]
    assert "New — One" in stage["warning"]
    assert "2 pending" in stage["detail"]
    assert any(a["detail"] == "Retrying 2 unanswered assessments once" for a in stage["activity"])
    result = run["result"]
    assert result["status"] == "done"
    assert "error" not in result
    assert result["queue"]["assessment"]["refresh"]["failed"] == 2
    api.refuse = False
    api.requests.clear()
    result = app.assessments_retry()
    assert result["status"] == "done"
    assert len(api.requests) == 1 and len(api.requests[0]["questions"]) == 2
    assert app.queue_list(offline=True)["assessment"]["ready"] == 3
    with app.db.read() as conn:
        assert app.db.settings.get(conn, "assessment_refresh_pending") == []
        assert app.db.settings.get(conn, "assessment_refresh_retry") == []


def test_unanswered_uniform_batch_stays_unknown_after_one_bounded_retry(app):
    app, api = app
    previous = refresh.begin(app)
    add_set(app.db, "unanswered", ["Selector"], ["Maker - One", "Other - Two"])
    api.refuse = True
    result = update(app, previous)
    assert result["status"] == "partial"
    assert result["queue"]["assessment"]["withheld"] == 2
    assert len(api.requests) == 2
    assert len(api.requests[0]["questions"]) == 2
    with app.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM track_assessments").fetchone()[0] == 0


def test_dig_retries_only_unanswered_tracks_and_checkpoints_the_recovered_answer(app, monkeypatch):
    app, api = app
    previous = refresh.begin(app)
    add_set(app.db, "retry", ["Selector"], ["Maker - One", "Other - Two"])
    missing = track_id(app.db, "Maker - One")

    def reply(request):
        response = api(request)
        body = response.json()
        if len(api.requests) == 1:
            body["answers"] = [a for a in body["answers"] if a["name"] != f"fit_{missing}"]
        return httpx.Response(200, json=body)

    monkeypatch.setattr(app, "judge", lambda **kwargs: judge(app.db, reply, **kwargs))
    events = []
    result = update(app, previous, lambda event, payload: events.append((event, payload)))
    assert result["status"] == "done"
    assert result["queue"]["assessment"]["refresh"]["failed"] == 0
    assert len(api.requests) == 2
    assert [q["name"] for q in api.requests[1]["questions"]] == [f"fit_{missing}"]
    assert any(event == "assessment_retrying" and p["count"] == 1 for event, p in events)
    calls = len(api.requests)
    assert app.queue_list(offline=True)["assessment"]["ready"] == 2
    assert len(api.requests) == calls


def test_cached_batch_answers_survive_new_batch_membership_and_recheck_changed_evidence(app):
    app, api = app
    previous = refresh.begin(app)
    add_set(app.db, "original", ["Selector"], [f"Maker {i} - Tune" for i in range(201)])
    update(app, previous)
    calls = len(api.requests)
    target = track_id(app.db, "Maker 0 - Tune")
    assert app.tracks_show(target)["assessment"]["status"] == "current"
    app.ranker(app.judge()).judgements([target])
    assert len(api.requests) == calls
    add_set(app.db, "changed", ["Another selector"], ["Maker 0 - Tune", "Fresh - Tune"])
    fresh = track_id(app.db, "Fresh - Tune")
    result = app.queue_list()
    assert len(api.requests) == calls + 1
    assert {q["name"] for q in api.requests[-1]["questions"]} == {f"fit_{target}", f"fit_{fresh}"}
    assert result["assessment"]["current"] == 202
    calls = len(api.requests)
    assert app.queue_list(offline=True)["assessment"]["current"] == 202
    assert len(api.requests) == calls


def test_never_assessed_backlog_gets_a_first_assessment_beyond_refresh_limit(app):
    app, api = app
    add_set(app.db, "before-policy", ["Selector"], [f"New {i} - Tune" for i in range(17)])
    app.settings_set("assessment_refresh_limit", 0)
    result = update(app, refresh.begin(app))
    assert result["queue"]["assessment"]["refresh"]["new"] == 17
    assert result["queue"]["assessment"]["ready"] == 17
    assert len(api.requests) == 1


def test_retained_fit_uses_its_original_review_baseline(app):
    app, api = app
    previous = refresh.begin(app)
    add_set(app.db, "one", ["Selector"], ["Maker - Vote", "Maker - Target"])
    update(app, previous)
    target = track_id(app.db, "Maker - Target")
    vote = track_id(app.db, "Maker - Vote")
    app.settings_set("assessment_refresh_limit", 0)
    app.tracks_review(vote, "up")
    before = app.tracks_show(target)
    assert before["contributions"]["producer_feedback"] > 0
    update(app, refresh.begin(app))
    retained = app.tracks_show(target)
    assert retained["assessment"]["status"] == "retained"
    assert (
        retained["contributions"]["producer_feedback"]
        == before["contributions"]["producer_feedback"]
    )
    assert retained["local_feedback"] == before["local_feedback"]
    app.settings_set("assessment_refresh_limit", 500)
    update(app, refresh.begin(app))
    assert app.tracks_show(target)["contributions"]["producer_feedback"] == 0
    app.tracks_review(vote, "down")
    assert app.tracks_show(target)["contributions"]["producer_feedback"] == pytest.approx(
        -1 / 3, abs=0.0001
    )


def test_successful_batches_checkpoint_before_a_later_interrupt(app, monkeypatch):
    app, api = app
    previous = refresh.begin(app)
    add_set(app.db, "large", ["Selector"], [f"Maker {i} - Tune" for i in range(401)])
    original = refresh.save_exact
    saved = []

    def checkpoint(ranker, ids, **kw):
        original(ranker, ids, **kw)
        saved.extend(ids)
        raise RuntimeError("interrupted after checkpoint")

    monkeypatch.setattr(refresh, "save_exact", checkpoint)
    with pytest.raises(RuntimeError, match="interrupted"):
        update(app, previous)
    assert len(saved) == 200
    with app.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM track_assessments").fetchone()[0] == 200
    monkeypatch.setattr(refresh, "save_exact", original)
    result = update(app, refresh.begin(app))
    assert result["queue"]["assessment"]["ready"] == 401
    assert sum(len(r["questions"]) for r in api.requests) == 401


def test_bounded_context_preserves_small_exact_inputs_and_caps_large_libraries(app):
    app, _ = app
    own(app.db, "Small - Tune")
    with app.db.connect() as conn:
        app.db.reviews.refresh_taste(conn)
    ranker = app.ranker(app.judge(offline=True))
    assert ranker.taste(None) == taste.card(
        ranker._activity_snapshot, ranker.settings, bounded=False
    )
    own(app.db, *(f"Maker {i} - Song {i}" for i in range(620)))
    add_set(app.db, "reviews", ["DJ"], [f"Review {i} - Tune" for i in range(260)])
    with app.db.connect() as conn:
        for i in range(260):
            app.db.reviews.set(
                conn, track_id(app.db, f"Review {i} - Tune"), "up" if i < 230 else "down"
            )
        app.db.reviews.refresh_taste(conn)
    ranker = app.ranker(app.judge(offline=True))
    selected = ranker.assessment_snapshot
    records = selected["recordings"]
    assert sum(r["owned"] for r in records) <= 500
    assert sum(r["review"] in ("up", "down") for r in records) == 200
    assert sum(r["review"] == "down" for r in records) == 30
    assert len(ranker.taste(None).encode()) <= 128000
    assert selected["sampling"]["recordings_available"] == 881
    assert len(ranker._activity_snapshot["recordings"]) == 881
    # A stricter byte cap shrinks examples further, and counts actual UTF-8 bytes.
    settings = ranker.settings.model_copy(update={"context_max_bytes": 12000})
    smaller, text = taste.prepare(ranker._activity_snapshot, settings)
    assert len(text.encode()) <= 12000
    assert len(smaller["recordings"]) < len(records)
    assert json.loads(text.split("\n", 1)[1])["evidence_sampling"]["recordings_available"] == 881


def test_balanced_review_sample_uses_latest_review_time_before_track_id():
    rows = [{"track_id": i, "review": "up", "reviewed_at": str(100 - i)} for i in range(10, 20)]
    rows.append({"track_id": 99, "review": "down", "reviewed_at": "99"})
    assert [r["track_id"] for r in balanced_reviews(rows, 4)] == [10, 99, 11, 12]


def test_history_budget_and_exclusion_are_applied_before_sampling(app):
    app, _ = app
    own(app.db, "Owned - First", "Owned - Second")
    with app.db.connect() as conn:
        app.db.reviews.refresh_taste(conn)
    ranker = app.ranker(app.judge(offline=True))
    original = ranker._activity_snapshot
    tid = original["recordings"][0]["track_id"]
    snapshot = original | {
        "history": [
            {
                "collection": "test",
                "library_id": "library",
                "session_id": str(i),
                "entry_id": str(i),
                "track_id": tid,
                "position": 1,
                "played_on": (datetime(2020, 1, 1, tzinfo=UTC) + timedelta(days=i)).isoformat(),
                "raw_date": str(i),
                "date_precision": "timestamp",
            }
            for i in range(1000)
        ]
    }
    selected, text = taste.prepare(snapshot, ranker.settings)
    assert len(selected["history"]) == 100
    assert {r["session_id"] for r in selected["history"]} == {str(i) for i in range(900, 1000)}
    assert len(snapshot["history"]) == 1000
    settings = ranker.settings.model_copy(update={"context_collection_examples": 1})
    selected, text = taste.prepare(snapshot, settings, (tid,))
    assert len(selected["recordings"]) == 1 and selected["recordings"][0]["track_id"] != tid
    assert selected["history"] == []
    assert "Owned - First" not in text


def test_owned_reviewed_equivalents_and_model_changes_do_not_reuse_ineligible_fits(app):
    from conftest import legacy_track

    from crate_digger.ranking.scorer import Ranker

    app, api = app
    previous = refresh.begin(app)
    add_set(app.db, "original", ["Selector"], ["Maker - Tune", "Other - Tune"])
    update(app, previous)
    with app.db.connect() as conn:
        legacy_track(conn, "Maker", "Tune (Original Mix)")
    own(app.db, "Maker - Tune (Original Mix)")
    assert app.queue_list(offline=True)["total"] == 1
    changed = app.judge(offline=True)
    changed.backend.config.model = "a-different-model"
    assert Ranker(app.db, changed).queue()["assessment"]["ready"] == 0
    calls = len(api.requests)
    assert app.tracks_show(track_id(app.db, "Maker - Tune"))["owned"]
    assert len(api.requests) == calls
