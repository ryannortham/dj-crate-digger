"""Actual local HTTP MCP transport through to the mobile crate review page."""

import errno
import socket
import threading
import time
from urllib.parse import urlsplit

import httpx
import pytest
import uvicorn
from conftest import add_set, cache_assessments
from playwright.sync_api import Error, expect, sync_playwright

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.interfaces.api.app import create_app

TOKEN = "fixture-only"
MCP_HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/json, text/event-stream",
}


@pytest.fixture
def crate_server(tmp_path, monkeypatch):
    listener = socket.socket()
    try:
        listener.bind(("127.0.0.1", 0))
    except OSError as error:
        listener.close()
        if error.errno in (errno.EACCES, errno.EPERM):
            pytest.skip(f"Local HTTP server is unavailable: {error}")
        raise
    base = f"http://127.0.0.1:{listener.getsockname()[1]}"
    services = Services(
        AppConfig.model_validate(
            {"database": {"path": str(tmp_path / "crate.db")}, "api": {"base_url": base}}
        )
    )
    for section in (
        services.config.collections,
        services.config.sources,
        services.config.providers,
    ):
        for plugin in section.values():
            plugin.enabled = False
    add_set(services.db, "https://fixture.test/set", ["Fixture DJ"], ["Artist - Mobile Find"])

    cache_assessments(services)

    def no_judge(*args, **kwargs):
        pytest.fail("This transport test must never call a judge")

    monkeypatch.setattr(type(services.judge_backend()), "ask", no_judge)
    monkeypatch.setattr(type(services.judge_backend()), "available", lambda self: False)
    server = uvicorn.Server(uvicorn.Config(create_app(services, token=TOKEN), log_level="error"))
    thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.started, "Local API did not start"
        with httpx.Client(base_url=base, trust_env=False, timeout=5) as client:
            initialised = client.post(
                "/mcp",
                headers=MCP_HEADERS,
                json={
                    "jsonrpc": "2.0",
                    "id": 0,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {},
                        "clientInfo": {"name": "crate-transport-test", "version": "1"},
                    },
                },
            )
            assert initialised.status_code == 200, initialised.text
            protocol = initialised.json()["result"]["protocolVersion"]
            client.headers["MCP-Protocol-Version"] = protocol
            notification = client.post(
                "/mcp",
                headers=MCP_HEADERS,
                json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            )
            assert notification.status_code == 202, notification.text
            yield base, client
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        listener.close()
        assert not thread.is_alive(), "Local API did not stop"


def call_tool(client, name, arguments):
    response = client.post(
        "/mcp",
        headers=MCP_HEADERS,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert not result.get("isError"), result
    return result["structuredContent"]


def saved_crate(client):
    run = call_tool(client, "crates_create", {"selector": "Fixture DJ", "name": "Mobile crate"})
    deadline = time.monotonic() + 5
    while run["status"] == "running" and time.monotonic() < deadline:
        time.sleep(0.01)
        run = call_tool(client, "runs_show", {"run_id": run["id"]})
    assert run["status"] == "done", run
    return run["result"]


def test_mcp_http_request_returns_saved_token_free_crate_link(crate_server):
    base, client = crate_server
    crate = saved_crate(client)
    assert crate["url"] == f"{base}/crates/{crate['id']}"
    assert TOKEN not in crate["url"]
    assert not urlsplit(crate["url"]).fragment and not urlsplit(crate["url"]).query
    assert client.get(crate["url"]).status_code == 200
    assert client.get(f"/api/crates/{crate['id']}").status_code == 401
    shown = call_tool(client, "crates_show", {"crate_id": crate["id"]})
    assert shown["items"][0]["title"] == "Mobile Find"


def test_mcp_search_guidance_replaces_only_its_field(crate_server):
    _, client = crate_server
    call_tool(client, "settings_set", {"key": "notes", "value": "Existing track taste"})
    result = call_tool(
        client, "settings_set", {"key": "search_target_notes", "value": "Percussion-led sets"}
    )
    assert result["notes"] == "Existing track taste"
    assert result["search_target_notes"] == "Percussion-led sets"


def test_mcp_crate_link_connects_existing_and_fresh_mobile_browsers(crate_server):
    base, client = crate_server
    crate = saved_crate(client)
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Error as error:
            pytest.skip(f"Chromium is unavailable: {error}")
        try:
            enrolled = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True)
            unknown = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True)
            for context in (enrolled, unknown):
                context.route(
                    "**/*",
                    lambda route: (
                        route.continue_()
                        if route.request.url.startswith(base + "/")
                        else route.abort()
                    ),
                )
            page = enrolled.new_page()
            page.goto(f"{base}/?view=queue#token={TOKEN}")
            expect(page.locator("#tracks")).to_contain_text("Mobile Find")
            page.goto(crate["url"])
            expect(page.locator("#heading")).to_have_text("Mobile crate")
            expect(page.locator("#tracks")).to_contain_text("Mobile Find")
            expect(page.locator("#auth")).not_to_be_visible()
            assert page.url == crate["url"]
            fresh = unknown.new_page()
            fresh.goto(crate["url"])
            expect(fresh.locator("#auth")).to_have_count(0)
            expect(fresh.locator("#heading")).to_have_text("Mobile crate")
            expect(fresh.locator("#tracks")).to_contain_text("Mobile Find")
            assert fresh.url == crate["url"]
            unknown.clear_cookies()
            with fresh.expect_response(
                lambda response: (
                    response.url.endswith("/api/crates/" + str(crate["id"]))
                    and response.status == 200
                )
            ):
                fresh.locator("#refresh").click()
            assert unknown.cookies()
            expect(fresh.locator("#heading")).to_have_text("Mobile crate")
            expect(fresh.locator("#tracks")).to_contain_text("Mobile Find")
            assert fresh.url == crate["url"]
            assert page.evaluate("localStorage.getItem('crate-digger-token')") is None
        finally:
            browser.close()
