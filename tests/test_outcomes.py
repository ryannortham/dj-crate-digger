"""Outcomes remain observations, never implicit labels or selection policy."""

import json
import sqlite3

import pytest
from auth_helpers import create_owner_app as create_app
from conftest import FakeApi, add_set, cache_assessments, enable, judge, track_id
from fastapi.testclient import TestClient
from test_collection import services, shelf_track
from test_collection import shelf as shelf

from crate_digger.app import outcomes as assessment_outcomes
from crate_digger.app.runner import Runner
from crate_digger.collection.sync import CollectionSyncError
from crate_digger.db import Database, outcomes
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.ranking.evaluation import evaluate
from crate_digger.ranking.scorer import Ranker


@pytest.fixture
def app(tmp_path, shelf, monkeypatch):
    service = services(tmp_path, shelf={"tracks": []}, rekordbox={"enabled": False})
    service.settings_set("judge_enabled", False)
    monkeypatch.setattr(outcomes, "now", lambda: "2026-10-01T12:00:00+00:00")
    service.collection_sync()
    add_set(service.db, "test:discovered", ["Test DJ"], ["Artist - New Find"])
    return service


def add_to_collection(app, date_added=None):
    app.config.collections["shelf"].tracks = [
        shelf_track("Artist", "New Find", date_added=date_added)
    ]


@pytest.mark.parametrize(
    "added,expected",
    [
        ("2026-10-03", "observed_adoption"),
        ("2026-09-30", "predates_discovery"),
        ("2026-10-01", "same_day_unknown"),
        (None, "unknown_date"),
        ("2026", "unknown_date"),
        ("2026-11-01", "future_date"),
    ],
)
def test_observed_additions_preserve_date_uncertainty_and_do_not_train(
    app, monkeypatch, added, expected
):
    before = app.model_eval(judge=False)
    add_to_collection(app, added)
    monkeypatch.setattr(outcomes, "now", lambda: "2026-10-04T12:00:00+00:00")
    app.collection_sync()
    app.collection_sync()
    items = app.outcomes_history()["items"]
    collection = [r for r in items if r["event"] == "collection"]
    assert len(collection) == 1
    assert collection[0]["classification"] == expected
    assert collection[0]["collection_date"] == added
    assert collection[0]["discovery_track_id"] == track_id(app.db, "Artist - New Find")
    assert app.model_eval(judge=False)["labels"] == before["labels"]
    assert app.model_eval(judge=False)["models"] == before["models"]
    with app.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM taste_reviews").fetchone()[0] == 0
    # Removing a copy does not erase the first owned observation or fabricate a second purchase.
    app.config.collections["shelf"].tracks = []
    app.collection_sync()
    add_to_collection(app, added)
    app.collection_sync()
    assert len([r for r in app.outcomes_history()["items"] if r["event"] == "collection"]) == 1


def test_initial_import_and_reenabled_collection_are_baselines(tmp_path, shelf, monkeypatch):
    app = services(tmp_path, shelf={"tracks": []}, rekordbox={"enabled": False})
    monkeypatch.setattr(outcomes, "now", lambda: "2026-10-01T12:00:00+00:00")
    add_set(app.db, "test:discovered", ["Test DJ"], ["Artist - New Find"])
    add_to_collection(app, "2026-10-03")
    monkeypatch.setattr(outcomes, "now", lambda: "2026-10-04T12:00:00+00:00")
    app.collection_sync()
    assert (
        next(r for r in app.outcomes_history()["items"] if r["event"] == "collection")[
            "classification"
        ]
        == "baseline"
    )
    app.config.collections["shelf"].enabled = False
    app.collection_sync()
    app.config.collections["shelf"].enabled = True
    app.config.collections["shelf"].tracks.append(
        shelf_track("Other", "Find", date_added="2026-10-03")
    )
    app.collection_sync()
    assert {
        r["classification"] for r in app.outcomes_history()["items"] if r["event"] == "collection"
    } == {"baseline"}


def test_failed_read_retains_copies_and_observation_state(app, monkeypatch):
    add_to_collection(app, "2026-10-03")
    monkeypatch.setattr(outcomes, "now", lambda: "2026-10-04T12:00:00+00:00")
    app.collection_sync()
    before = app.outcomes_history()
    with app.db.connect() as conn:
        state = tuple(conn.execute("SELECT * FROM collection_observation_state").fetchone())
    app.config.collections["shelf"].fail = True
    monkeypatch.setattr(outcomes, "now", lambda: "2026-10-05T12:00:00+00:00")
    with pytest.raises(CollectionSyncError):
        app.collection_sync()
    assert app.outcomes_history() == before
    with app.db.connect() as conn:
        assert tuple(conn.execute("SELECT * FROM collection_observation_state").fetchone()) == state
        assert conn.execute("SELECT COUNT(*) FROM owned_copies").fetchone()[0] == 1


