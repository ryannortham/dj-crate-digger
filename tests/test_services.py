from __future__ import annotations

from pathlib import Path

from conftest import add_set, cache_assessments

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
    missing = tmp_path / "missing"
    app = services(
        tmp_path,
        collections={"rekordbox": {"db_dir": str(missing), "xml_path": str(missing / "x.xml")}},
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
