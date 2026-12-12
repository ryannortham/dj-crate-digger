"""Connection editing in a local browser, with every API and media request intercepted."""

import json

import pytest
from auth_helpers import OwnerClient as TestClient
from auth_helpers import create_owner_app as create_app
from conftest import choose_setting
from playwright.sync_api import expect
from test_web_browser import open_app
from web_helpers import fulfil_web_response

from crate_digger.app.config import AppConfig, load_config
from crate_digger.app.services import Services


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
                    "directory": True,
                    "label": "Database folder",
                    "type": "text",
                    "value": "/music/rekordbox",
                    "help": "The folder on your server.",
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


@pytest.mark.parametrize(
    "name,label,url",
    [
        ("tidal", "Tidal", "https://login.tidal.com/activate/LOGIN-CODE"),
        ("soundcloud", "SoundCloud", "https://secure.soundcloud.com/activate/LOGIN-CODE"),
    ],
)
@pytest.mark.parametrize("blocked", [False, True])
def test_sign_in_opens_a_tab_or_offers_toast_action(
    browser_page, tmp_path, name, label, url, blocked
):
    page = browser_page
    services = Services(AppConfig(database={"path": tmp_path / "db"}))
    row = next(item for item in services.integrations_list() if item["name"] == name)
    assert row["login_browser"]
    row["enabled"] = True
    row["login_label"] = f"Sign in to {label}"
    row["connection"] = {"connected": False}
    run = {
        "id": 100,
        "kind": "integrations-login",
        "status": "running",
        "params": {"name": name},
        "events": [{"event": "login", "message": f"Open {url} (code LOGIN-CODE)"}],
    }
    open_app(page, integrations=[row])
    page.route(
        "**/api/runs",
        lambda route: route.fulfill(json=run if route.request.method == "POST" else []),
    )
    page.route("**/api/runs/100", lambda route: route.fulfill(json=run))
    page.context.route(url, lambda route: route.fulfill(body="Sign in", content_type="text/html"))
    if blocked:
        page.evaluate("window.open = () => null")
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Connections", exact=True).click()
    card = page.get_by_role("group", name=label, exact=True)
    button = card.get_by_role("button", name=f"Sign in to {label}", exact=True)
    expect(button).to_have_text("Sign in")
    if blocked:
        button.click()
        expect(page.get_by_role("link", name="Open sign-in", exact=True)).to_be_visible()
    else:
        with page.expect_popup() as approval:
            button.click()
        expect(approval.value).to_have_url(url)
    expect(card.get_by_role("button", name=f"Signing in to {label}…")).to_be_disabled()
    expect(card.get_by_role("region", name="Library task")).to_have_count(0)
    expect(page.get_by_text("LOGIN-CODE", exact=False)).to_have_count(0)
    expect(page.get_by_text("Task started.", exact=True)).to_have_count(0)


