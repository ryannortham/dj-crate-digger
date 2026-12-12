"""Loading layouts use the same responsive structure as their completed panels."""

import pytest
from playwright.sync_api import expect
from test_web_people_tuning import filter_controls, mock_app


@pytest.mark.parametrize("width", [390, 1440])
def test_delayed_trust_settings_reserve_the_control_layout(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    mock_app(page)
    held = []
    page.route("**/api/affinities/1", lambda route: held.append(route))
    page.goto("http://crate.test/?view=people&person=1")
    loading = page.get_by_role("status", name="Loading trust settings…", exact=True)
    expect(loading.locator('[data-slot="skeleton"]')).to_have_count(8)
    before = loading.locator(".artist-affinities").bounding_box()
    held[0].fulfill(
        json={
            "person_id": 1,
            "name": "Both",
            "roles": {
                role: {"value": 0, "automatic": 0, "adjustment": 0}
                for role in ["producer", "selector"]
            },
        }
    )
    expect(page.get_by_role("button", name="Increase Producer affinity for Both")).to_be_visible()
    expect(loading).to_have_count(0)
    after = page.locator(".profile-controls .artist-affinities").bounding_box()
    assert abs(after["height"] - before["height"]) < 1
    assert abs(after["width"] - before["width"]) < 1


@pytest.mark.parametrize(
    ("width", "panel"),
    [
        (390, "discovery"),
        (1280, "discovery"),
        (390, "connections"),
        (1280, "connections"),
        (390, "activity"),
        (1280, "activity"),
        (390, "dig"),
        (2135, "dig"),
        (390, "history"),
        (2135, "history"),
    ],
)
def test_panel_loading_preserves_responsive_layout(browser_page, width, panel):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    data = mock_app(page)
    data["runs"].append({"id": 1, "kind": "sync", "status": "done", "started_at": "2026-10-28"})
    endpoints = {
        "discovery": "**/api/settings",
        "connections": "**/api/integrations",
        "activity": "**/api/runs",
        "dig": "**/api/digs**",
        "history": "**/api/people/history?*",
    }
    selectors = {
        "discovery": ".discovery-settings .setting-choices",
        "connections": "div.connection-section",
        "activity": ".activity-day",
        "dig": ".dig-selectors",
        "history": ".dig-history-list",
    }
    labels = {
        "discovery": "Loading settings…",
        "connections": "Loading connections…",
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
    filters = filter_controls(page, panel) if panel in {"activity", "history"} else ()
    structure = loading.locator(selectors[panel]).first
    before = structure.bounding_box()
    columns = structure.evaluate("el => getComputedStyle(el).gridTemplateColumns")
    assert held
    page.unroute(endpoints[panel], hold)
    for route in held:
        if panel == "connections":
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
    for control in filters:
        expect(control).to_be_enabled()
    loaded = page.locator(selectors[panel]).first
    expect(loaded).to_be_visible()
    after = loaded.bounding_box()
    assert abs(before["x"] - after["x"]) < 1
    assert abs(before["width"] - after["width"]) < 1
    assert loaded.evaluate("el => getComputedStyle(el).gridTemplateColumns") == columns
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize(
    ("width", "view", "playable"),
    [
        (390, "queue", True),
        (390, "reviewed", False),
        (1280, "queue", False),
        (1280, "reviewed", True),
        (2135, "queue", True),
        (2135, "reviewed", False),
    ],
)
def test_track_loading_columns_and_player_identity_match_loaded_content(
    browser_page, width, view, playable
):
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
    filters = filter_controls(page, "tracks")
    row = loading.locator(".track-row-skeleton").first
    columns = row.evaluate("el => getComputedStyle(el).gridTemplateColumns")
    row_height = row.bounding_box()["height"]
    identity_x = row.locator(".track-select-skeleton").bounding_box()["x"]
    identity = page.locator(".mini-text" if width == 390 else ".player .playing")
    player_x = identity.bounding_box()["x"]
    player_height = page.locator(".player").bounding_box()["height"]
    player_controls = {
        selector: page.locator(f".player {selector}").bounding_box()
        for selector in (
            ()
            if width == 390
            else (
                ".transport",
                ".playback-progress",
                ".volume-control",
                "#detail-actions",
                ".player-centre",
                ".playing",
            )
        )
    }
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
                        "links": [{"provider": "tidal", "url": "https://tidal.com/track/7"}]
                        if playable
                        else [],
                    }
                ],
                "total": 1,
            }
        )
    expect(loading).to_have_count(0)
    expect(page.locator("#playing strong")).to_have_text("Discovery")
    for control in filters:
        expect(control).to_be_enabled()
    loaded = page.locator(".track-row").first
    assert loaded.evaluate("el => getComputedStyle(el).gridTemplateColumns") == columns
    assert abs(loaded.bounding_box()["height"] - row_height) < 1
    assert abs(loaded.locator(".track-select").bounding_box()["x"] - identity_x) < 1
    assert abs(identity.bounding_box()["x"] - player_x) < 1
    assert abs(page.locator(".player").bounding_box()["height"] - player_height) < 1
    for selector, before in player_controls.items():
        if not playable and selector in {".transport", ".playback-progress"}:
            continue
        after = page.locator(f".player {selector}").bounding_box()
        for dimension in ("x", "y", "width", "height"):
            assert abs(before[dimension] - after[dimension]) < 1, (selector, dimension)
    loaded_heading = page.locator(".list-heading").bounding_box()
    if heading is None:
        assert loaded_heading is None
    else:
        assert abs(loaded_heading["height"] - heading["height"]) < 1
