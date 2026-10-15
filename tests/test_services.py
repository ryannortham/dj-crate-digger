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
        tracklists_1001={"user_data_dir": str(tmp_path / "profile")},
        tidal={"session_path": str(tmp_path / "tidal.json")},
    )

    steps = " ".join(fresh.status()["next_steps"])

    for expected in ("crate-digger sync --headed", "OPENAI_API_KEY", "tidal login"):
        assert expected in steps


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

    assert app.model_eval(decisions=False)["queue_reviews"] == {
        "top": {"reviews": 1, "up_rate": 1.0},
        "exploration": {"reviews": 1, "up_rate": 0.0},
    }
