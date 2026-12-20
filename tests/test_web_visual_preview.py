"""Run directly for a loopback preview, or via pytest for responsive screenshots."""

import os
import socket
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
import uvicorn
from auth_helpers import PASSWORD, create_owner_app
from conftest import add_set, cache_assessments
from playwright.sync_api import expect
from web_helpers import check_phone_brand, check_phone_navigation

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services

OUTPUT = Path(__file__).resolve().parents[1] / ".local" / "visual-dev"
HOST = "127.0.0.1"


def preview_app(directory: Path, origin: str):
    # Keep sample tracks available on repeat visits without a provider login.
    services = Services(
        AppConfig.model_validate(
            {
                "database": {"path": str(directory / "sample.sqlite")},
                "providers": {"tidal": {"enabled": False}},
            }
        )
    )
    add_set(
        services.db,
        "https://test/alpha",
        ["Alpha"],
        [
            "Beta - First",
            "Other - Second",
            "Delta - Night Drive",
        ],
    )
    cache_assessments(services)
    app = create_owner_app(services)
    services.config.api.public_origin = origin
    return app


@pytest.fixture
def preview_origin(tmp_path):
    """Use a private port so the capture never signs in to an existing server."""
    with socket.socket() as listener:
        listener.bind((HOST, 0))
        origin = f"http://{HOST}:{listener.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(preview_app(tmp_path, origin), log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started:
                if not thread.is_alive() or time.monotonic() >= deadline:
                    pytest.fail("Preview server failed to start")
                time.sleep(0.05)
            yield origin
        finally:
            server.should_exit = True
            thread.join(timeout=10)


def visit_preview(page, preview_origin):
    page.set_default_timeout(15000)
    page.route(
        "**/*",
        lambda route: (
            route.continue_()
            if route.request.url.startswith(preview_origin + "/")
            else route.abort()
        ),
    )
    page.goto(preview_origin)


def open_preview(page, preview_origin, *, remember=False):
    visit_preview(page, preview_origin)
    # An empty SVG still has a layout box if the external mark fails to load.
    expect(page.locator("h1 svg use")).to_be_visible()
    page.get_by_label("Username").fill("owner")
    page.get_by_label("Password", exact=True).fill(PASSWORD)
    if remember:
        page.get_by_text("Stay signed in", exact=True).click()
        expect(page.get_by_role("checkbox")).to_be_checked()
    page.get_by_role("button", name="Sign in").click()
    expect(page.locator(".brand-logo use")).to_be_visible(timeout=15000)
    expect(page.get_by_role("button", name="Listen", exact=True)).to_have_attribute(
        "aria-current", "page"
    )


def test_remembered_login_survives_browser_restart(web_playwright, tmp_path, preview_origin):
    profile = tmp_path / "profile"
    with web_playwright.chromium.launch_persistent_context(profile) as browser:
        open_preview(browser.pages[0], preview_origin, remember=True)
        cookie = next(c for c in browser.cookies() if c["name"] == "crate-digger-session")
        assert 29 * 86400 < cookie["expires"] - time.time() <= 30 * 86400
    with web_playwright.chromium.launch_persistent_context(profile) as browser:
        page = browser.pages[0]
        visit_preview(page, preview_origin)
        expect(page.locator(".brand-logo use")).to_be_visible(timeout=15000)
        expect(page.get_by_role("heading", name="Sign in")).to_have_count(0)