@pytest.mark.parametrize("width", [390, 1440])
def test_provider_sign_ins_do_not_disable_other_connections(browser_page, tmp_path, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    services = Services(AppConfig(database={"path": tmp_path / "db"}))
    rows = [row for row in services.integrations_list() if row["name"] in ("tidal", "soundcloud")]
    for row in rows:
        row["enabled"] = True
        row["login_label"] = f"Sign in to {row['label']}"
        row["connection"] = {"connected": False}
    open_app(page, integrations=rows)
    runs = {}

    def start(route):
        if route.request.method == "GET":
            route.fulfill(json=list(runs.values()))
            return
        body = json.loads(route.request.post_data)
        name = body["params"]["name"]
        run_id = 1 if name == "tidal" else 2
        runs[run_id] = {
            "id": run_id,
            "kind": "integrations-login",
            "status": "running",
            "params": {"name": name},
            "events": [{"event": "login", "message": f"Open https://login.test/{name}"}],
        }
        route.fulfill(json=runs[run_id])

    page.route("**/api/runs", start)
    page.route(
        "**/api/runs/*",
        lambda route: route.fulfill(json=runs[int(route.request.url.rsplit("/", 1)[1])]),
    )
    page.route(
        "**/api/integrations/provider/*/check",
        lambda route: route.fulfill(json={"status": "done", "message": "Account verified."}),
    )
    page.context.route(
        "https://login.test/**",
        lambda route: route.fulfill(body="Sign in", content_type="text/html"),
    )
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Connections", exact=True).click()
    tidal = page.get_by_role("group", name="Tidal", exact=True)
    soundcloud = page.get_by_role("group", name="SoundCloud", exact=True)
    width_before = tidal.get_by_role("button", name="Sign in to Tidal", exact=True).bounding_box()[
        "width"
    ]
    assert (
        soundcloud.get_by_role("button", name="Sign in to SoundCloud", exact=True).bounding_box()[
            "width"
        ]
        == width_before
    )
    with page.expect_popup():
        tidal.get_by_role("button", name="Sign in to Tidal", exact=True).click()
    expect(tidal.get_by_role("switch", name="Enable Tidal")).to_be_disabled()
    expect(soundcloud.get_by_role("switch", name="Enable SoundCloud")).to_be_enabled()
    expect(soundcloud.get_by_role("button", name="Test SoundCloud connection")).to_be_enabled()
    with page.expect_popup():
        soundcloud.get_by_role("button", name="Sign in to SoundCloud", exact=True).click()
    expect(tidal.get_by_role("button", name="Signing in to Tidal…")).to_be_disabled()
    expect(soundcloud.get_by_role("button", name="Signing in to SoundCloud…")).to_be_disabled()
    assert (
        tidal.get_by_role("button", name="Signing in to Tidal…").bounding_box()["width"]
        == width_before
    )
    assert (
        soundcloud.get_by_role("button", name="Signing in to SoundCloud…").bounding_box()["width"]
        == width_before
    )
    next(row for row in rows if row["name"] == "tidal")["connection"]["connected"] = True
    runs[1].update(status="done", result={"logged_in": True})
    expect(tidal.get_by_role("button", name="Reconnect Tidal")).to_be_enabled()
    expect(soundcloud.get_by_role("button", name="Signing in to SoundCloud…")).to_be_disabled()
    expect(page.locator('[data-slot="toast"][data-type="success"]')).to_contain_text(
        "Tidal connected."
    )


def open_connections(page):
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Connections", exact=True).click()
    expect(page.locator(".connection-editor")).to_have_count(4)
    expect(page.locator('[data-slot="accordion-trigger"]')).to_have_count(0)
    expect(page.get_by_role("heading", name="Tracklist discovery", exact=True)).to_have_count(0)
    expect(page.get_by_label("Configure 1001tracklists", exact=True)).to_have_count(0)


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

    row = page.get_by_role("group", name="rekordbox", exact=True)
    heading = row.get_by_role("heading", name="rekordbox", level=3, exact=True)
    expect(heading).to_be_visible()
    expect(heading.locator('[data-connection-logo="rekordbox"]')).to_be_visible()
    expect(row.get_by_text("Use this connection", exact=True)).to_have_count(0)
    title_box = heading.bounding_box()
    toggle_box = row.get_by_role("switch", name="Enable rekordbox", exact=True).bounding_box()
    assert (
        abs(title_box["y"] + title_box["height"] / 2 - toggle_box["y"] - toggle_box["height"] / 2)
        < 1
    )
    assert toggle_box["x"] + toggle_box["width"] < title_box["x"]
    row.get_by_label("Database folder", exact=True).fill("/new/database")
    row.get_by_label("Enable rekordbox", exact=True).click()
    expect(row.locator(".connection-field[aria-busy=true]")).to_have_count(0)
    expect(row.get_by_label("Enable rekordbox", exact=True)).not_to_be_checked()
    page.wait_for_function("!document.querySelector('.connection-field[aria-busy=true]')")
    assert writes == [
        {"field": "db_dir", "value": "/new/database"},
        {"field": "enabled", "value": False},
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

    row = page.get_by_role("group", name="Tidal", exact=True)
    expect(row.get_by_role("button", name="Sign in to Tidal", exact=True)).to_be_disabled()
    row.get_by_label("Enable Tidal", exact=True).click()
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
                headers=request.request.headers,
                content=request.request.post_data,
            )
            fulfil_web_response(request, response)

        browser_page.route("**/*", route)
        browser_page.goto("http://fixture.test/?view=connections")

        collection = browser_page.get_by_role("group", name="rekordbox", exact=True)
        expect(collection.locator(".connection-field")).to_have_count(2)
        expect(collection.get_by_label("Database folder", exact=True)).to_be_visible()
        expect(collection.get_by_label("Ignore bundled sampler tracks", exact=True)).to_have_count(
            0
        )
        expect(browser_page.get_by_label("Configure Collection folder", exact=True)).to_have_count(
            0
        )
        expect(browser_page.get_by_label("Library format", exact=True)).to_have_count(0)
        expect(browser_page.get_by_label("XML export", exact=True)).to_have_count(0)
        expect(browser_page.get_by_label("Music folder", exact=True)).to_have_count(0)

        expect(browser_page.get_by_label("Tracks to match", exact=True)).to_have_count(0)
        tidal = browser_page.get_by_role("group", name="Tidal", exact=True)
        enabled = tidal.get_by_label("Enable Tidal", exact=True)
        expect(enabled).to_be_checked()
        with browser_page.expect_response(lambda response: response.request.method == "PATCH"):
            enabled.click()
        expect(enabled).not_to_be_checked()
        assert not load_config().providers["tidal"].enabled
        browser_page.reload()
        expect(enabled).not_to_be_checked()

        source_before = (
            load_config()
            .sources["1001tracklists"]
            .model_dump(exclude={"max_tracklists_per_search"})
        )
        browser_page.get_by_role("tab", name="General", exact=True).click()
        group = browser_page.get_by_role("radiogroup", name="Sets per artist", exact=True)
        expect(
            browser_page.locator('.discovery-settings [data-slot="button-group"]').first
        ).to_have_accessible_name("Sets per artist")
        expect(group.get_by_role("radio", name="2", exact=True)).to_be_checked()
        for value in (1, 2, 3, 4, 5):
            with browser_page.expect_response(lambda response: response.request.method == "PATCH"):
                choose_setting(browser_page, "Sets per artist", str(value))
            expect(group.get_by_role("radio", name=str(value), exact=True)).to_be_checked()
            assert load_config().sources["1001tracklists"].max_tracklists_per_search == value
            expect(browser_page.locator(".setting-effect").first).to_have_text(
                f"Search the latest {value} {'set' if value == 1 else 'sets'} per artist."
            )
        browser_page.reload()
        expect(group.get_by_role("radio", name="5", exact=True)).to_be_checked()
        assert (
            load_config()
            .sources["1001tracklists"]
            .model_dump(exclude={"max_tracklists_per_search"})
            == source_before
        )


def test_testing_saves_latest_edit_first_and_clears_result_when_changed(browser_page):
    page = browser_page
    data = integrations()
    open_app(page, integrations=data)
    events = []
    checks = []

    def save(route):
        body = json.loads(route.request.post_data)
        events.append(("save", body["value"]))
        data[0]["fields"][1]["value"] = body["value"]
        route.fulfill(json=data[0])

    def check(route):
        events.append(("check", data[0]["fields"][1]["value"]))
        checks.append(route)

    page.route("**/api/integrations/collection/rekordbox", save)
    page.route("**/api/integrations/collection/rekordbox/check", check)
    open_connections(page)

    path = page.get_by_label("Database folder", exact=True)
    path.fill("/latest/database")
    test = page.get_by_role("button", name="Test rekordbox connection", exact=True)
    test.hover()
    expect(page.get_by_role("tooltip")).to_contain_text("Test connection")
    path_box, test_box = path.bounding_box(), test.bounding_box()
    assert test_box["x"] >= path_box["x"] + path_box["width"]
    assert abs(test_box["y"] + test_box["height"] / 2 - path_box["y"] - path_box["height"] / 2) < 1
    test.click()
    expect(test).to_have_attribute("data-test-status", "testing")
    expect(test).to_be_disabled()
    checks[0].fulfill(json={"status": "done", "message": "Database readable. Found 4 tracks."})
    expect(test).to_have_attribute("data-test-status", "done")
    expect(test).to_be_enabled()
    expect(
        page.locator('[data-slot="toast"][data-type="success"] [data-slot="toast-description"]')
    ).to_have_text("rekordbox connected.")
    assert events == [("save", "/latest/database"), ("check", "/latest/database")]
    path.fill("/changed/database")
    expect(test).to_have_attribute("data-test-status", "idle")
    expect(page.locator('[data-slot="toast"][data-type="success"]')).to_have_count(0)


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

    with page.expect_response(lambda response: response.request.method == "PATCH"):
        page.get_by_label("Database folder", exact=True).fill("/before-navigation")
        page.get_by_role("tab", name="Activity", exact=True).click()
    assert writes == ["/before-navigation"]
    page.get_by_role("tab", name="Connections", exact=True).click()
    expect(page.get_by_label("Database folder", exact=True)).to_have_value("/before-navigation")


@pytest.mark.parametrize("http_error", [False, True])
def test_failed_connection_check_shows_error_toast(browser_page, http_error):
    page = browser_page
    open_app(page, integrations=integrations())
    page.route(
        "**/api/integrations/collection/rekordbox/check",
        lambda route: route.fulfill(
            status=500 if http_error else 200,
            json={"detail": "No readable rekordbox database in /missing"}
            if http_error
            else {"status": "failed", "message": "No readable rekordbox database in /missing"},
        ),
    )
    open_connections(page)

    page.get_by_role("button", name="Test rekordbox connection", exact=True).click()
    expect(
        page.locator('[data-slot="toast"][data-type="error"] [data-slot="toast-description"]')
    ).to_have_text("Couldn’t connect to rekordbox. Check its settings.")
    expect(page.locator(".connection-result")).to_have_count(0)
    expect(page.locator('[data-slot="toast"][data-type="success"]')).to_have_count(0)
    expect(page.get_by_text("Test passed", exact=True)).to_have_count(0)


@pytest.mark.parametrize("width", [1440, 390])
def test_folder_picker_browses_cancels_and_saves_only_selection(browser_page, width):
    from urllib.parse import parse_qs, urlsplit

    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    data = integrations()
    calls = open_app(page, integrations=data, queue={"items": []})
    browses, writes = [], []

    def browse(route):
        params = parse_qs(urlsplit(route.request.url).query)
        assert params["field"] == ["db_dir"]
        path = params.get("path", [data[0]["fields"][1]["value"]])[0]
        browses.append(path)
        directories = (
            [
                {"name": name, "path": f"/music/rekordbox/{name}"}
                for name in ("Backups", "New library", "Private")
            ]
            if path == "/music/rekordbox"
            else []
        )
        if path.endswith("/Private"):
            route.fulfill(
                status=422,
                json={"detail": "Permission denied. Choose a folder the server can read."},
            )
            return
        route.fulfill(
            json={
                "path": path,
                "parent": path.rsplit("/", 1)[0],
                "breadcrumbs": [
                    {"name": "rekordbox", "path": "/music/rekordbox"},
                    {"name": path.rsplit("/", 1)[-1], "path": path},
                ]
                if path != "/music/rekordbox"
                else [{"name": "rekordbox", "path": path}],
                "directories": directories,
            }
        )

    def save(route):
        body = json.loads(route.request.post_data)
        writes.append(body)
        data[0]["fields"][1]["value"] = body["value"]
        route.fulfill(json=data[0])

    page.route("**/api/integrations/collection/rekordbox/folders?*", browse)
    page.route("**/api/integrations/collection/rekordbox", save)
    open_connections(page)
    assert browses == []
    trigger = page.get_by_role("button", name="Browse database folder", exact=True)
    trigger.hover()
    expect(page.get_by_role("tooltip", name="Browse Folders", exact=True)).to_be_visible()
    trigger.click()
    dialog = page.get_by_role("dialog", name="Select Database Folder", exact=True)
    expect(dialog.get_by_role("button", name="Open Backups", exact=True)).to_be_visible()
    expect(dialog.get_by_role("heading", name="Select Database Folder")).to_be_focused()
    expect(page.get_by_role("tooltip")).to_have_count(0)
    dialog.get_by_role("button", name="Close", exact=True).hover()
    expect(page.get_by_role("tooltip")).to_have_text("Close")
    expect(dialog.get_by_label("Filter folders", exact=True)).to_have_count(0)
    expect(dialog.get_by_role("button", name="Parent folder", exact=True)).to_have_count(0)
    expect(
        dialog.get_by_text("Folders available to the Crate Digger server.", exact=True)
    ).to_have_count(0)
    dialog.get_by_role("button", name="Open New library", exact=True).click()
    expect(dialog.get_by_text("No subfolders.", exact=True)).to_be_visible()
    assert writes == []
    dialog.get_by_role("navigation", name="Folder path").get_by_role(
        "button", name="rekordbox", exact=True
    ).click()
    dialog.get_by_role("button", name="Open Private", exact=True).click()
    expect(dialog.get_by_role("alert")).to_contain_text("Permission denied")
    expect(dialog.get_by_role("button", name="Select Folder", exact=True)).to_be_disabled()
    dialog.get_by_role("button", name="Go Back", exact=True).click()
    expect(dialog.get_by_role("button", name="Open Backups", exact=True)).to_be_visible()
    expect(dialog.get_by_role("button", name="Cancel", exact=True)).to_have_count(0)
    dialog.get_by_role("button", name="Close", exact=True).click()
    expect(dialog).to_be_hidden()
    expect(trigger).to_be_focused()
    expect(page.get_by_role("tooltip")).to_have_count(0)
    page.keyboard.press("Tab")
    page.keyboard.press("Shift+Tab")
    expect(trigger).to_be_focused()
    expect(page.get_by_role("tooltip", name="Browse Folders", exact=True)).to_be_visible()
    assert writes == []
    trigger.click()
    dialog.get_by_role("button", name="Open New library", exact=True).click()
    expect(dialog.get_by_text("No subfolders.", exact=True)).to_be_visible()
    dialog.get_by_role("button", name="Select Folder", exact=True).click()
    expect(dialog).to_be_hidden()
    expect(page.get_by_label("Database folder", exact=True)).to_have_value(
        "/music/rekordbox/New library"
    )
    expect(page.locator(".connection-field[aria-busy=true]")).to_have_count(0)
    assert writes == [{"field": "db_dir", "value": "/music/rekordbox/New library"}]
    assert not any(
        method == "POST" and (path.endswith("/check") or path == "/api/runs")
        for method, path in calls
    )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("engine", ["chromium", "firefox"])
@pytest.mark.parametrize("width", [2048, 390])
def test_long_connections_scroll_only_inside_workspace(web_playwright, engine, width):
    browser = getattr(web_playwright, engine).launch()
    try:
        page = browser.new_page(viewport={"width": width, "height": 900})
        page.emulate_media(reduced_motion="reduce")
        data = integrations()
        for row in (data[1], data[4]):
            row["fields"].extend(
                {
                    "key": f"extra_{index}",
                    "label": f"Connection setting {index}",
                    "type": "text",
                    "value": "saved",
                }
                for index in range(8)
            )
        open_app(
            page,
            integrations=data,
            queue={
                "items": [
                    {
                        "track_id": 1,
                        "title": "Discovery",
                        "artist": "Producer",
                        "facts": {},
                        "links": [{"provider": "tidal", "url": "https://tidal.com/track/1"}],
                    }
                ]
            },
        )
        expect(page.locator(".player-slot")).to_have_attribute("data-open", "true")
        open_connections(page)
        geometry = """() => {
            const rect = selector => {
                const r = document.querySelector(selector).getBoundingClientRect();
                return [r.x, r.y, r.width, r.height];
            };
            return {
                header: rect('.workspace-header'),
                navigation: rect(document.querySelector('.sidebar') ? '.sidebar' : '.topbar'),
                player: rect('.player-slot'),
            };
        }"""
        before = page.evaluate(geometry)
        assert page.locator("main").evaluate("node => node.scrollHeight > node.clientHeight")
        assert page.evaluate("document.documentElement.scrollHeight <= innerHeight")
        page.locator("main").evaluate("node => { node.scrollTop = node.scrollHeight; }")
        assert page.locator("main").evaluate("node => node.scrollTop > 0")
        page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
        assert page.evaluate("window.scrollY") == 0
        assert page.evaluate(geometry) == before
        assert page.evaluate("document.documentElement.scrollHeight <= innerHeight")
    finally:
        browser.close()


@pytest.mark.parametrize("width", [1440, 390])
def test_judge_key_mask_inline_test_and_enable_toggle(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    open_app(page, integrations=integrations())
    settings = {"judge_enabled": True}
    writes = []

    def settings_route(route):
        if route.request.method == "PATCH":
            body = json.loads(route.request.post_data)
            writes.append(body)
            settings.update(body)
        route.fulfill(json=settings)

    page.route("**/api/settings", settings_route)
    open_connections(page)
    row = page.get_by_role("group", name="OpenAI Decisions", exact=True)
    key = row.get_by_label("API key", exact=True)
    expect(key).to_have_attribute("placeholder", "••••••••")
    expect(key).to_have_value("")
    expect(row.locator("input")).to_have_count(1)
    test = row.get_by_role("button", name="Test OpenAI Decisions connection", exact=True)
    key_box, test_box = key.bounding_box(), test.bounding_box()
    assert test_box["x"] >= key_box["x"] + key_box["width"]
    assert abs(test_box["y"] + test_box["height"] / 2 - key_box["y"] - key_box["height"] / 2) < 1
    toggle = row.get_by_role("switch", name="Enable OpenAI Decisions", exact=True)
    expect(toggle).to_be_checked()
    toggle.click()
    expect(toggle).not_to_be_checked()
    expect(test).to_be_disabled()
    assert writes == [{"judge_enabled": False}]
    page.reload()
    expect(toggle).not_to_be_checked()
    toggle.click()
    expect(test).to_be_enabled()
    assert writes[-1] == {"judge_enabled": True}


@pytest.mark.parametrize(
    "name,label", [("tidal", "Tidal"), ("soundcloud", "SoundCloud"), ("beatport", "Beatport")]
)
@pytest.mark.parametrize("width", [390, 1440])
def test_provider_actions_group_tests_with_reconnect_and_toast_diagnostics(
    browser_page, tmp_path, name, label, width
):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    services = Services(AppConfig(database={"path": tmp_path / "db"}))
    row = next(item for item in services.integrations_list() if item["name"] == name)
    row["enabled"] = True
    next(field for field in row["fields"] if field["key"] == "enabled")["value"] = True
    row["login_label"] = f"Sign in to {label}"
    row["connection"] = {
        "connected": True,
        "features": [{"label": "Catalogue", "status": "verified"}],
    }
    open_app(page, integrations=[row])
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Connections", exact=True).click()
    card = page.get_by_role("group", name=label, exact=True)
    expect(card.get_by_label("Prefer other playback sources", exact=True)).to_have_count(0)
    for text in ("Connected", "Not connected", "Catalogue", "Verified", "Access unverified"):
        expect(card.get_by_text(text, exact=True)).to_have_count(0)
    reconnect = card.get_by_role("button", name=f"Reconnect {label}", exact=True)
    expect(reconnect).to_have_text("Reconnect")
    test = card.get_by_role("button", name=f"Test {label} connection", exact=True)
    assert test.evaluate(
        "node => [...node.parentElement.querySelectorAll('button')].some(button => button.textContent.includes('Reconnect'))"
    )
    reconnect_box, test_box = reconnect.bounding_box(), test.bounding_box()
    assert test_box["x"] >= reconnect_box["x"] + reconnect_box["width"]
    assert (
        abs(
            test_box["y"]
            + test_box["height"] / 2
            - reconnect_box["y"]
            - reconnect_box["height"] / 2
        )
        < 1
    )
    for status, message, toast_type, text in (
        ("failed", "Connection was rejected.", "error", f"Sign in to {label} again."),
        ("done", "Catalogue and previews verified.", "success", f"{label} connected."),
    ):
        page.route(
            f"**/api/integrations/provider/{name}/check",
            lambda route, _request, result={"status": status, "message": message}: route.fulfill(
                json=result
            ),
            times=1,
        )
        test.click()
        toast = page.locator(f'[data-slot="toast"][data-type="{toast_type}"]')
        expect(toast.locator('[data-slot="toast-description"]')).to_have_text(text)
        expect(card.get_by_text(message, exact=False)).to_have_count(0)
        expect(test).to_have_attribute("data-test-status", status)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if status == "failed":
            toast.locator("[data-slot=toast-close]").click()
            expect(toast).to_be_hidden()
