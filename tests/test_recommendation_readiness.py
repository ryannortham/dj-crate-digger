"""Missing current assessments must never become freshness-only recommendations."""

import pytest
from conftest import FakeApi, add_set, judge
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.db.traits import Trait
from crate_digger.interfaces.api.app import create_app

AUTH = {"Authorization": "Bearer fixture"}


@pytest.fixture
def assessed_app(tmp_path, monkeypatch):
    app = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    add_set(app.db, "https://test/set", ["Selector"], ["Artist - First", "Artist - Second"])
    api = FakeApi(fit=3)
    monkeypatch.setattr(app, "judge", lambda **kwargs: judge(app.db, api, **kwargs))
    return app, api


@pytest.mark.parametrize("taste_model", ["legacy", "activity"])
def test_api_withholds_missing_assessments_and_notes_invalidate_cache(assessed_app, taste_model):
    app, api = assessed_app
    app.settings_set("taste_model", taste_model)
    with TestClient(create_app(app, token="fixture")) as client:

        def read():
            with app.db.read() as conn:
                before = list(conn.iterdump())
            calls = len(api.requests)
            response = client.get("/api/queue?limit=1", headers=AUTH)
            assert response.status_code == 200
            assert len(api.requests) == calls
            with app.db.read() as conn:
                assert list(conn.iterdump()) == before
            return response.json()

        missing = read()
        assert missing["items"] == [] and missing["total"] == 0
        assert missing["assessment"]["status"] == "blocked"
        assert missing["assessment"]["withheld"] == 2
        assert missing["fit_coverage"] == {"eligible": 2, "known": 0, "unknown": 2}

        app.queue_list()
        assert read()["assessment"]["status"] == "ready"
        with app.db.connect() as conn:
            # Refused and missing answers are both withheld; zero is a valid answer.
            conn.execute(
                "UPDATE judgements SET value = NULL WHERE rowid = (SELECT MIN(rowid) FROM judgements)"
            )
            conn.execute("UPDATE judgements SET value = 0 WHERE value IS NOT NULL")
        partial = read()
        assert partial["total"] == len(partial["items"]) == 1
        assert partial["assessment"]["status"] == "partial"
        assert partial["assessment"]["withheld"] == 1
        assert partial["items"][0]["rank"] == 1
        assert partial["items"][0]["contributions"]["fit"] < 0

        app.settings_set("notes", "A changed taste description")
        stale = read()
        assert stale["assessment"]["status"] == "blocked"
        assert stale["items"] == []


@pytest.mark.parametrize("failure", ["refusal", "unavailable", "disabled"])
def test_no_freshness_fallback_when_assessment_fails(assessed_app, failure):
    app, api = assessed_app
    if failure == "refusal":
        api.refuse = True
    elif failure == "unavailable":
        api.status = 401
    else:
        app.settings_set("judge_enabled", False)
    result = app.queue_list()
    assert result["items"] == []
    assert result["assessment"]["status"] == "blocked"
    assert result["assessment"]["withheld"] == 2
    assert result["notes"]


def test_missing_active_trait_withholds_track_even_with_valid_fit(assessed_app):
    app, _ = assessed_app
    with app.db.connect() as conn:
        app.db.traits.save(conn, Trait(name="vocals", question="Are there vocals?", weight=1))
    app.queue_list()
    with app.db.connect() as conn:
        conn.execute("DELETE FROM judgements WHERE question = 'trait_vocals'")
    result = app.queue_list(offline=True)
    assert result["fit_coverage"]["known"] == 2
    assert result["assessment"]["withheld"] == 2
    assert result["items"] == []


def test_valid_cached_assessments_work_without_api_credentials(assessed_app):
    app, _ = assessed_app
    expected = app.queue_list()["items"]
    # A new production service has no configured key in the isolated test environment.
    restarted = Services(app.config)
    assert not restarted.judge_backend().available()
    result = restarted.queue_list(offline=True)
    assert result["items"] == expected
    assert result["assessment"]["status"] == "ready"
    assert result["spend"]["requests"] == 0