def test_touch_workspace_rotation(web_browser, preview_origin):
    page = web_browser.new_page(
        has_touch=True, reduced_motion="reduce", viewport={"width": 1440, "height": 900}
    )
    open_preview(page, preview_origin)
    expect(page.locator(".track-row")).to_have_count(3)
    audio = page.locator("audio").element_handle()
    panels = page.locator("#nav, #inspector-panel")
    original = panels.evaluate_all("els => els.map(el => el.clientWidth)")
    assert len(original) == 2
    expect(page.locator("#nav .brand-logo use")).to_be_visible()
    expect(page.locator("#nav").get_by_role("button", name="Settings", exact=True)).to_be_visible()
    expect(page.locator(".mobile-brand-mark:visible")).to_have_count(0)
    for width in (1100, 1101, 851, 850, 768, 1024, 1279, 1280, 1440):
        page.set_viewport_size({"width": width, "height": 844})
        if width <= 850:
            check_phone_brand(page)
            check_phone_navigation(page)
        elif width < 1440:
            page.wait_for_function("""() => document.querySelector('#nav')?.clientWidth === 64
                && document.querySelector('.playing strong')?.clientWidth > 100""")
        else:
            page.wait_for_function(
                """([nav, detail]) =>
                document.querySelector('#nav')?.clientWidth === nav
                && document.querySelector('#inspector-panel')?.clientWidth === detail""",
                arg=original,
            )
        if width in (1279, 1280):
            expect(page.locator("#date-heading")).to_be_visible()
        if width in (1100, 1101):
            expect(page.locator(".track-row .track-genre").first).to_be_visible()
            expect(page.locator(".track-row .track-facts").first).to_be_visible()
        assert audio.evaluate("el => el === document.querySelector('audio')")

    page.set_viewport_size({"width": 390, "height": 844})
    settings = page.get_by_role("button", name="Settings", exact=True)
    index = page.get_by_role("navigation", name="Settings sections")
    # The padding outside the visible 20px mark must take the same tap.
    settings.tap(position={"x": 4, "y": 22})
    expect(index).to_be_visible()
    expect(index.get_by_role("button").first).to_have_css("border-bottom-width", "0px")
    page.go_back()
    expect(page.locator(".track-row")).to_have_count(3)
    page.get_by_role("button", name="Toggle track filters").tap()
    trigger = page.get_by_role("button", name="Filter genres")
    trigger.tap()
    picker = page.get_by_role("dialog")
    check_phone_brand(picker)
    settings.tap()
    expect(index).to_be_visible()
    expect(picker).to_be_hidden()
    page.go_back()
    expect(picker).to_be_visible()
    page.get_by_role("button", name="Close").tap()
    expect(trigger).to_be_focused()
    search = page.get_by_role("combobox", name="Search tracks")
    search.fill("unfinished")
    page.get_by_role("button", name="Artists", exact=True).tap()
    page.get_by_role("button", name="Listen", exact=True).tap()
    expect(search).to_have_value("unfinished")
    page.get_by_role("button", name="Clear search", exact=True).tap()
    expect(page.locator(".track-row")).to_have_count(3)

    # A desktop percentage can make the inspector too small on a fresh tablet mount.
    page.set_viewport_size({"width": 1920, "height": 1080})
    expect(page.locator("#inspector-panel")).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 844})
    page.reload()
    check_phone_brand(page)
    page.set_viewport_size({"width": 1024, "height": 768})
    page.wait_for_function("() => document.querySelector('#inspector-panel')?.clientWidth >= 256")
    expect(page.locator("#toggle-detail")).to_have_attribute("aria-expanded", "true")


def test_visual_preview(browser_page, preview_origin):
    page = browser_page
    open_preview(page, preview_origin)
    for name, width, height in (("desktop", 1440, 900), ("phone", 390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        expect(page.locator(".track-row")).to_have_count(3, timeout=15000)
        expect(page.locator(".track-row").last).to_be_visible()
        expect(page.locator(".artwork-spinner")).to_have_count(0, timeout=15000)
        if name == "desktop":
            expect(page.locator(".list-heading")).to_have_css("border-bottom-width", "0px")
            expect(page.locator(".set-list li").first).to_have_css("border-bottom-width", "0px")
            expect(page.locator(".credit-line").first).to_have_css("box-shadow", "none")
        page.evaluate("document.fonts.ready")
        if os.environ.get("CRATE_DIGGER_SCREENSHOTS") == "1":
            OUTPUT.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=OUTPUT / f"{name}.png", animations="disabled")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


if __name__ == "__main__":
    with TemporaryDirectory() as directory, pytest.MonkeyPatch.context() as patch:
        for key in list(os.environ):
            if key.startswith("CRATE_DIGGER_") or key == "OPENAI_API_KEY":
                patch.delenv(key)
        patch.setenv("CRATE_DIGGER_TEST_KEY", "test-key")
        patch.chdir(directory)
        uvicorn.run(preview_app(Path(directory), f"http://{HOST}:8765"), host=HOST, port=8765)
