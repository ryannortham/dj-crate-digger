"""Connection editing in a local browser, with every API and media request intercepted."""

import json

from auth_helpers import OwnerClient as TestClient
from auth_helpers import create_owner_app as create_app
from conftest import choose_setting
from playwright.sync_api import expect
from test_web_browser import open_app
from web_helpers import check_phone_brand, fulfil_web_response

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


def test_provider_sign_ins_do_not_disable_other_connections(browser_page, tmp_path):
    page = browser_page
    page.set_viewport_size({"width": 390, "height": 1000})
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
            "events": [
                {"event": "login", "message": f"Open https://login.test/{name} (code LOGIN-CODE)"}
            ],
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
    page.get_by_role("button", name="Connections", exact=True).click()
    tidal = page.get_by_role("group", name="Tidal", exact=True)
    soundcloud = page.get_by_role("group", name="SoundCloud", exact=True)
    page.set_viewport_size({"width": 320, "height": 1000})
    for card, name in [(tidal, "Tidal"), (soundcloud, "SoundCloud")]:
        summary = card.get_by_role("button", name=f"{name} settings", exact=True)
        expect(summary).to_have_attribute("aria-expanded", "false")
        status = summary.get_by_text("Signed out", exact=True)
        expect(status).to_be_visible()
        assert status.evaluate("node => node.scrollWidth <= node.clientWidth")
        summary.click()
    page.set_viewport_size({"width": 390, "height": 1000})
    width_before = tidal.get_by_role("button", name="Sign in to Tidal", exact=True).bounding_box()[
        "width"
    ]
    assert (
        soundcloud.get_by_role("button", name="Sign in to SoundCloud", exact=True).bounding_box()[
            "width"
        ]
        == width_before
    )
    with page.expect_popup() as approval:
        tidal.get_by_role("button", name="Sign in to Tidal", exact=True).click()
    expect(approval.value).to_have_url("https://login.test/tidal")
    expect(tidal.get_by_role("switch", name="Enable Tidal")).to_be_disabled()
    expect(soundcloud.get_by_role("switch", name="Enable SoundCloud")).to_be_enabled()
    expect(soundcloud.get_by_role("button", name="Test SoundCloud connection")).to_be_enabled()
    page.evaluate("window.open = () => null")
    soundcloud.get_by_role("button", name="Sign in to SoundCloud", exact=True).click()
    approval_link = page.get_by_role("link", name="Open sign-in", exact=True)
    expect(approval_link).to_be_visible()
    expect(approval_link).to_have_attribute("href", "https://login.test/soundcloud")
    expect(soundcloud.get_by_role("region", name="Library task")).to_have_count(0)
    expect(page.get_by_text("LOGIN-CODE", exact=False)).to_have_count(0)
    expect(page.get_by_text("Task started.", exact=True)).to_have_count(0)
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
    page.get_by_role(
        "button" if page.viewport_size["width"] <= 850 else "tab", name="Connections", exact=True
    ).click()
    expect(page.locator(".connection-editor")).to_have_count(5)
    expect(page.locator('[data-slot="accordion-trigger"]')).to_have_count(0)
    expect(page.get_by_role("heading", name="Tracklist discovery", exact=True)).to_have_count(0)
    expect(page.get_by_label("Configure 1001tracklists", exact=True)).to_have_count(0)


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

        mcp = browser_page.get_by_role("heading", name="MCP API key", exact=True)
        expect(mcp).to_be_visible()
        expect(mcp.locator('[data-connection-logo="mcp"]')).to_be_visible()
        expect(browser_page.get_by_role("button", name="Reveal API key")).to_be_visible()
        expect(browser_page.get_by_label("Crate Digger password", exact=True)).to_have_value("")
        expect(browser_page.get_by_role("textbox", name="Integration API key")).to_have_count(0)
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
        browser_page.get_by_role("tab", name="Discovery", exact=True).click()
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


def test_folder_picker_browses_cancels_and_saves_only_selection(browser_page):
    from urllib.parse import parse_qs, urlsplit

    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 1000})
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
    page.set_viewport_size({"width": 390, "height": 1000})
    page.get_by_role("button", name="rekordbox settings", exact=True).click()
    trigger.click()
    expect(dialog.get_by_role("heading", name="Select Database Folder")).to_be_focused()
    expect(dialog).to_have_css("height", "1000px")
    folders = dialog.get_by_role("list", name="Folders")
    expect(folders).to_have_attribute("data-mobile-panel", "list")
    assert folders.get_by_role("button", name="Open Backups").bounding_box()["height"] >= 56
    dialog.get_by_role("button", name="Open New library", exact=True).click()
    selected = dialog.get_by_role("navigation", name="Folder path")
    expect(selected).to_contain_text("New library")
    check_phone_brand(dialog)
    dialog.get_by_role("button", name="Settings", exact=True).click()
    expect(page.get_by_role("navigation", name="Settings sections")).to_be_visible()
    expect(dialog).to_be_hidden()
    page.go_back()
    expect(selected).to_contain_text("New library")
    expect(dialog.get_by_text("No subfolders.", exact=True)).to_be_visible()
    page.go_back()
    expect(dialog).to_be_hidden()
    expect(trigger).to_be_focused()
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


def test_long_connections_scroll_only_inside_workspace(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 390, "height": 900})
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
    expect(page.locator(".player-slot")).to_have_attribute("data-open", "false")
    open_connections(page)
    for button in page.locator(".connection-editor h3 button[aria-expanded]").all():
        button.click()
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
