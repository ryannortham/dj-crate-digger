"""People, tuning and activity flows with local request doubles and no external side effects."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import Error, expect, sync_playwright

SOURCE = Path(__file__).resolve().parents[1] / "ui" / "src"


@pytest.fixture
def app_page():
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Error as error:
            pytest.skip(f"Chromium is unavailable: {error}")
        page = browser.new_page()
        yield page
        browser.close()


def mock_app(page):
    data = {
        "prefs": {"dj": None, "producer": "less"},
        "calls": [],
        "runs": [],
        "settings": {
            "queue_size": 37,
            "exploration_share": 0.17,
            "freshness_weight": 1,
            "freshness_half_life_days": 90,
            "search_target_exploration_share": 0.2,
            "notes": "Rolling tracks",
        },
        "hold_settings": False,
        "held": [],
    }
    item = {"track_id": 1, "artist": "Both", "title": "Discovery", "facts": {}, "links": []}

    def route(request):
        url = urlparse(request.request.url)
        path, method, query = url.path, request.request.method, parse_qs(url.query)
        data["calls"].append((method, path, request.request.post_data))
        body, status = {}, 200
        if not path.startswith("/api/"):
            filename = SOURCE / ("index.html" if path == "/" else path.removeprefix("/assets/"))
            assert filename.is_file(), path
            kind = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}
            request.fulfill(body=filename.read_bytes(), content_type=kind[filename.suffix])
            return
        if path == "/api/queue":
            body = {"items": [item], "notes": []}
        elif path == "/api/tracks/1":
            body = {**item, "appearances": []}
        elif path == "/api/crates":
            body = {"items": [], "total": 0}
        elif path == "/api/status":
            body = {"next_steps": [], "judge": {"enabled": False, "ready": False}}
        elif path == "/api/people":
            role = query["role"][0]
            body = {
                "items": [
                    {
                        "person_id": 1,
                        "name": "Both",
                        "role": role,
                        "preference": data["prefs"][role],
                        "liked_tracks": 2,
                        "owned_tracks": 3,
                        "tracklists": 4,
                    }
                ],
                "total": 1,
                "limit": 30,
                "offset": 0,
            }
        elif path == "/api/prefs":
            if method == "PUT":
                change = json.loads(request.request.post_data)
                data["prefs"][change["role"]] = change["preference"]
            elif method == "DELETE":
                data["prefs"][query["role"][0]] = None
            body = [
                {"name": "Both", "role": role, "preference": pref}
                for role, pref in data["prefs"].items()
                if pref
            ]
        elif path == "/api/tracklists/fetch":
            body = {
                "sources": {
                    "test": {
                        "label": "Test source",
                        "stop_after": 1,
                        "selection": {"method": "judged", "population": 1},
                        "plan": [
                            {
                                "name": "Both",
                                "preference": data["prefs"]["dj"],
                                "tracklists": 4,
                                "good_finds": 2,
                                "pool": "yield",
                            }
                        ],
                    }
                }
            }
        elif path == "/api/settings":
            if method == "PATCH":
                change = json.loads(request.request.post_data)
                if change.get("queue_size") == 11:
                    status, body = 422, {"detail": "Choose at least twelve for this fixture"}
                else:
                    data["settings"].update(change)
                    body = data["settings"]
            elif data["hold_settings"]:
                data["held"].append(request)
                return
            else:
                body = data["settings"]
        elif path == "/api/traits":
            body = []
        elif path == "/api/integrations":
            body = [
                {
                    "name": "tidal",
                    "label": "Tidal",
                    "enabled": True,
                    "capabilities": ["login"],
                    "hints": [],
                }
            ]
        elif path == "/api/runs":
            if method == "POST":
                change = json.loads(request.request.post_data)
                body = {
                    "id": len(data["runs"]) + 1,
                    "kind": change["kind"],
                    "status": "done",
                    "started_at": "2026-10-16",
                    "events": [],
                }
                if change["kind"] == "integrations-login":
                    body["status"] = "running"
                    body["events"] = [
                        {
                            "event": "login",
                            "message": "Open https://login.example/device (code ABCD)",
                        }
                    ]
                data["runs"].append(body)
            else:
                body = data["runs"]
        elif path.startswith("/api/runs/"):
            body = data["runs"][int(path.rsplit("/", 1)[-1]) - 1]
        else:
            raise AssertionError(f"Unexpected request: {method} {path}")
        request.fulfill(status=status, json=body)

    page.route("**/*", route)
    page.goto("http://crate.test/#token=fixture-only")
    expect(page.locator("#detail h2")).to_have_text("Discovery")
    return data


def test_activity_confirms_playlist_and_displays_device_login(app_page):
    data = mock_app(app_page)
    app_page.get_by_role("button", name="Dig activity", exact=True).click()
    app_page.once("dialog", lambda dialog: dialog.dismiss())
    app_page.get_by_role("button", name="Update review playlist", exact=True).click()
    assert data["runs"] == []
    app_page.once("dialog", lambda dialog: dialog.accept())
    app_page.get_by_role("button", name="Update review playlist", exact=True).click()
    expect(app_page.locator("#run")).to_contain_text("complete")
    assert data["runs"][0]["kind"] == "playlist-sync"
    app_page.locator("#activity-connections").click()
    app_page.get_by_role("button", name="Connect Tidal").click()
    expect(app_page.locator("#run")).to_contain_text("ABCD")
    expect(app_page.get_by_role("link", name="Open account connection")).to_have_attribute(
        "href", "https://login.example/device"
    )
    data["runs"][-1]["status"] = "done"
    expect(app_page.locator("#run")).to_contain_text("Connect account complete")
    expect(app_page.locator("#run")).not_to_contain_text("ABCD")
    expect(app_page.get_by_role("link", name="Open account connection")).to_have_count(0)


def test_people_preferences_are_independent_and_normal_refreshes_plan(app_page):
    data = mock_app(app_page)
    app_page.get_by_role("button", name="People", exact=True).click()
    app_page.get_by_label("Both: DJ preference", exact=True).select_option("favourite")
    expect(app_page.get_by_label("Both: DJ preference", exact=True)).to_be_enabled()
    app_page.get_by_role("combobox", name="Role", exact=True).select_option("producer")
    expect(app_page.get_by_label("Both: producer preference", exact=True)).to_have_value("less")
    assert data["prefs"] == {"dj": "favourite", "producer": "less"}
    app_page.get_by_role("button", name="Plan next dig", exact=True).click()
    expect(app_page.locator("#workspace")).to_contain_text("One of your favourites")
    app_page.get_by_role("button", name="Back to people", exact=True).click()
    app_page.get_by_role("combobox", name="Role", exact=True).select_option("dj")
    app_page.get_by_label("Both: DJ preference", exact=True).select_option("")
    expect(app_page.get_by_label("Both: DJ preference", exact=True)).to_be_enabled()
    app_page.get_by_role("button", name="Plan next dig", exact=True).click()
    expect(app_page.locator("#workspace")).not_to_contain_text("One of your favourites")
    assert data["prefs"] == {"dj": None, "producer": "less"}
    assert sum(path == "/api/tracklists/fetch" for _, path, _ in data["calls"]) == 2


def test_tuning_preserves_custom_values_and_reconciles_validation_error(app_page):
    data = mock_app(app_page)
    app_page.get_by_role("button", name="Taste & settings", exact=True).click()
    expect(app_page.get_by_role("combobox", name="Tracks per queue", exact=True)).to_have_value(
        "custom"
    )
    form = app_page.locator("#workspace form").filter(
        has=app_page.get_by_role("button", name="Save tracks per queue", exact=True)
    )
    expect(form.get_by_label("Custom value", exact=True)).to_have_value("37")
    app_page.get_by_label("Your notes", exact=True).fill("More percussion")
    app_page.get_by_role("button", name="Save your notes", exact=True).click()
    expect(app_page.locator("#toast span")).to_contain_text("saved")
    assert data["settings"]["queue_size"] == 37
    assert data["settings"]["exploration_share"] == 0.17
    form.get_by_label("Custom value", exact=True).fill("11")
    form.get_by_role("button", name="Save tracks per queue", exact=True).click()
    expect(form.get_by_role("status")).to_contain_text("Choose at least twelve")
    expect(form.get_by_label("Custom value", exact=True)).to_have_value("37")


def test_late_tuning_response_does_not_replace_people_view(app_page):
    data = mock_app(app_page)
    data["hold_settings"] = True
    app_page.get_by_role("button", name="Taste & settings", exact=True).click()
    expect(app_page.locator("#workspace")).to_contain_text("Loading your tuning")
    app_page.get_by_role("button", name="People", exact=True).click()
    expect(app_page.get_by_label("Both: DJ preference", exact=True)).to_be_visible()
    assert data["held"]
    for request in data["held"]:
        request.fulfill(json=data["settings"])
    expect(app_page.locator("#heading")).to_have_text("People")
    expect(app_page.get_by_label("Both: DJ preference", exact=True)).to_be_visible()
    expect(app_page.get_by_role("button", name="Save your notes", exact=True)).to_have_count(0)


def test_search_guidance_saves_one_field_without_changing_track_taste_or_starting_run(app_page):
    data = mock_app(app_page)
    app_page.locator('[data-view="tuning"]').first.click()
    expect(app_page.get_by_label("Search guidance", exact=True)).to_have_value("")
    app_page.get_by_label("Search guidance", exact=True).fill("Percussion-led club sets")
    app_page.get_by_role("button", name="Save search guidance", exact=True).click()
    expect(app_page.locator("#toast span")).to_contain_text("saved")
    assert data["settings"]["search_target_notes"] == "Percussion-led club sets"
    assert data["settings"]["notes"] == "Rolling tracks"
    writes = [(path, json.loads(body)) for method, path, body in data["calls"] if method == "PATCH"]
    assert writes == [("/api/settings", {"search_target_notes": "Percussion-led club sets"})]
    assert not any(method == "POST" for method, _, _ in data["calls"])


def test_people_dig_and_add_tracklist_submit_explicit_run_params(app_page):
    data = mock_app(app_page)
    app_page.get_by_role("button", name="People", exact=True).click()
    app_page.get_by_role("button", name="Plan a dig with Both", exact=True).click()
    app_page.get_by_role("button", name="Start dig", exact=True).click()
    expect(app_page.locator("#run")).to_contain_text("Dig complete")
    app_page.get_by_role("button", name="People", exact=True).click()
    app_page.get_by_text("Add a tracklist", exact=True).click()
    app_page.get_by_role("textbox", name="Tracks", exact=True).fill("Producer - New track")
    app_page.get_by_label("Title for pasted tracks (optional)").fill("Both @ Home")
    app_page.get_by_role("button", name="Add tracklist", exact=True).click()
    expect(app_page.locator("#workspace")).to_contain_text("Tracklist added")
    runs = [
        json.loads(body)
        for method, path, body in data["calls"]
        if method == "POST" and path == "/api/runs"
    ]
    assert runs == [
        {"kind": "sync", "params": {"artists": ["Both"], "source": "test"}},
        {
            "kind": "tracklists-add",
            "params": {"text": "Producer - New track", "title": "Both @ Home"},
        },
    ]


def test_old_track_detail_does_not_replace_refreshed_context(app_page):
    mock_app(app_page)
    held = []
    requests = 0

    def detail(route):
        nonlocal requests
        requests += 1
        if requests == 1:
            held.append(route)
        else:
            route.fulfill(json={"facts": {"genres": ["Fresh context"]}, "appearances": []})

    app_page.route("**/api/tracks/1", detail)
    app_page.locator("#refresh").click()
    expect(app_page.locator("#detail")).to_contain_text("Loading track details")
    app_page.locator("#refresh").click()
    expect(app_page.locator("#detail")).to_contain_text("Fresh context")
    assert len(held) == 1
    held[0].fulfill(json={"facts": {"genres": ["Stale context"]}, "appearances": []})
    # Let the response handler run before checking it did not overwrite the newer detail.
    app_page.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )
    expect(app_page.locator("#detail")).to_contain_text("Fresh context")
    expect(app_page.locator("#detail")).not_to_contain_text("Stale context")


@pytest.mark.parametrize("width", [1136, 390])
def test_secondary_navigation_and_layout(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 844})
    data = mock_app(app_page)
    if width == 390:
        nav = app_page.locator(".sidebar nav").bounding_box()
        status = app_page.locator("#sync-status").bounding_box()
        assert status["x"] >= nav["x"] + nav["width"]
        assert status["y"] + status["height"] <= 844
    app_page.get_by_role("button", name="People", exact=True).click()
    app_page.get_by_role("button", name="Plan next dig").click()
    app_page.get_by_role("button", name="Back to people", exact=True).click()
    expect(app_page.get_by_role("button", name="Both", exact=True)).to_be_visible()
    app_page.get_by_label("Name", exact=True).fill("Nobody")
    app_page.get_by_role("button", name="Clear filters", exact=True).click()
    expect(app_page.get_by_label("Name", exact=True)).to_have_value("")
    app_page.get_by_role("button", name="Digs", exact=True).click()
    expect(app_page.get_by_text("0 saved results", exact=True)).to_be_visible()
    expect(app_page.get_by_role("button", name="Previous", exact=True)).to_have_count(0)
    app_page.locator(".crate-builder > summary").click()
    expect(app_page.get_by_label("Name (optional)", exact=True)).to_be_visible()
    app_page.get_by_role("button", name="Taste & settings", exact=True).click()
    app_page.get_by_role("link", name="Your taste", exact=True).click()
    expect(app_page.locator("#taste-notes")).to_be_focused()
    expect(app_page.locator("#workspace")).to_be_visible()
    app_page.get_by_role("button", name="Dig activity", exact=True).click()
    expect(app_page.get_by_role("heading", name="Recent activity", exact=True)).to_be_visible()
    app_page.locator("#activity-connections").click()
    expect(app_page.get_by_role("heading", name="Connections", exact=True)).to_be_visible()
    expect(app_page.get_by_role("button", name="Connect Tidal")).to_be_visible()
    assert app_page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert not any(method != "GET" for method, _, _ in data["calls"])


@pytest.mark.parametrize("width", [1440, 390])
def test_new_dig_edits_exact_order_without_changing_preferences(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 900})
    data = mock_app(app_page)
    app_page.get_by_role("button", name="New dig", exact=True).click()
    expect(app_page.locator(".dig-list strong")).to_have_text(["Both"])
    assert not any(method != "GET" for method, _, _ in data["calls"])
    app_page.get_by_label("Add a person", exact=True).fill("New Person")
    app_page.get_by_role("button", name="Add this name", exact=True).click()
    app_page.get_by_role("button", name="Move New Person up", exact=True).click()
    expect(app_page.locator(".dig-list strong")).to_have_text(["New Person", "Both"])
    app_page.get_by_role("button", name="Remove Both from this dig", exact=True).click()
    app_page.get_by_label("Add a person", exact=True).fill("Both")
    app_page.get_by_role("button", name="Find people", exact=True).click()
    app_page.get_by_role("button", name="Add Both to this dig", exact=True).click()
    expect(app_page.locator(".dig-list strong")).to_have_text(["New Person", "Both"])
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    app_page.get_by_role("button", name="Start dig", exact=True).click()
    expect(app_page.locator("#run")).to_contain_text("Dig complete")
    writes = [(path, json.loads(body)) for method, path, body in data["calls"] if method != "GET"]
    assert writes == [
        (
            "/api/runs",
            {"kind": "sync", "params": {"artists": ["New Person", "Both"], "source": "test"}},
        )
    ]
    assert data["prefs"] == {"dj": None, "producer": "less"}


def test_empty_dig_cannot_start_an_automatic_search(app_page):
    data = mock_app(app_page)
    app_page.get_by_role("button", name="New dig", exact=True).click()
    app_page.get_by_role("button", name="Remove Both from this dig", exact=True).click()
    expect(app_page.get_by_role("button", name="Start dig", exact=True)).to_be_disabled()
    assert not any(method != "GET" for method, _, _ in data["calls"])


@pytest.mark.parametrize("width", [1440, 390])
def test_suggestions_assess_before_editing_and_keep_waiting_people_visible(app_page, width):
    app_page.set_viewport_size({"width": width, "height": 900})
    data = mock_app(app_page)
    source = {
        "label": "Test source",
        "can_search_people": True,
        "stop_after": 10,
        "selection": {"method": "deterministic", "population": 100, "cache_coverage": 0},
        "plan": [{"name": "Weak fallback", "collection": 20}],
        "waiting": [{"name": "Collection favourite", "waiting_until": "2099-01-01T00:00:00Z"}],
    }
    app_page.route(
        "**/api/tracklists/fetch?*", lambda route: route.fulfill(json={"sources": {"test": source}})
    )
    writes = []

    def submit(route):
        if route.request.method != "POST":
            route.fallback()
            return
        body = json.loads(route.request.post_data)
        writes.append(body)
        prepared = {
            **source,
            "selection": {"method": "judged", "population": 100, "cache_coverage": 100},
            "plan": [{"name": "Good match", "pool": "judged", "position": 1}],
        }
        route.fulfill(
            json={
                "id": 1,
                "kind": "sync",
                "status": "done",
                "params": body["params"],
                "result": {"prepared": True, "tracklists": {"sources": {"test": prepared}}},
            }
        )

    app_page.route("**/api/runs", submit)
    app_page.get_by_role("button", name="New dig", exact=True).click()
    expect(app_page.locator(".dig-list strong")).to_have_count(0)
    expect(app_page.get_by_role("button", name="Start dig", exact=True)).to_be_disabled()
    assert writes == []
    expect(app_page.locator(".dig-waiting")).to_have_attribute("open", "")
    app_page.get_by_role("button", name="Add Collection favourite despite recent search").click()
    app_page.get_by_role("button", name="Suggest people", exact=True).click()
    expect(app_page.locator(".dig-list strong")).to_have_text(
        ["Collection favourite", "Good match"]
    )
    expect(app_page.locator("#workspace")).not_to_contain_text("Weak fallback")
    expect(app_page.locator("#run")).to_contain_text("Suggestions complete")
    assert writes == [{"kind": "sync", "params": {"prepare_only": True, "source": "test"}}]
    assert data["prefs"] == {"dj": None, "producer": "less"}
    assert app_page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    app_page.get_by_role("button", name="Move Good match up").click()
    app_page.get_by_role("button", name="Start dig", exact=True).click()
    assert writes[-1] == {
        "kind": "sync",
        "params": {"artists": ["Good match", "Collection favourite"], "source": "test"},
    }


@pytest.mark.parametrize("outcome", ["failed", "fallback", "blocked"])
def test_unsuccessful_suggestions_never_promote_fallback_or_erase_manual_names(app_page, outcome):
    mock_app(app_page)
    source = {
        "label": "Test",
        "stop_after": 10,
        "plan": [{"name": "Fallback"}],
        "selection": {
            "method": "deterministic",
            "fallback_reason": "Judge unavailable; using collection support and recorded finds.",
        },
    }
    app_page.route(
        "**/api/tracklists/fetch?*", lambda route: route.fulfill(json={"sources": {"test": source}})
    )

    def submit(route):
        if route.request.method != "POST":
            route.fallback()
            return
        details = {
            **source,
            "blocked_until": "2099-01-01T00:00:00Z" if outcome == "blocked" else None,
        }
        route.fulfill(
            json={
                "id": 2,
                "kind": "sync",
                "status": "failed" if outcome == "failed" else "done",
                "result": {}
                if outcome == "failed"
                else {"tracklists": {"sources": {"test": details}}},
            }
        )

    app_page.route("**/api/runs", submit)
    app_page.get_by_role("button", name="New dig", exact=True).click()
    app_page.get_by_label("Add a person").fill("My choice")
    app_page.get_by_role("button", name="Add this name").click()
    app_page.get_by_role("button", name="Suggest people", exact=True).click()
    expect(app_page.locator(".dig-list strong")).to_have_text(["My choice"])
    expect(app_page.get_by_label("Add a person")).to_be_enabled()
    if outcome == "blocked":
        expect(app_page.get_by_role("button", name="Start dig", exact=True)).to_be_disabled()
    else:
        expect(app_page.get_by_role("button", name="Start dig", exact=True)).to_be_enabled()
