"""Connection editing in a local browser, with every API and media request intercepted."""

import json

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect
from test_web_browser import open_app

from crate_digger.app.config import AppConfig, load_config
from crate_digger.app.services import Services
from crate_digger.interfaces.api.app import create_app


def integrations():
    return [
        {
            "kind": "collection",
            "name": "rekordbox",
            "label": "rekordbox",
            "enabled": True,
            "description": "Use your DJ library to recognise the tracks you already own.",
            "capabilities": [],
            "hints": [],
            "fields": [
                {
                    "key": "enabled",
                    "label": "Use this connection",
                    "type": "boolean",
                    "value": True,
                },
                {
                    "key": "db_dir",
                    "label": "Database folder",
                    "type": "text",
                    "value": "/music/rekordbox",
                    "help": "The folder on your server.",
                },
                {
                    "key": "skip_sampler",
                    "label": "Ignore bundled sampler tracks",
                    "type": "boolean",
                    "value": True,
                },
            ],
        },
        {
            "kind": "judge",
            "name": "openai_decisions",
            "label": "OpenAI Decisions",
            "enabled": True,
            "description": "Assess discovered tracks against your listening taste.",
            "capabilities": [],
            "hints": ["Add your API key to assess discoveries."],
            "fields": [
                {
                    "key": "api_key",
                    "label": "API key",
                    "type": "password",
                    "value": "",
                    "configured": True,
                    "help": "Your saved key is never displayed.",
                },
                {
                    "key": "model",
                    "label": "Assessment model",
                    "type": "text",
                    "value": "gpt-6-luna",
                },
            ],
        },
        {
            "kind": "source",
            "name": "1001tracklists",
            "label": "1001tracklists",
            "enabled": True,
            "description": "Find tracks played in DJ sets and radio shows.",
            "capabilities": [],
            "hints": [],
            "fields": [
                {
                    "key": "max_tracklists_per_search",
                    "label": "Sets per search",
                    "type": "integer",
                    "value": 2,
                },
            ],
        },
        {
            "kind": "provider",
            "name": "tidal",
            "label": "Tidal",
            "enabled": False,
            "description": "Match tracks for listening.",
            "capabilities": ["login"],
            "hints": [],
            "fields": [
                {
                    "key": "enabled",
                    "label": "Use this connection",
                    "type": "boolean",
                    "value": False,
                },
                {
                    "key": "queue_tracks",
                    "label": "Tracks to match",
                    "type": "integer",
                    "value": 50,
                    "help": "Number of current recommendations to match for listening.",
                },
            ],
        },
        {
            "kind": "provider",
            "name": "soundcloud",
            "label": "SoundCloud",
            "enabled": False,
            "description": "Find listening links from references in fetched tracklists.",
            "capabilities": [],
            "hints": [],
            "fields": [
                {
                    "key": "enabled",
                    "label": "Use this connection",
                    "type": "boolean",
                    "value": False,
                },
            ],
        },
    ]


def open_connections(page):
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Connections", exact=True).click()
    expect(page.locator(".connection-editor")).to_have_count(5)


