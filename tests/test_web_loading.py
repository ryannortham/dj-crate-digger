"""Loading layouts use the same responsive structure as their completed panels."""

import pytest
from playwright.sync_api import expect
from test_web_people_tuning import mock_app


@pytest.mark.parametrize("width", [2135, 1280, 390])
@pytest.mark.parametrize(
    "panel", ["discovery", "connections", "names", "activity", "dig", "history"]
)
def test_panel_loading_preserves_responsive_layout(browser_page, width, panel):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    data = mock_app(page)
    data["runs"].append({"id": 1, "kind": "sync", "status": "done", "started_at": "2026-10-28"})
    endpoints = {
        "discovery": "**/api/settings",
        "connections": "**/api/integrations",
        "names": "**/api/names",
        "activity": "**/api/runs",
        "dig": "**/api/digs**",
        "history": "**/api/people/history?*",
    }
    selectors = {
        "discovery": ".discovery-settings .setting-choices",
        "connections": ".connection-group",
        "names": ".name-section",
        "activity": ".activity-day",
        "dig": ".dig-selectors",
        "history": ".dig-history-list",
    }
    labels = {
        "discovery": "Loading settings…",
        "connections": "Loading connections…",
        "names": "Loading artists…",
        "activity": "Loading activity…",
        "dig": "Loading your next dig…",
        "history": "Loading dig history…",
    }
    held = []

    def hold(route):
        held.append(route)

    page.route(endpoints[panel], hold)
    view = "dig&tab=history" if panel == "history" else panel
    with page.expect_request(endpoints[panel]):
        page.goto(f"http://crate.test/?view={view}")
    loading = page.get_by_role("status", name=labels[panel], exact=True)
    expect(loading).to_be_visible()
    expect(loading.locator('[data-slot="skeleton"]').first).to_be_visible()
    expect(loading.get_by_role("button")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert loading.locator('[data-slot="skeleton"]').evaluate_all(
        "els => els.every(el => parseFloat(getComputedStyle(el).animationDuration) < 0.001)"
    )
    structure = loading.locator(selectors[panel]).first
    before = structure.bounding_box()
    columns = structure.evaluate("el => getComputedStyle(el).gridTemplateColumns")
    assert held
    page.unroute(endpoints[panel], hold)
    for route in held:
        if panel == "names":
            route.fulfill(json={"items": [], "people": []})
        elif panel == "connections":
            route.fulfill(
                json=[
                    {
                        "kind": kind,
                        "name": kind,
                        "label": kind.title(),
                        "enabled": False,
                        "fields": [],
                        "capabilities": [],
                        "hints": [],
                    }
                    for kind in ("collection", "judge", "source", "provider")
                ]
            )
        elif panel == "history":
            route.fulfill(
                json={
                    "items": [
                        {
                            "name": "Both",
                            "person_id": 1,
                            "sets": [],
                            "recommendations": [],
                            "completed_at": "2026-10-28",
                        }
                    ],
                    "total": 1,
                }
            )
        else:
            route.fallback()
    expect(loading).to_have_count(0)
    loaded = page.locator(selectors[panel]).first
    expect(loaded).to_be_visible()
    after = loaded.bounding_box()
    assert abs(before["x"] - after["x"]) < 1
    assert abs(before["width"] - after["width"]) < 1
    assert loaded.evaluate("el => getComputedStyle(el).gridTemplateColumns") == columns
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [2135, 1280, 390])
@pytest.mark.parametrize("view", ["queue", "reviewed"])
def test_track_loading_columns_and_player_identity_match_loaded_content(browser_page, width, view):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    mock_app(page)
    endpoint = "**/api/queue?*" if view == "queue" else "**/api/tracks/reviewed?*"
    held = []
    page.route(endpoint, lambda route: held.append(route))
    with page.expect_request(endpoint):
        page.goto(f"http://crate.test/?view={view}")
    loading = page.get_by_role("status", name="Preparing your tracks", exact=True)
    expect(loading).to_be_visible()
    row = loading.locator(".track-row-skeleton").first
    columns = row.evaluate("el => getComputedStyle(el).gridTemplateColumns")
    row_height = row.bounding_box()["height"]
    identity_x = row.locator(".track-select-skeleton").bounding_box()["x"]
    player_x = page.locator(".player .playing").bounding_box()["x"]
    player_height = page.locator(".player").bounding_box()["height"]
    heading = loading.locator(".list-heading").bounding_box()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.unroute(endpoint)
    for route in held:
        route.fulfill(
            json={
                "items": [
                    {
                        "track_id": 1,
                        "artist": "Both",
                        "title": "Discovery",
                        "facts": {},
                        "links": [],
                    }
                ],
                "total": 1,
            }
        )
    expect(loading).to_have_count(0)
    expect(page.locator("#playing strong")).to_have_text("Discovery")
    loaded = page.locator(".track-row").first
    assert loaded.evaluate("el => getComputedStyle(el).gridTemplateColumns") == columns
    assert abs(loaded.bounding_box()["height"] - row_height) < 1
    assert abs(loaded.locator(".track-select").bounding_box()["x"] - identity_x) < 1
    assert abs(page.locator(".player .playing").bounding_box()["x"] - player_x) < 1
    assert abs(page.locator(".player").bounding_box()["height"] - player_height) < 1
    loaded_heading = page.locator(".list-heading").bounding_box()
    if heading is None:
        assert loaded_heading is None
    else:
        assert abs(loaded_heading["height"] - heading["height"]) < 1
