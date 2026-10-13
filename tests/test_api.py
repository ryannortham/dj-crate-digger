from __future__ import annotations

from pathlib import Path

import pytest
from conftest import add_set
from fastapi.testclient import TestClient

from crate_digger.api import create_app
from crate_digger.config import AppConfig
from crate_digger.services import Services

AUTH = {"Authorization": "Bearer secret"}
MCP = AUTH | {"Accept": "application/json, text/event-stream"}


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
    assert client.post("/api/jobs", headers=AUTH, json={"kind": "import-v1"}).status_code == 403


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
    call = mcp(client, "tools/call", {"name": "queue", "arguments": {"size": 1}}).json()

    assert init.status_code == 200
    assert {tool["name"] for tool in tools} == {
        "queue",
        "explain",
        "status",
        "preferences",
        "traits",
        "job_status",
        "review",
        "set_preference",
        "save_trait",
        "update_notes",
        "start_job",
    }
    read_only = {tool["name"] for tool in tools if tool["annotations"].get("readOnlyHint")}
    assert read_only == {"queue", "explain", "status", "preferences", "traits", "job_status"}
    assert call["result"]["structuredContent"]["items"][0]["artist"] == "Artist"