def test_duplicate_copies_and_logical_aliases_count_once(app, monkeypatch):
    add_to_collection(app, "2026-10-03")
    app.config.collections["shelf"].tracks *= 2
    monkeypatch.setattr(outcomes, "now", lambda: "2026-10-04T12:00:00+00:00")
    app.collection_sync()
    with app.db.connect() as conn:
        t = track_id(app.db, "Artist - New Find")
        # A second collection's first observation remains a baseline, not another purchase.
        outcomes.observe_collection(conn, "second", {t: {"date_added": "2026-10-03"}})
        assert outcomes.metrics(conn)["observed_adoptions"] == 1
        assert conn.execute("SELECT COUNT(*) FROM collection_outcomes").fetchone()[0] == 2


@pytest.mark.parametrize("legacy_column", [False, True])
def test_display_requires_delivery_and_retries_do_not_double_count(app, legacy_column):
    if legacy_column:
        with app.db.connect() as conn:
            conn.execute("ALTER TABLE recommendation_presentations ADD COLUMN crate_id INTEGER")
    cache_assessments(app)
    t = track_id(app.db, "Artist - New Find")
    result = {"items": [{"track_id": t, "exploration": True}]}
    with TestClient(create_app(app, token="fixture")) as client:
        headers = {"Authorization": "Bearer fixture"}
        assert client.get("/api/outcomes/history").status_code == 401
        # Background reads do not prove delivery or display.
        client.get("/api/queue", headers=headers)
        with app.db.connect() as conn:
            assert conn.execute("SELECT COUNT(*) FROM recommendation_exposures").fetchone()[0] == 0
        headers["X-Presentation-Session"] = "test-session"
        response = client.get("/api/queue", headers=headers).json()
        again = client.get("/api/queue", headers=headers).json()
        assert response["presentation_id"] == again["presentation_id"]
        key = response["presentation_id"]
        receipt = {"presentation_id": key, "track_ids": [t, t]}
        assert (
            client.post("/api/outcomes/display", headers=headers, json=receipt).status_code == 200
        )
        assert (
            client.post("/api/outcomes/display", headers=headers, json=receipt).status_code == 200
        )
        receipt["track_ids"] = [999999]
        assert (
            client.post("/api/outcomes/display", headers=headers, json=receipt).status_code == 422
        )
    with app.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM recommendation_exposures").fetchone()[0] == 2
    delivered = app.delivered(result, "mcp")
    with pytest.raises(ValueError, match="Only the web"):
        app.outcomes_display(delivered["presentation_id"], [t])


def test_success_freezes_exact_fit_and_review_basis_without_affecting_queue(app, monkeypatch):
    enable(app.db)
    api = FakeApi(fit=4)
    assessment = judge(app.db, api)
    ranker = app.ranker(assessment)
    before = ranker.queue()
    assessment_outcomes.assessments(ranker)
    assessment_outcomes.assessments(ranker)
    after = ranker.queue()
    assert before["items"] == after["items"]
    assert len(api.requests) == 1
    successes = [r for r in app.outcomes_history()["items"] if r["event"] == "successful_find"]
    assert len(successes) == 1
    assert successes[0]["basis_status"] == "current_exact_assessment"
    from crate_digger.ranking import taste

    monkeypatch.setattr(taste, "ASSESSMENT_POLICY", "Updated internal assessment policy")
    assert (
        next(r for r in app.outcomes_history()["items"] if r["event"] == "successful_find")[
            "basis_status"
        ]
        == "superseded_assessment_input"
    )
    assert len(api.requests) == 1
    basis = successes[0]["basis"]
    with app.db.connect() as conn:
        assert (
            conn.execute(
                "SELECT value FROM judgements WHERE input_hash = ?", (basis["input_hash"],)
            ).fetchone()[0]
            == basis["value"]
        )
    t = track_id(app.db, "Artist - New Find")
    app.tracks_review(t, "up")
    app.tracks_review(t, "clear")
    add_to_collection(app, "2026-10-03")
    monkeypatch.setattr(outcomes, "now", lambda: "2026-10-04T12:00:00+00:00")
    app.collection_sync()
    successes = [r for r in app.outcomes_history(t)["items"] if r["event"] == "successful_find"]
    assert len(successes) == 2
    review = next(r for r in successes if r["basis"]["type"] == "review")
    assert review["basis_status"] == "superseded_review" and review["current_review"] is None
    assert app.model_eval(judge=False)["labels"] == {"up": 0, "down": 0, "dismiss": 0}


