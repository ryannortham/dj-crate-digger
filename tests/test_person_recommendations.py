import pytest
from auth_helpers import create_owner_app as create_app
from auth_helpers import login_owner
from conftest import add_set, cache_assessments, own, review, track_id
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.db import searches
from crate_digger.db.identity import TrackIdentity


def test_person_recommendations_filter_before_paging_and_keep_queue_order(tmp_path, monkeypatch):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    db = services.db
    add_set(
        db,
        "https://test/selector",
        ["Selector"],
        ["Weak - Song", "Strong - Song", "Reviewed - Song", "Owned - Song", "Blocked - Song"],
    )
    add_set(db, "https://test/other", ["Other"], ["Unrelated - Song"])
    own(db, "Owned - Song")
    review(db, "Reviewed - Song", "up")
    with db.connect() as conn:
        db.people.set_pref(conn, "Strong", "producer", "favourite")
        db.people.set_pref(conn, "Blocked", "producer", "block")
        person_id = db.people.find(conn, "Selector")["id"]
    cache_assessments(services)
    add_set(db, "https://test/uncached", ["Selector"], ["Unassessed - Song"])
    services.delivered(
        {
            "items": [
                {"track_id": track_id(db, name)}
                for name in ("Strong - Song", "Weak - Song", "Reviewed - Song")
            ]
        },
        "web",
    )
    original_judge = services.judge

    def offline_judge(**kwargs):
        assert kwargs.get("offline") is True
        cached = original_judge(**kwargs)
        monkeypatch.setattr(
            type(cached.backend),
            "ask",
            lambda *a, **kw: pytest.fail("A person profile must never call the judge backend"),
        )
        return cached

    monkeypatch.setattr(services, "judge", offline_judge)
    expected = [track_id(db, f"{artist} - Song") for artist in ("Strong", "Weak")]
    result = services.people_show(person_id, "dj", limit=1)
    assert result["recommendations"]["total"] == 3
    assert result["recommendations"]["items"][0]["recommended_at"]
    assert [t["track_id"] for t in result["recommendations"]["items"]] == expected[:1]
    second = services.people_show(person_id, "dj", limit=1, offset=1)
    assert [t["track_id"] for t in second["recommendations"]["items"]] == expected[1:]
    queue = services.queue_list(offline=True)["items"]
    assert [t["track_id"] for t in queue if t["track_id"] in expected] == expected
    assert result["reviews"]["total"] == 1
    unassessed = services.people_show(person_id, "dj", offset=2)["recommendations"]["items"]
    assert [t["track_id"] for t in unassessed] == [track_id(db, "Reviewed - Song")]
    assert unassessed[0]["score"] is None and unassessed[0]["verdict"] == "up"
    assert services.people_show(person_id, "dj", offset=3)["recommendations"]["items"] == []
    with TestClient(create_app(services, token="secret")) as client:
        response = client.get(
            f"/api/people/{person_id}?role=dj&limit=1&offset=1",
            headers={"Authorization": "Bearer secret"},
        )
        assert response.status_code == 200
        assert response.json()["recommendations"] == second["recommendations"]


@pytest.mark.parametrize("verdict", ["up", "down", "dismiss"])
def test_reviewed_recommendations_keep_their_score_order(tmp_path, verdict):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    db = services.db
    add_set(db, "https://test/set", ["Selector"], ["Weak - Song", "Strong - Song"])
    with db.connect() as conn:
        db.people.set_pref(conn, "Strong", "producer", "favourite")
        person_id = db.people.find(conn, "Selector")["id"]
    cache_assessments(services)
    services.delivered(services.queue_list(offline=True), "web")
    before = services.people_show(person_id, "dj")["recommendations"]["items"]
    assert [t["artist"] for t in before] == ["Strong", "Weak"]
    review(db, "Strong - Song", verdict)
    after = services.people_show(person_id, "dj")["recommendations"]["items"]
    assert [t["track_id"] for t in after] == [t["track_id"] for t in before]
    assert after[0]["score"] == before[0]["score"]
    delta = after[1]["score"] - before[1]["score"]
    assert (delta > 0) if verdict == "up" else (delta < 0) if verdict == "down" else delta == 0
    assert after[0]["verdict"] == verdict
    assert [t["artist"] for t in services.queue_list(offline=True)["items"]] == ["Weak"]


