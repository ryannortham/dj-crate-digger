from __future__ import annotations

from pathlib import Path

from conftest import add_set

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services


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
        "crate-digger sync --headed",
        "CRATE_DIGGER_OPENAI_API_KEY",
        "integrations login tidal",
    ):
        assert expected in steps


def test_integration_health_hints_become_next_steps(tmp_path: Path) -> None:
    app = services(
        tmp_path,
        library={"root": str(tmp_path / "missing")},
        collections={"rekordbox": {"enabled": False}},
    )

    listed = {item["name"]: item for item in app.integrations_list()}
    steps = " ".join(app.status()["next_steps"])

    assert listed["rekordbox"]["enabled"] is False and listed["rekordbox"]["hints"] == []
    assert "does not exist" in listed["music_folder"]["hints"][0]
    assert str(tmp_path / "missing") in steps and "No rekordbox library" not in steps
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
    items = app.queue_list()["items"]
    top = next(i for i in items if not i["exploration"])
    explore = next(i for i in items if i["exploration"])

    app.tracks_review(top["track_id"], "up")
    app.tracks_review(explore["track_id"], "down")

    assert app.model_eval(judge=False)["queue_reviews"] == {
        "top": {"reviews": 1, "up_rate": 1.0},
        "exploration": {"reviews": 1, "up_rate": 0.0},
    }