def test_evaluation_reports_unknowns_separate_stages_and_mature_observations(app, monkeypatch):
    t = track_id(app.db, "Artist - New Find")
    queue = {"items": [{"track_id": t, "exploration": True}]}
    delivery = app.delivered(queue, "web", session="one")
    app.delivered(queue, "web", session="two")
    app.outcomes_display(delivery["presentation_id"], [t])
    report = evaluate(Ranker(app.db))["outcomes"]
    assert report["cohorts"]["stage:delivered"]["logical_tracks"] == 1
    assert report["cohorts"]["stage:displayed"]["unknown"] == 1
    assert "stage:generated" not in report["cohorts"]
    assert report["cohorts"]["slot:exploration:delivered"]["reviewed"] == 0
    add_to_collection(app, "2026-10-03")
    monkeypatch.setattr(outcomes, "now", lambda: "2026-10-04T12:00:00+00:00")
    app.collection_sync()
    monkeypatch.setattr(outcomes, "now", lambda: "2027-02-01T12:00:00+00:00")
    # A calendar window alone is insufficient without a successful collection follow-up.
    assert (
        app.model_eval(judge=False)["outcomes"]["cohorts"]["stage:displayed"][
            "adoption_rate_90_days"
        ]
        is None
    )
    app.collection_sync()
    row = app.model_eval(judge=False)["outcomes"]["cohorts"]["stage:displayed"]
    assert row["mature_90_day_tracks"] == 1 and row["adoption_rate_90_days"] == 1
    assert row["unknown"] == 1 and row["reviewed"] == 0


def test_runner_links_new_observations_to_existing_run_ids(app):
    add_to_collection(app)
    run = Runner(app).run("collection-sync", {})
    assert run["status"] == "done"
    assert (
        next(r for r in app.outcomes_history()["items"] if r["event"] == "collection")["run_id"]
        == run["id"]
    )


def test_migration_preserves_existing_tables_and_does_not_invent_history(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        for script in MIGRATIONS[:15]:
            conn.executescript(script)
        conn.execute("PRAGMA user_version = 15")
        conn.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES ('notes', ?, '2026-10-01')",
            (json.dumps("Keep this"),),
        )
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        tables = [t for t in tables if t not in {"crates", "crate_tracks", "traits"}]
        before = {t: list(conn.execute(f'SELECT * FROM "{t}"')) for t in tables}
    db = Database(path)
    db.migrate()
    with db.connect() as conn:
        for table in tables:
            actual = [tuple(r) for r in conn.execute(f'SELECT * FROM "{table}"')]
            if table == "settings":
                # Migration 22 materialises the corrected Track age defaults.
                actual = [
                    row
                    for row in actual
                    if row[0] not in {"freshness_weight", "freshness_half_life_days"}
                ]
            assert actual == before[table]
        for table in (
            "discovery_observations",
            "collection_outcomes",
            "successful_finds",
            "recommendation_exposures",
        ):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_ambiguous_recording_does_not_become_adoption_or_success(app, monkeypatch):
    add_set(app.db, "test:bridge", ["DJ"], ["Alpha - Song", "Alpha & Bravo - Song", "Bravo - Song"])
    app.config.collections["shelf"].tracks = [shelf_track("Alpha", "Song", date_added="2026-10-03")]
    monkeypatch.setattr(outcomes, "now", lambda: "2026-10-04T12:00:00+00:00")
    app.collection_sync()
    t = track_id(app.db, "Alpha - Song")
    app.tracks_review(t, "up")
    rows = app.outcomes_history(t)["items"]
    assert (
        next(r for r in rows if r["event"] == "collection")["classification"]
        == "ambiguous_identity"
    )
    assert not any(r["event"] == "successful_find" for r in rows)


def test_exact_collection_time_and_unknown_timezone_are_distinguished(app, monkeypatch):
    add_to_collection(app, "2026-10-01T13:00:00+00:00")
    monkeypatch.setattr(outcomes, "now", lambda: "2026-10-01T14:00:00+00:00")
    app.collection_sync()
    row = next(r for r in app.outcomes_history()["items"] if r["event"] == "collection")
    assert row["classification"] == "observed_adoption"


def test_multiple_copy_dates_cannot_fabricate_a_later_purchase(app, monkeypatch):
    add_to_collection(app, "2026-09-01")
    app.config.collections["shelf"].tracks.append(
        shelf_track("Artist", "New Find", date_added="2026-10-03")
    )
    monkeypatch.setattr(outcomes, "now", lambda: "2026-10-04T12:00:00+00:00")
    app.collection_sync()
    row = next(r for r in app.outcomes_history()["items"] if r["event"] == "collection")
    assert row["classification"] == "predates_discovery"
    assert row["identity"]["collection_dates"] == ["2026-09-01", "2026-10-03"]
    with app.db.connect() as conn:
        # Existing metadata precedence is unchanged: the later copy still wins the merged field.
        assert (
            conn.execute("SELECT date_added FROM tracks WHERE owned=1").fetchone()[0]
            == "2026-10-03"
        )


def test_later_copy_can_contradict_earlier_adoption_without_rewriting_history(app, monkeypatch):
    add_to_collection(app, "2026-10-03")
    monkeypatch.setattr(outcomes, "now", lambda: "2026-10-04T12:00:00+00:00")
    app.collection_sync()
    t = track_id(app.db, "Artist - New Find")
    with app.db.connect() as conn:
        outcomes.observe_collection(conn, "other", {t: {"date_added": "2026-09-01"}})
        assert outcomes.metrics(conn)["observed_adoptions"] == 0
    row = next(
        r
        for r in app.outcomes_history(t)["items"]
        if r.get("classification") == "observed_adoption"
    )
    assert row["current_adoption_status"] == "contradicted_by_collection_date"
