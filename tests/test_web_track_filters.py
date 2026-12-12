"""Shared track filters through the real API on desktop and phone."""

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_roundtrip import library_page as library_page


@pytest.mark.parametrize("width", [390, 1440])
def test_track_filters_match_roles_preserve_playback_and_scope_status_to_reviewed(
    library_page, width
):
    page, services = library_page
    page.set_viewport_size({"width": width, "height": 950})
    search = page.get_by_role("combobox", name="Search tracks", exact=True)
    rows = page.locator(".track-row")
    page.evaluate("window.filterAudio = document.querySelector('audio')")
    search.fill("Beta")
    expect(rows).to_have_count(2)
    expect(page.get_by_role("option", name="Beta", exact=True).locator(".portrait")).to_be_visible()
    page.get_by_role("option", name="Beta", exact=True).click()
    expect(
        page.get_by_role("button", name="Remove Beta filter", exact=True).locator(".portrait")
    ).to_be_visible()
    expect(rows).to_have_count(2)  # Producer of First and selector of Second.
    expect(page.get_by_role("button", name="Filter review")).to_have_count(0)
    page.get_by_role("button", name="Remove Beta filter", exact=True).click()
    page.get_by_role("button", name="Filter artists", exact=True).click()
    picker = page.locator('[data-slot="popover-content"][aria-label="Artist filter"]')
    picker.get_by_role("combobox", name="Search artist filters", exact=True).fill("Beta")
    expect(
        picker.get_by_role("option", name="Beta", exact=True).locator(".portrait")
    ).to_be_visible()
    expect(picker.get_by_role("option", name="Contains “Beta”", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(picker).to_have_count(0)
    expect(page.get_by_role("button", name="Filter artists", exact=True)).to_be_focused()
    search.fill("Alpha")
    page.get_by_role("option", name="Alpha", exact=True).click()
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("First")
    search.fill("second")
    page.get_by_role("option", name="Contains “second”", exact=True).click()
    expect(page.get_by_text("No tracks match your search.", exact=True)).to_be_visible()
    page.get_by_role("button", name="Remove Contains: second filter", exact=True).click()
    page.reload()
    expect(page.get_by_role("button", name="Remove Alpha filter", exact=True)).to_be_visible()
    expect(rows).to_have_count(1)
    page.get_by_role("button", name="Toggle track filters", exact=True).click()
    expect(rows).to_have_count(2)
    page.get_by_role("button", name="Toggle track filters", exact=True).click()
    expect(rows).to_have_count(1)
    page.evaluate("window.filterAudio = document.querySelector('audio')")
    with services.db.read() as conn:
        ids = {row["title"]: row["id"] for row in conn.execute("SELECT id,title FROM tracks")}
    services.tracks_review(ids["First"], "up")
    services.tracks_review(ids["Second"], "dismiss")
    page.get_by_role("tab", name="Reviewed", exact=True).click()
    expect(rows).to_have_count(2)
    page.get_by_role("button", name="Toggle track filters", exact=True).click()
    page.get_by_role("button", name="Filter review", exact=True).click()
    expect(
        page.get_by_role("option", name="Liked", exact=True).locator(".lucide-thumbs-up")
    ).to_be_visible()
    expect(
        page.get_by_role("option", name="Skipped", exact=True).locator(".lucide-skip-forward")
    ).to_be_visible()
    expect(
        page.get_by_role("option", name="Disliked", exact=True).locator(".lucide-thumbs-down")
    ).to_be_visible()
    page.get_by_role("option", name="Liked", exact=True).click()
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("First")
    page.get_by_role("button", name="Filter review", exact=True).click()
    page.get_by_role("option", name="Skipped", exact=True).click()
    expect(rows).to_have_count(2)
    expect(
        page.get_by_role("button", name="Remove Skipped filter", exact=True).locator(
            ".lucide-skip-forward"
        )
    ).to_be_visible()
    assert page.evaluate("document.querySelector('audio') === window.filterAudio")
    page.get_by_role("tab", name="New", exact=True).click()
    expect(page.get_by_role("button", name="Filter review")).to_have_count(0)
    expect(page.get_by_role("button", name="Remove Alpha filter", exact=True)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize(
    ("view", "label", "toggle"),
    [
        ("queue", "Search tracks", "Toggle track filters"),
        ("reviewed", "Search tracks", "Toggle track filters"),
        ("people", "Search artists", "Toggle artist filters"),
        ("activity", "Search activity", "Toggle activity filters"),
        ("dig", "Search history", "Toggle history filters"),
    ],
)
def test_empty_lists_disable_filter_controls(browser_page, width, view, label, toggle):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 950})
    open_app(page, queue={"items": [], "total": 0})
    page.route("**/api/runs", lambda route: route.fulfill(json=[]))
    page.goto(f"http://crate.test/?view={view}" + ("&tab=history" if view == "dig" else ""))
    expect(page.get_by_role("combobox", name=label, exact=True)).to_be_disabled()
    expect(page.get_by_role("button", name=toggle, exact=True)).to_be_disabled()


@pytest.mark.parametrize("width", [390, 1440])
def test_empty_filtered_tracks_remain_editable(library_page, width):
    page, _ = library_page
    page.set_viewport_size({"width": width, "height": 950})
    search = page.get_by_role("combobox", name="Search tracks", exact=True)
    search.fill("no-such-track")
    page.get_by_role("option", name="Contains “no-such-track”", exact=True).click()
    expect(page.get_by_text("No tracks match your search.", exact=True)).to_be_visible()
    expect(search).to_be_enabled()
    expect(page.get_by_role("button", name="Toggle track filters", exact=True)).to_be_enabled()
    page.get_by_role("button", name="Reset", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(2)


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize(
    ("view", "label", "toggle", "pattern"),
    [
        ("queue", "Search tracks", "Toggle track filters", "**/api/queue?*"),
        ("reviewed", "Search tracks", "Toggle track filters", "**/api/tracks/reviewed?*"),
        ("people", "Search artists", "Toggle artist filters", "**/api/people?*"),
        ("activity", "Search activity", "Toggle activity filters", "**/api/runs"),
        ("dig", "Search history", "Toggle history filters", "**/api/people/history?*"),
    ],
)
def test_loading_lists_disable_controls_until_response(
    browser_page, width, view, label, toggle, pattern
):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 950})
    open_app(page)
    held = []
    page.route(pattern, lambda route: held.append(route))
    with page.expect_request(pattern):
        page.goto(f"http://crate.test/?view={view}" + ("&tab=history" if view == "dig" else ""))
    search = page.get_by_role("combobox", name=label, exact=True)
    trigger = page.get_by_role("button", name=toggle, exact=True)
    expect(search).to_be_disabled()
    expect(trigger).to_be_disabled()
    assert held
    track = {"track_id": 1, "artist": "Producer", "title": "Discovery", "facts": {}, "links": []}
    person = {
        "person_id": 1,
        "name": "Selector",
        "sets": [],
        "recommendations": [],
        "completed_at": "2026-11-05",
    }
    payload = (
        [{"id": 1, "kind": "sync", "status": "done", "started_at": "2026-11-05T00:00:00Z"}]
        if view == "activity"
        else {"items": [person if view in ("people", "dig") else track], "total": 1}
    )
    page.unroute(pattern)
    for route in held:
        route.fulfill(json=payload)
    expect(search).to_be_enabled()
    expect(trigger).to_be_enabled()


