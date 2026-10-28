from __future__ import annotations

from pathlib import Path

import pytest
from conftest import FakeApi, add_set, cache_assessments, judge, track_id
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.interfaces.api.app import create_app


def services(tmp_path: Path, **config) -> Services:
    return Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}} | config))


def test_clean_install_status_lists_next_steps(tmp_path: Path) -> None:
    fresh = services(
        tmp_path,
        sources={"1001tracklists": {"user_data_dir": str(tmp_path / "profile")}},
        providers={"tidal": {"session_path": str(tmp_path / "tidal.json")}},
    )

    steps = " ".join(fresh.status()["next_steps"])

    for expected in (
        "crate-digger tracklists fetch",
        "CRATE_DIGGER_OPENAI_API_KEY",
        "integrations login tidal",
    ):
        assert expected in steps


def test_integration_health_hints_become_next_steps(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    app = services(
        tmp_path,
        collections={"rekordbox": {"db_dir": str(missing)}},
        providers={"tidal": {"enabled": False, "session_path": str(missing / "tidal.json")}},
    )

    listed = {item["name"]: item for item in app.integrations_list()}
    steps = " ".join(app.status()["next_steps"])

    assert listed["tidal"]["enabled"] is False and listed["tidal"]["hints"] == []
    assert "No rekordbox library" in listed["rekordbox"]["hints"][0]
    assert str(missing) in steps and "integrations login tidal" not in steps
    assert app.status()["judge"] == {
        "enabled": False,
        "backend": "openai_decisions",
        "label": "OpenAI Decisions",
        "ready": False,
    }


def test_reviews_record_their_queue_slot_for_eval(tmp_path: Path) -> None:
    app = services(tmp_path)
    for index in range(20):
        add_set(app.db, f"https://example.test/{index}", [f"DJ {index}"], [f"A{index} - T"])
    with app.db.connect() as conn:
        app.db.settings.set_taste(conn, "queue_size", 10)
    cache_assessments(app)
    items = app.queue_list()["items"]
    top = next(i for i in items if not i["exploration"])
    assert len(items) == 20
    assert not any(i["exploration"] for i in items)

    app.tracks_review(top["track_id"], "up")
    app.tracks_review(items[-1]["track_id"], "down")

    assert app.model_eval(judge=False)["queue_reviews"] == {
        "top": {"reviews": 2, "up_rate": 0.5},
    }


@pytest.mark.parametrize("taste_model", ["legacy", "activity", "artist"])
@pytest.mark.parametrize("cached", [False, True], ids=["missing-answers", "cached-answers"])
def test_review_and_undo_never_call_judge_even_when_training_is_eligible(
    tmp_path, monkeypatch, taste_model, cached
):
    app = services(tmp_path, providers={"tidal": {"enabled": False}})
    app.settings_set("taste_model", taste_model)
    app.settings_set("judge_enabled", True)
    api = FakeApi()
    monkeypatch.setattr(app, "judge", lambda **kwargs: judge(app.db, api, **kwargs))
    tracks = [f"Maker {i} - Song" for i in range(8)]
    add_set(app.db, "https://example.test/reviews", ["Selector"], tracks)
    ids = [track_id(app.db, track) for track in tracks]
    with app.db.connect() as conn:
        for index, tid in enumerate(ids[:6]):
            app.db.reviews.set(conn, tid, "up" if index < 3 else "down")
        app.db.reviews.refresh_taste(conn)
    if cached:
        app.ranker(app.judge()).judgements(ids)
        assert api.requests

    def forbidden(*args, **kwargs):
        pytest.fail("Review, undo or the following read attempted a judge API call")

    # Special methods are resolved on the class, including MockTransport's handler calls.
    monkeypatch.setattr(FakeApi, "__call__", forbidden)
    with app.db.read() as conn:
        answers = [tuple(row) for row in conn.execute("SELECT * FROM judgements")]
        frozen = {
            key: app.db.settings.get(conn, key)
            for key in ("activity_taste_snapshot", "artist_taste_snapshot")
        }
        examples = [tuple(row) for row in conn.execute("SELECT * FROM taste_reviews")]

    with TestClient(create_app(app, "test")) as client:
        headers = {"Authorization": "Bearer test"}
        for verdict in ("up", "down", "clear"):
            response = client.post(
                f"/api/tracks/{ids[6]}/review", headers=headers, json={"verdict": verdict}
            )
            assert response.status_code == 200, response.text
            result = response.json()
            assert result["verdict"] == verdict
            if taste_model != "activity":
                assert min(result["model"]["labels"][key] for key in ("up", "down")) >= 3
            if not cached and taste_model != "activity":
                assert result["model"]["validation"]["reason"] == "missing_cached_fit"
            queue = client.get("/api/queue", headers=headers).json()
            assert queue["assessment"]["withheld"] == (
                0 if cached else 2 if verdict == "clear" else 1
            )
            assert client.get(f"/api/tracks/{ids[6]}", headers=headers).status_code == 200

    with app.db.read() as conn:
        assert [tuple(row) for row in conn.execute("SELECT * FROM judgements")] == answers
        assert all(app.db.settings.get(conn, key) == value for key, value in frozen.items())
        assert [tuple(row) for row in conn.execute("SELECT * FROM taste_reviews")] == examples
        assert conn.execute("SELECT 1 FROM reviews WHERE track_id=?", (ids[6],)).fetchone() is None