def test_person_recommendation_dates_use_first_delivery_and_current_review(tmp_path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    db = services.db
    add_set(db, "https://test/set", ["Selector"], ["Artist - Song"])
    cache_assessments(services)
    for session, stamp in [("first", "2026-10-20"), ("second", "2026-10-22")]:
        result = services.delivered(services.queue_list(offline=True), "web", session)
        with db.connect() as conn:
            conn.execute(
                "UPDATE recommendation_exposures SET observed_at=? WHERE presentation_id=?",
                (stamp, result["presentation_id"]),
            )
    review(db, "Artist - Song", "up")
    review(db, "Artist - Song", "down")
    with db.connect() as conn:
        person_id = db.people.find(conn, "Selector")["id"]
        conn.execute("UPDATE reviews SET reviewed_at='2026-10-23'")
    item = services.people_show(person_id, "dj")["recommendations"]["items"][0]
    assert item["recommended_at"] == "2026-10-20"
    assert item["reviewed_at"] == "2026-10-23"
    assert item["verdict"] == "down"


def test_person_excludes_tracks_without_a_recorded_recommendation(tmp_path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    db = services.db
    add_set(db, "https://test/set", ["Selector"], ["Artist - Song"])
    cache_assessments(services)
    with db.read() as conn:
        person_id = db.people.find(conn, "Selector")["id"]
    queue = services.queue_list(offline=True)
    assert queue["total"] == 1
    assert services.people_show(person_id, "dj")["recommendations"]["total"] == 0
    review(db, "Artist - Song", "up")
    assert services.people_show(person_id, "dj")["recommendations"]["total"] == 0
    services.delivered(queue, "web")
    assert services.people_show(person_id, "dj")["recommendations"]["total"] == 1


def test_person_recommendation_date_can_come_from_a_completed_dig(tmp_path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    db = services.db
    add_set(db, "https://test/set", ["Selector"], ["Artist - Song"])
    cache_assessments(services)
    with db.connect() as conn:
        person_id = db.people.find(conn, "Selector")["id"]
        run_id = db.runs.start(conn, "sync", {})
        search_id = searches.record(
            conn,
            person_id,
            "1001tracklists",
            "2026-10-19",
            {"outcome": "productive", "sets": [{"url": "https://test/set"}]},
        )
        conn.execute("UPDATE person_searches SET run_id=? WHERE id=?", (run_id, search_id))
        searches.recommendations(
            conn,
            [search_id],
            [{"track_id": track_id(db, "Artist - Song")}],
            TrackIdentity.load(conn),
        )
        db.runs.finish(conn, run_id, "done")
        conn.execute("UPDATE runs SET finished_at='2026-10-20' WHERE id=?", (run_id,))
    item = services.people_show(person_id, "dj")["recommendations"]["items"][0]
    assert item["recommended_at"] == "2026-10-20"
    review(db, "Artist - Song", "up")
    assert services.people_show(person_id, "dj")["recommendations"]["total"] == 1


def test_people_show_can_defer_recommendations_to_dedicated_endpoint(tmp_path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    db = services.db
    add_set(db, "https://test/bicep", ["Bicep"], ["Artist - Song"])
    cache_assessments(services)
    services.delivered({"items": [{"track_id": track_id(db, "Artist - Song")}]}, "web")
    with db.connect() as conn:
        person_id = db.people.find(conn, "Bicep")["id"]

    full = services.people_show(person_id, "dj")
    fast = services.people_show(person_id, "dj", include_recommendations=False)
    recs = services.people_recommendations(person_id, "dj")

    assert fast["recommendations"] is None
    assert fast["collection"] == full["collection"]
    assert fast["tracklists"] == full["tracklists"]
    assert recs == full["recommendations"]
    assert recs["total"] == 1

    client = TestClient(create_app(services))
    login_owner(client)
    fast_res = client.get(f"/api/people/{person_id}?role=dj&include_recommendations=false")
    recs_res = client.get(f"/api/people/{person_id}/recommendations?role=dj")
    assert fast_res.status_code == 200
    assert fast_res.json()["recommendations"] is None
    assert recs_res.status_code == 200
    assert recs_res.json() == full["recommendations"]
    assert client.get("/api/people/99999/recommendations").status_code == 404
