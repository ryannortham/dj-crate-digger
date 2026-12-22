"""Shared track filters through the real API on desktop and phone."""

from playwright.sync_api import expect
from test_web_roundtrip import library_page as library_page
from web_helpers import resize_and_settle


def test_track_filters_match_roles_preserve_playback_and_scope_status_to_reviewed(library_page):
    page, services = library_page
    resize_and_settle(page, 1440, 950)
    search = page.get_by_role("combobox", name="Search tracks", exact=True)
    rows = page.locator(".track-row")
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
    value = "a very long track search phrase " * 5
    search.fill(value)
    page.get_by_role("option", name=f"Contains “{value.strip()}”", exact=True).click()
    label = f"Contains: {value.strip()}"
    chip = page.get_by_role("button", name=f"Remove {label} filter", exact=True)
    expect(chip).to_be_visible()
    assert chip.bounding_box()["height"] < 32
    chip.hover()
    expect(page.get_by_role("tooltip")).to_have_text(label)
    chip.press("Escape")
    resize_and_settle(page, 390, 950)
    expect(page.locator(".mobile-body")).to_be_visible()
    expect(search).to_have_value(value.strip())
    page.get_by_role("button", name="Clear search", exact=True).click()
    expect(chip).to_have_count(0)
    # The breakpoint replaces the search input. Wait for the desktop list before typing.
    resize_and_settle(page, 1440, 950)
    expect(page.locator(".mobile-body")).to_have_count(0)
    expect(rows).to_have_count(2)
    search.fill("Beta")
    expect(search).to_have_value("Beta")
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
    expect(search).to_be_enabled()
    expect(page.get_by_role("button", name="Toggle track filters", exact=True)).to_be_enabled()
    page.get_by_role("button", name="Remove Contains: second filter", exact=True).click()
    resize_and_settle(page, 390, 950)
    page.reload()
    expect(page.get_by_role("button", name="Remove Alpha filter", exact=True)).to_be_visible()
    expect(rows).to_have_count(1)
    expect(page.get_by_text("1 track", exact=True)).to_be_visible()
    toggle = page.get_by_role("button", name="Toggle track filters", exact=True)
    toggle.click()
    expect(toggle).to_have_text("1")
    expect(rows).to_have_count(1)
    search.press_sequentially("Second")
    expect(search).to_have_value("Second")
    search.press("Enter")
    expect(search).to_have_value("Second")
    page.get_by_role("button", name="Clear other filters").click()
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Second")
    resize_and_settle(page, 1024, 768)
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("Second")
    expect(search).to_have_value("")
    expect(page.get_by_role("button", name="Remove Contains: Second filter")).to_be_visible()
    expect(page.locator(".track-row .last-seen")).to_be_visible()
    expect(page.locator(".track-row .track-genre")).to_be_visible()
    resize_and_settle(page, 390, 950)
    expect(search).to_have_value("Second")
    page.get_by_role("button", name="Clear search", exact=True).click()
    expect(rows).to_have_count(2)
    search.fill("Alpha")
    suggestion = page.get_by_role("option", name="Alpha", exact=True)
    expect(suggestion).to_be_visible()
    tabs = page.get_by_role("tablist", name="Listening").bounding_box()
    assert tabs["y"] + tabs["height"] <= search.bounding_box()["y"]
    assert (
        suggestion.bounding_box()["y"] + suggestion.bounding_box()["height"]
        <= rows.first.bounding_box()["y"]
    )
    rows.first.locator(".row-details").click()
    expect(page.get_by_role("main", name="Track details")).to_be_visible()
    page.go_back()
    expect(rows.first).to_be_visible()
    search.focus()
    suggestion.click()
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
        page.get_by_role("option", name="Passed", exact=True).locator(".lucide-hand")
    ).to_be_visible()
    expect(
        page.get_by_role("option", name="Disliked", exact=True).locator(".lucide-thumbs-down")
    ).to_be_visible()
    page.get_by_role("option", name="Liked", exact=True).click()
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("First")
    page.get_by_role("button", name="Filter review", exact=True).click()
    page.get_by_role("option", name="Passed", exact=True).click()
    expect(rows).to_have_count(2)
    expect(
        page.get_by_role("button", name="Remove Passed filter", exact=True).locator(".lucide-hand")
    ).to_be_visible()
    assert page.evaluate("document.querySelector('audio') === window.filterAudio")
    page.get_by_role("tab", name="New", exact=True).click()
    expect(page.get_by_role("button", name="Filter review")).to_have_count(0)
    expect(page.get_by_role("button", name="Remove Alpha filter", exact=True)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