@pytest.mark.parametrize("width", [1440, 390])
def test_connections_autosave_fields_without_save_buttons_or_status_badges(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    data = integrations()
    calls = open_app(page, integrations=data, queue={"items": []})
    writes = []

    def save(route):
        body = json.loads(route.request.post_data)
        writes.append(body)
        field = next(field for field in data[0]["fields"] if field["key"] == body["field"])
        field["value"] = body["value"]
        route.fulfill(json=data[0])

    page.route("**/api/integrations/collection/rekordbox", save)
    open_connections(page)
    page.get_by_label("Configure rekordbox", exact=True).click()
    row = page.locator(".connection-editor").filter(
        has=page.get_by_label("Configure rekordbox", exact=True)
    )
    row.get_by_label("Database folder", exact=True).fill("/new/database")
    row.get_by_label("Ignore bundled sampler tracks", exact=True).click()
    expect(row.locator(".connection-field[aria-busy=true]")).to_have_count(0)
    expect(row.get_by_label("Ignore bundled sampler tracks", exact=True)).not_to_be_checked()
    page.wait_for_function("!document.querySelector('.connection-field[aria-busy=true]')")
    assert writes == [
        {"field": "db_dir", "value": "/new/database"},
        {"field": "skip_sampler", "value": False},
    ]
    expect(page.get_by_role("button", name="Save", exact=True)).to_have_count(0)
    expect(page.locator(".connection-badge")).to_have_count(0)
    assert not any(method == "POST" for method, _ in calls)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_connection_error_preserves_entered_secret_and_allows_retry(browser_page):
    page = browser_page
    data = integrations()
    open_app(page, integrations=data)
    writes = []

    def save(route):
        writes.append(json.loads(route.request.post_data))
        if len(writes) == 1:
            route.fulfill(
                status=422, json={"detail": "Could not save the secret. Check permissions."}
            )
        else:
            data[1]["hints"] = []
            route.fulfill(json=data[1])

    page.route("**/api/integrations/judge/openai_decisions", save)
    open_connections(page)
    page.get_by_label("Configure OpenAI Decisions", exact=True).click()
    key = page.get_by_label("API key", exact=True)
    expect(key).to_have_value("")
    key.fill("fixture-private-key")
    key.press("Tab")
    retry = page.get_by_role(
        "button", name="Retry API key for OpenAI Decisions", exact=True, include_hidden=True
    )
    expect(
        page.locator('[data-slot="toast"][data-type="error"] [data-slot="toast-description"]')
    ).to_be_visible()
    expect(key).to_have_value("fixture-private-key")
    retry.click()
    expect(key).to_have_value("")
    expect(retry).to_be_hidden()
    assert "fixture-private-key" not in page.locator("body").inner_text()
    assert len(writes) == 2


def test_enabling_provider_makes_sign_in_available_immediately(browser_page):
    page = browser_page
    data = integrations()
    open_app(page, integrations=data)

    def save(route):
        assert json.loads(route.request.post_data) == {"field": "enabled", "value": True}
        data[3]["enabled"] = True
        data[3]["fields"][0]["value"] = True
        route.fulfill(json=data[3])

    page.route("**/api/integrations/provider/tidal", save)
    open_connections(page)
    page.get_by_label("Configure Tidal", exact=True).click()
    row = page.locator(".connection-editor").filter(
        has=page.get_by_label("Configure Tidal", exact=True)
    )
    expect(row.get_by_role("button", name="Sign in to Tidal", exact=True)).to_be_hidden()
    row.get_by_label("Use this connection", exact=True).click()
    expect(row.get_by_role("button", name="Sign in to Tidal", exact=True)).to_be_visible()
    expect(row.get_by_role("button", name="Sign in to Tidal", exact=True)).to_be_enabled()


def test_old_backend_explains_missing_configuration_controls(browser_page):
    data = integrations()
    for integration in data:
        del integration["fields"]
    open_app(browser_page, integrations=data)
    open_connections(browser_page)
    expect(browser_page.locator('[data-slot="toast"][data-type="error"]').first).to_contain_text(
        "Connection settings are unavailable"
    )
    expect(browser_page.locator('[data-slot="toast"][data-type="error"]').first).to_contain_text(
        "Restart the Crate Digger server"
    )


def test_browser_edits_and_reloads_configuration_through_real_api(browser_page, tmp_path):
    services = Services(
        AppConfig.model_validate(
            {
                "database": {"path": str(tmp_path / "db")},
                "collections": {
                    "rekordbox": {
                        "db_dir": str(tmp_path / "rekordbox"),
                    }
                },
                "sources": {"1001tracklists": {"user_data_dir": str(tmp_path / "browser")}},
                "providers": {"tidal": {"session_path": str(tmp_path / "session.json")}},
            }
        )
    )
    with TestClient(create_app(services, token="fixture")) as client:

        def route(request):
            url = request.request.url
            assert url.startswith("http://fixture.test/"), url
            response = client.request(
                request.request.method,
                url.removeprefix("http://fixture.test"),
                headers={
                    "Authorization": "Bearer fixture",
                    "Content-Type": request.request.headers.get("content-type", "application/json"),
                },
                content=request.request.post_data,
            )
            request.fulfill(
                status=response.status_code,
                body=response.content,
                content_type=response.headers.get("content-type"),
            )

        browser_page.route("**/*", route)
        browser_page.goto("http://fixture.test/?view=connections")
        browser_page.get_by_label("Configure rekordbox", exact=True).click()
        collection = browser_page.locator(".connection-editor").filter(
            has=browser_page.get_by_label("Configure rekordbox", exact=True)
        )
        expect(collection.locator(".connection-field")).to_have_count(3)
        expect(collection.get_by_label("Database folder", exact=True)).to_be_visible()
        expect(collection.get_by_label("Ignore bundled sampler tracks", exact=True)).to_be_visible()
        expect(browser_page.get_by_label("Configure Collection folder", exact=True)).to_have_count(
            0
        )
        expect(browser_page.get_by_label("Library format", exact=True)).to_have_count(0)
        expect(browser_page.get_by_label("XML export", exact=True)).to_have_count(0)
        expect(browser_page.get_by_label("Music folder", exact=True)).to_have_count(0)
        browser_page.get_by_label("Configure Tidal", exact=True).click()
        tracks = browser_page.get_by_label("Tracks to match", exact=True)
        expect(tracks).to_have_value("50")
        tracks.fill("25")
        with browser_page.expect_response(lambda response: response.request.method == "PATCH"):
            tracks.press("Tab")
        expect(
            tracks.locator('xpath=ancestor::*[contains(@class,"connection-field")]')
        ).not_to_have_attribute("aria-busy", "true")
        assert load_config().providers["tidal"].queue_tracks == 25
        browser_page.reload()
        browser_page.get_by_label("Configure Tidal", exact=True).click()
        expect(browser_page.get_by_label("Tracks to match", exact=True)).to_have_value("25")



def test_testing_saves_latest_edit_first_and_clears_result_when_changed(browser_page):
    page = browser_page
    data = integrations()
    open_app(page, integrations=data)
    events = []

    def save(route):
        body = json.loads(route.request.post_data)
        events.append(("save", body["value"]))
        data[0]["fields"][1]["value"] = body["value"]
        route.fulfill(json=data[0])

    def check(route):
        events.append(("check", data[0]["fields"][1]["value"]))
        route.fulfill(json={"status": "done", "message": "Database readable. Found 4 tracks."})

    page.route("**/api/integrations/collection/rekordbox", save)
    page.route("**/api/integrations/collection/rekordbox/check", check)
    open_connections(page)
    page.get_by_label("Configure rekordbox", exact=True).click()
    path = page.get_by_label("Database folder", exact=True)
    path.fill("/latest/database")
    page.get_by_role("button", name="Test rekordbox connection", exact=True).click()
    expect(page.get_by_text("Database readable. Found 4 tracks.", exact=True)).to_be_visible()
    assert events == [("save", "/latest/database"), ("check", "/latest/database")]
    path.fill("/changed/database")
    expect(page.locator(".connection-result").filter(has_text="Test passed")).to_have_count(0)


def test_autosave_preserves_edits_made_during_an_inflight_write(browser_page):
    page = browser_page
    data = integrations()
    open_app(page, integrations=data)
    held = []
    writes = []

    def save(route):
        body = json.loads(route.request.post_data)
        writes.append(body["value"])
        if len(writes) == 1:
            held.append(route)
        else:
            data[0]["fields"][1]["value"] = body["value"]
            route.fulfill(json=data[0])

    page.route("**/api/integrations/collection/rekordbox", save)
    open_connections(page)
    page.get_by_label("Configure rekordbox", exact=True).click()
    path = page.get_by_label("Database folder", exact=True)
    with page.expect_request(lambda request: request.method == "PATCH"):
        path.fill("/first")
        path.press("Tab")
    path.fill("/second")
    data[0]["fields"][1]["value"] = "/first"
    with page.expect_response(
        lambda response: (
            response.request.method == "PATCH" and '"/second"' in response.request.post_data
        )
    ):
        held[0].fulfill(json=data[0])
    expect(path).to_have_value("/second")
    assert writes == ["/first", "/second"]


def test_navigation_flushes_pending_autosave(browser_page):
    page = browser_page
    data = integrations()
    open_app(page, integrations=data)
    writes = []

    def save(route):
        body = json.loads(route.request.post_data)
        writes.append(body["value"])
        data[0]["fields"][1]["value"] = body["value"]
        route.fulfill(json=data[0])

    page.route("**/api/integrations/collection/rekordbox", save)
    open_connections(page)
    page.get_by_label("Configure rekordbox", exact=True).click()
    with page.expect_response(lambda response: response.request.method == "PATCH"):
        page.get_by_label("Database folder", exact=True).fill("/before-navigation")
        page.get_by_role("tab", name="Activity", exact=True).click()
    assert writes == ["/before-navigation"]
    page.get_by_role("tab", name="Connections", exact=True).click()
    expect(page.get_by_label("Database folder", exact=True)).to_have_value("/before-navigation")


def test_failed_connection_check_shows_reason_without_success_indicator(browser_page):
    page = browser_page
    open_app(page, integrations=integrations())
    page.route(
        "**/api/integrations/collection/rekordbox/check",
        lambda route: route.fulfill(
            json={"status": "failed", "message": "No readable rekordbox database in /missing"}
        ),
    )
    open_connections(page)
    page.get_by_label("Configure rekordbox", exact=True).click()
    page.get_by_role("button", name="Test rekordbox connection", exact=True).click()
    expect(
        page.locator('[data-slot="toast"][data-type="error"] [data-slot="toast-title"]')
    ).to_have_count(0)
    expect(
        page.locator('[data-slot="toast-description"]').filter(
            has_text="No readable rekordbox database in /missing"
        )
    ).to_be_visible()
    expect(page.get_by_text("Test passed", exact=True)).to_have_count(0)
