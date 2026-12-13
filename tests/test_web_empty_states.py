"""Empty installations and recoverable read failures on desktop and phone."""

import os
from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_downloads import download_page as download_page
from test_web_onboarding import fresh_app as fresh_app
from web_helpers import PreparedDigDouble


def check_watermark(region, size=72):
    mark = region.locator("svg.empty-state-mark")
    expect(mark).to_have_count(1)
    expect(mark).to_be_visible()
    expect(mark).to_have_attribute("aria-hidden", "true")
    expect(mark).to_have_css("width", f"{size}px")
    expect(mark).to_have_css("height", f"{size}px")
    expect(mark).to_have_css("opacity", "0.18")


TRACK_FILTERS = ("Search tracks", "Toggle track filters")


def check_layout(page, name, filters):
    if name in {"deck", "no-source"} and page.viewport_size["width"] == 390:
        start = page.get_by_role("button", name="Start dig", exact=True)
        expect(start).to_be_in_viewport(ratio=1)
        expect(start).to_be_disabled()
    check_watermark(page.locator("main"))
    expect(page.locator("main .empty-state")).to_have_count(1)
    expect(page.locator("#inspector-panel, #resize-detail")).to_have_count(0)
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if filters:
        label, toggle = filters
        expect(page.get_by_role("combobox", name=label, exact=True)).to_be_disabled()
        expect(page.get_by_role("button", name=toggle, exact=True)).to_be_disabled()
    capture(page, name)


def check_surface(page, name, *, filters=None):
    check_layout(page, name, filters)
    # Resizing the same surface also catches a stale inspector or duplicate placeholder.
    original = page.viewport_size
    page.set_viewport_size({**original, "width": 390})
    check_layout(page, name, filters)
    page.set_viewport_size(original)


def capture(page, name):
    if os.environ.get("CRATE_DIGGER_SCREENSHOTS") == "1":
        folder = Path(__file__).resolve().parents[1] / ".local" / "visual-dev"
        folder.mkdir(parents=True, exist_ok=True)
        page.evaluate("document.fonts.ready")
        page.screenshot(
            path=folder / f"{name}-{page.viewport_size['width']}.png", animations="disabled"
        )


def test_fresh_library_empty_screens(fresh_app):
    page, _, calls = fresh_app
    page.set_viewport_size({"width": 1440, "height": 844})
    page.goto("http://crate.test/?view=queue")
    expect(page.get_by_role("heading", name="No new tracks")).to_be_visible()
    check_surface(page, "new", filters=TRACK_FILTERS)
    page.get_by_role("tab", name="Reviewed").click()
    expect(page.get_by_text("Tracks you review will appear here.")).to_be_visible()
    check_surface(page, "reviewed", filters=TRACK_FILTERS)
    page.get_by_role("button", name="Artists", exact=True).click()
    expect(page.get_by_text("Sync your collection to see your artists.")).to_be_visible()
    check_surface(page, "artists", filters=("Search artists", "Toggle artist filters"))
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Activity").click()
    expect(page.get_by_text("Your activity will appear here.")).to_be_visible()
    check_surface(page, "activity", filters=("Search activity", "Toggle activity filters"))
    assert not any(method == "POST" for method, _ in calls)


def test_empty_dig_surfaces(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 844})
    open_app(page, queue={"items": [], "total": 0})
    draft = PreparedDigDouble(page)
    draft.rows.clear()
    draft.target_count = 0
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.get_by_text("No sets available", exact=True)).to_be_visible()
    check_surface(page, "deck")
    page.get_by_role("tab", name="History").click()
    expect(page.get_by_text("Your completed digs will appear here.")).to_be_visible()
    expect(page.get_by_role("button", name="Start dig")).to_have_count(0)
    check_surface(page, "history", filters=("Search history", "Toggle history filters"))
    page.route(
        "**/api/digs**", lambda r: r.fulfill(json=draft.snapshot() | {"sources": [], "source": ""})
    )
    page.goto("http://crate.test/?view=dig")
    expect(page.get_by_role("heading", name="No tracklist sources")).to_be_visible()
    check_surface(page, "no-source")


