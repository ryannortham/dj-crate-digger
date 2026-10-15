from __future__ import annotations

from pathlib import Path

import pytest
from conftest import add_set
from fastapi.testclient import TestClient

from crate_digger.app.config import AppConfig, SecretRef
from crate_digger.app.services import Services
from crate_digger.interfaces.api.app import create_app

AUTH = {"Authorization": "Bearer secret"}
MCP = AUTH | {"Accept": "application/json, text/event-stream"}


def test_missing_token_is_generated_once_and_kept_private(tmp_path: Path) -> None:
    path = tmp_path / "secrets" / "crate_digger_token"
    ref = SecretRef(env="CRATE_DIGGER_UNSET_TOKEN", files=[path])

    token = ref.ensure()

    assert len(token) >= 32 and ref.ensure() == token == ref.read()
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.fixture
def client(tmp_path: Path):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    add_set(services.db, "https://example.test/1", ["DJ One"], ["Artist - Track"])
    with TestClient(create_app(services, token="secret")) as test_client:
        yield test_client


def mcp(client: TestClient, method: str, params: dict, headers: dict = MCP):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    return client.post("/mcp", headers=headers, json=body)


def test_token_is_required_except_for_health_and_page(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/").status_code == 200
    assert client.get("/api/queue").status_code == 401
    assert client.get("/api/queue", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert mcp(client, "tools/list", {}, {"Accept": MCP["Accept"]}).status_code == 401


def test_queue_review_and_settings_round_trip(client: TestClient) -> None:
    item = client.get("/api/queue", headers=AUTH).json()["items"][0]
    reviewed = client.post(
        f"/api/tracks/{item['track_id']}/review", headers=AUTH, json={"verdict": "up"}
    )

    assert reviewed.status_code == 200
    assert client.get("/api/queue", headers=AUTH).json()["items"] == []
    assert client.patch("/api/settings", headers=AUTH, json={"queue_size": 0}).status_code == 422
    assert client.get("/api/tracks/999", headers=AUTH).status_code == 404


def test_runs_start_report_and_reject_unknown_kinds(client: TestClient) -> None:
    params = {"text": "Artist - Other", "title": "Me @ Home"}
    run = client.post("/api/runs", headers=AUTH, json={"kind": "tracklists-add", "params": params})
    while run.json()["status"] == "running":
        run = client.get(f"/api/runs/{run.json()['id']}", headers=AUTH)

    assert run.json()["status"] == "done" and run.json()["result"]["tracks"] == 1
    assert client.get("/api/runs", headers=AUTH).json()[0]["kind"] == "tracklists-add"
    assert client.get("/api/tracklists", headers=AUTH).json()[0]["title"] == "Me @ Home"
    bad_kind = client.post("/api/runs", headers=AUTH, json={"kind": "dig"})
    bad_param = client.post(
        "/api/runs", headers=AUTH, json={"kind": "tracklists-add", "params": {"limit": 1}}
    )
    assert bad_kind.status_code == 422 and bad_param.status_code == 422
    assert client.get("/api/runs/999", headers=AUTH).status_code == 404


def test_mcp_lists_tools_and_reads_the_queue(client: TestClient) -> None:
    init = mcp(
        client,
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "t", "version": "1"},
        },
    )
    tools = mcp(client, "tools/list", {}).json()["result"]["tools"]
    call = mcp(client, "tools/call", {"name": "queue_list", "arguments": {"limit": 1}}).json()

    assert init.status_code == 200
    read_only = {tool["name"] for tool in tools if tool["annotations"].get("readOnlyHint")}
    assert read_only == {
        "status",
        "integrations_list",
        "feeds_list",
        "queue_list",
        "tracks_show",
        "tracklists_list",
        "prefs_list",
        "traits_list",
        "settings_list",
        "runs_list",
        "runs_show",
    }
    assert {tool["name"] for tool in tools} - read_only == {
        "tracks_review",
        "prefs_set",
        "prefs_remove",
        "traits_set",
        "traits_remove",
        "settings_set",
        "feeds_follow",
        "feeds_unfollow",
        "sync",
        "collection_sync",
        "tracklists_fetch",
        "tracklists_add",
        "model_train",
        "model_eval",
        "links_match",
    }
    assert call["result"]["structuredContent"]["items"][0]["artist"] == "Artist"
