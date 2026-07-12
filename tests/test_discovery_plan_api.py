from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from crate_digger import api


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        f"database:\n  path: {tmp_path / 'api.sqlite'}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CRATE_DIGGER_CONFIG", str(config_path))
    api.dig_manager.finish()
    with TestClient(api.app) as test_client:
        yield test_client
    api.dig_manager.finish()


def test_api_creates_and_fetches_persisted_plan(client: TestClient) -> None:
    response = client.post(
        "/api/v1/discovery-plans",
        json={"selectors": ["DJ One", "DJ Two"], "sets_per_anchor": 2},
    )

    assert response.status_code == 200
    created = response.json()
    fetched = client.get(f"/api/v1/discovery-plans/{created['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == created
    assert [source["name"] for source in created["primary_sources"]] == ["DJ One", "DJ Two"]
    assert created["backfill_sources"] == []
    assert created["settings"]["tracklists_1001"]["max_tracklists_per_search"] == 2


def test_taste_and_dig_previews_return_fetchable_persisted_plans(client: TestClient) -> None:
    taste = client.post(
        "/api/v1/taste/preview",
        json={"familiarity": 75, "selector_trust": 25, "exposure": 100, "freshness": 0},
    )
    dig = client.get("/api/v1/dig/plan")

    assert taste.status_code == 200
    assert dig.status_code == 200
    taste_plan = client.get(f"/api/v1/discovery-plans/{taste.json()['id']}").json()
    dig_plan = client.get(f"/api/v1/discovery-plans/{dig.json()['id']}").json()
    assert taste_plan["sources"] == taste.json()["sources"]
    assert taste_plan["effects"] == taste.json()["effects"]
    
    assert all(
        source["evidence_kind"] in {"proven", "exploration"} for source in taste_plan["sources"]
    )
    assert dig_plan == dig.json()


def test_dig_api_requires_existing_plan_id(client: TestClient) -> None:
    assert client.post("/api/v1/dig", json={}).status_code == 422
    response = client.post("/api/v1/dig", json={"plan_id": 999})
    assert response.status_code == 404


def test_dig_api_starts_workflow_by_plan_id(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = client.post("/api/v1/discovery-plans", json={"selectors": ["DJ One"]}).json()
    observed: dict[str, int] = {}

    def run_dig(self, options):  # type: ignore[no-untyped-def]
        observed["plan_id"] = options.plan_id
        return {"plan_id": options.plan_id}

    class InlineThread:
        def __init__(self, target, **kwargs):  # type: ignore[no-untyped-def]
            self.target = target

        def start(self):  # type: ignore[no-untyped-def]
            self.target()

    monkeypatch.setattr(api.WorkflowRunner, "run_dig", run_dig)
    monkeypatch.setattr(api.threading, "Thread", InlineThread)

    response = client.post("/api/v1/dig", json={"plan_id": plan["id"]})

    assert response.status_code == 200
    assert response.json() == {"status": "Started", "plan_id": plan["id"]}
    assert observed == {"plan_id": plan["id"]}
