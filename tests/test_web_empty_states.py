"""Empty installations and recoverable read failures on desktop and phone."""

import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from auth_helpers import OwnerClient as TestClient
from auth_helpers import create_owner_app as create_app
from playwright.sync_api import expect
from test_web_browser import mock_routes, open_app
from test_web_downloads import download_page as download_page
from web_helpers import (
    PreparedDigDouble,
    check_phone_brand,
    fulfil_disabled_download_stream,
    fulfil_web_asset,
    fulfil_web_response,
)

from crate_digger.app.installation import prepare, record
from crate_digger.app.services import Services
from crate_digger.integrations.rekordbox.plugin import Rekordbox


@pytest.fixture
def fresh_app(tmp_path, browser_page, monkeypatch):
    monkeypatch.setenv("CRATE_DIGGER_DATA_DIR", str(tmp_path / "data"))
    path = tmp_path / "config/settings.yaml"
    path.parent.mkdir()
    path.write_text(f"collections:\n  rekordbox:\n    db_dir: {tmp_path / 'missing-collection'}\n")
    services = Services(prepare(path))
    record(services.config)
    page = browser_page
    calls = []
    with TestClient(create_app(services, token="fixture"), base_url="http://crate.test") as client:

        def route(request):
            url = urlsplit(request.request.url)
            assert url.netloc == "crate.test"
            if url.path.startswith("/assets/"):
                fulfil_web_asset(request)
            elif url.path == "/api/downloads/events":
                fulfil_disabled_download_stream(request)
            else:
                calls.append((request.request.method, url.path))
                response = client.request(
                    request.request.method,
                    url.path + ("?" + url.query if url.query else ""),
                    headers=request.request.headers,
                    content=request.request.post_data,
                )
                fulfil_web_response(request, response)

        page.route("**/*", route)
        yield page, services, calls
        page.context.close()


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


def test_fresh_library_empty_screens(fresh_app, monkeypatch):
    page, services, calls = fresh_app
    page.set_viewport_size({"width": 390, "height": 1000})
    page.goto("http://crate.test/#token=fixture")
    expect(page.get_by_role("heading", name="Listen", exact=True)).to_be_visible()
    page.get_by_role("button", name="Start a dig", exact=True).click()
    expect(page.get_by_role("heading", name="Welcome to Crate Digger", exact=True)).to_be_visible()
    check_phone_brand(page)
    page.get_by_role("button", name="Open Connections", exact=True).click()
    checklist = page.get_by_role("region", name="Getting started", exact=True)
    expect(checklist).to_be_visible()
    expect(page.get_by_label("Database folder", exact=True)).to_be_visible()
    expect(page.get_by_label("API key", exact=True)).to_be_visible()
    check_phone_brand(page)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.set_viewport_size({"width": 1440, "height": 1000})
    monkeypatch.setenv(services.config.judge.active.api_key.env, "fixture-deployment-key")
    page.reload()
    expect(page.get_by_label("API key", exact=True)).to_be_disabled()
    expect(page.get_by_text("Configured", exact=True)).to_be_visible()
    monkeypatch.setattr(Rekordbox, "health", lambda _: [])
    page.reload()
    expect(page.get_by_label("Database folder", exact=True)).to_be_visible()
    expect(checklist).to_have_count(0)

    page.set_viewport_size({"width": 1440, "height": 844})
    page.goto("http://crate.test/?view=queue")
    expect(page.get_by_role("heading", name="No new tracks")).to_be_visible()
    check_surface(page, "new", filters=TRACK_FILTERS)
    page.get_by_role("tab", name="Reviewed").click()
    expect(page.get_by_text("Tracks you review will appear here.")).to_be_visible()
    check_surface(page, "reviewed", filters=TRACK_FILTERS)
    # Keep the real retry layout and preview. Vitest covers error details and state.
    page.route("**/api/people?*", lambda route: route.fulfill(status=502, json={}), times=1)
    page.get_by_role("button", name="Artists", exact=True).click()
    retry = page.get_by_role("button", name="Retry", exact=True)
    expect(retry).to_be_visible()
    check_layout(page, "artist-retry", None)
    retry.click()
    expect(page.get_by_text("Sync your collection to see your artists.")).to_be_visible()
    check_surface(page, "artists", filters=("Search artists", "Toggle artist filters"))
    page.get_by_role("button", name="Settings", exact=True).click()
    page.route("**/api/runs", lambda route: route.fulfill(status=502, json={}), times=1)
    page.get_by_role("tab", name="Logs").click()
    expect(retry).to_be_visible()
    check_watermark(page.locator("main"))
    retry.click()
    expect(page.get_by_text("No logs yet.")).to_be_visible()
    check_surface(page, "activity", filters=("Search logs", "Toggle log filters"))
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


def test_empty_artist_sections_use_compact_watermarks(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 844})
    empty = {"items": [], "total": 0}
    mock_routes(page)
    page.route("**/api/queue?*", lambda route: route.fulfill(status=502, json={}), times=1)
    page.goto("http://crate.test/?view=queue")
    retry = page.get_by_role("button", name="Retry", exact=True)
    for width in (1440, 390):
        page.set_viewport_size({"width": width, "height": 844})
        expect(retry).to_be_visible()
        check_watermark(page.locator("main"))
    retry.click()
    expect(page.locator(".track-row")).to_have_count(1)
    page.set_viewport_size({"width": 1440, "height": 844})
    expect(page.locator("#inspector #detail-heading")).to_be_visible()

    page.route("**/api/queue?*", lambda route: route.fulfill(json=empty))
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
    for width, theme in [(390, "light"), (1440, "dark")]:
        page.set_viewport_size({"width": width, "height": 900})
        page.emulate_media(color_scheme=theme)
        page.evaluate("theme => localStorage.setItem('crate-digger-theme', theme)", theme)
        page.goto("http://crate.test/?view=queue")
        check_watermark(page.locator("main"))
        page.goto("http://crate.test/?view=people&person=7")
        for section in ("recommendations", "collection", "tracklists"):
            check_watermark(page.locator(f".profile-section-{section}"), size=36)
        if theme == "light":
            card = page.locator(".mobile-profile-heading .portrait-card")
            mark = card.locator('[data-artwork="missing"] .artwork-fallback-mark')
            expect(mark).to_be_visible()
            muted = card.locator(".portrait-card-details").evaluate(
                "el => getComputedStyle(el).color"
            )
            expect(mark).to_have_css("color", muted)
        capture(page, "artist-profile")