@pytest.mark.parametrize("width", [390, 1440])
def test_background_list_refresh_keeps_filter_controls_enabled(library_page, width):
    page, _ = library_page
    page.set_viewport_size({"width": width, "height": 950})
    expect(page.locator(".track-row")).to_have_count(2)
    held = []
    page.route("**/api/queue?*", lambda route: held.append(route))
    with page.expect_request("**/api/queue?*"):
        page.evaluate("""() => {
            const now = Date.now();
            Date.now = () => now + 60_000;
            window.dispatchEvent(new Event('offline'));
            window.dispatchEvent(new Event('online'));
        }""")
    expect(page.get_by_role("combobox", name="Search tracks", exact=True)).to_be_enabled()
    expect(page.get_by_role("button", name="Toggle track filters", exact=True)).to_be_enabled()
    assert held
    page.unroute("**/api/queue?*")
    for route in held:
        route.fallback()
    expect(page.locator(".track-row")).to_have_count(2)


@pytest.mark.parametrize("width", [390, 1440])
def test_long_filter_chip_truncates_with_hover_text_and_remains_removable(library_page, width):
    page, _ = library_page
    page.set_viewport_size({"width": width, "height": 950})
    value = "a very long track search phrase " * 5
    search = page.get_by_role("combobox", name="Search tracks", exact=True)
    search.fill(value)
    page.get_by_role("option", name=f"Contains “{value.strip()}”", exact=True).click()
    label = f"Contains: {value.strip()}"
    chip = page.get_by_role("button", name=f"Remove {label} filter", exact=True)
    expect(chip).to_be_visible()
    assert chip.bounding_box()["height"] < 32
    chip.hover()
    expect(page.get_by_role("tooltip")).to_have_text(label)
    chip.press("Escape")
    chip.click()
    expect(chip).to_have_count(0)