def test_failed_queue_retries_without_leaking_provider_details(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 844})
    open_app(page)
    page.route(
        "**/api/queue?*",
        lambda r: r.fulfill(
            status=502, json={"detail": "RuntimeError: /var/tmp/local.sqlite [SQL: SELECT 1]"}
        ),
        times=1,
    )
    page.reload()
    retry = page.get_by_role("button", name="Retry", exact=True)
    expect(retry).to_be_visible()
    check_watermark(page.locator("main"))
    expect(page.get_by_text("No new tracks")).to_have_count(0)
    expect(page.locator("body")).not_to_contain_text("local.sqlite")
    expect(page.locator('[data-slot="toast"]')).to_have_count(0)
    page.set_viewport_size({"width": 390, "height": 844})
    expect(retry).to_be_visible()
    check_watermark(page.locator("main"))
    expect(page.locator("body")).not_to_contain_text("local.sqlite")
    retry.click()
    expect(page.locator(".track-row")).to_have_count(1)
    expect(retry).to_have_count(0)
    page.set_viewport_size({"width": 1440, "height": 844})
    expect(page.locator("#inspector #detail-heading")).to_be_visible()


def test_empty_downloads_and_connection_recovery(download_page):
    page, _, _ = download_page
    page.set_viewport_size({"width": 1440, "height": 844})
    data = {"items": [], "total": 0}
    page.route("**/api/downloads?*", lambda route: route.fulfill(json=data))
    page.goto("http://crate.test/?view=downloads")
    expect(page.get_by_text("Tracks you like will appear here.")).to_be_visible()
    expect(page.locator(".downloads-list .empty-state")).to_be_visible()
    check_surface(page, "downloads", filters=TRACK_FILTERS)
    page.get_by_role("tab", name="History", exact=True).click()
    expect(page.get_by_text("Your download history will appear here.")).to_be_visible()
    expect(page.locator(".downloads-list .empty-state")).to_be_visible()
    check_surface(page, "download-history", filters=TRACK_FILTERS)
    data["unavailable"] = "RuntimeError: /var/tmp/local.sqlite"
    page.goto("http://crate.test/?view=downloads")
    expect(page.get_by_role("button", name="Connection settings")).to_be_visible()
    expect(page.locator("body")).not_to_contain_text("local.sqlite")


def test_directory_and_activity_recover_in_place(fresh_app):
    page, _, _ = fresh_app
    page.set_viewport_size({"width": 1440, "height": 844})
    page.goto("http://crate.test/?view=queue")
    expect(page.get_by_role("heading", name="No new tracks")).to_be_visible()

    def fail(route):
        route.fulfill(status=502, json={"detail": "RuntimeError: /var/tmp/local.sqlite"})

    retry = page.get_by_role("button", name="Retry", exact=True)
    page.route("**/api/people?*", fail)
    page.get_by_role("button", name="Artists", exact=True).click()
    expect(retry).to_be_visible()
    check_watermark(page.locator("main"))
    expect(page.locator("body")).not_to_contain_text("local.sqlite")
    check_layout(page, "artist-retry", None)
    page.unroute("**/api/people?*", fail)
    retry.click()
    expect(page.get_by_text("Sync your collection to see your artists.")).to_be_visible()
    page.get_by_role("button", name="Settings", exact=True).click()
    page.route("**/api/runs", fail)
    page.get_by_role("tab", name="Activity").click()
    expect(retry).to_be_visible()
    check_watermark(page.locator("main"))
    expect(page.locator("body")).not_to_contain_text("local.sqlite")
    page.unroute("**/api/runs", fail)
    retry.click()
    expect(page.get_by_text("Your activity will appear here.")).to_be_visible()


@pytest.mark.parametrize(("width", "theme"), [(390, "light"), (1440, "dark")])
def test_empty_artist_sections_use_compact_watermarks(browser_page, width, theme):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    page.add_init_script(f'localStorage.setItem("crate-digger-theme", "{theme}")')
    open_app(page, queue={"items": [], "total": 0})
    check_watermark(page.locator("main"))
    empty = {"items": [], "total": 0}
    page.route(
        "**/api/people/7?*",
        lambda route: route.fulfill(
            json={
                "person_id": 7,
                "name": "Example artist",
                "role": "dj",
                "collection": empty,
                "recommendations": empty,
                "tracklists": empty,
            }
        ),
    )
    page.goto("http://crate.test/?view=people&person=7")
    for section in ("recommendations", "collection", "tracklists"):
        check_watermark(page.locator(f".profile-section-{section}"), size=36)
    capture(page, "artist-profile")
