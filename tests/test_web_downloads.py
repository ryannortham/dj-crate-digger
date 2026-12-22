"""Downloads navigation, queue submission and shared traces on desktop and phone."""

import json
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml
from auth_helpers import OwnerClient as TestClient
from auth_helpers import create_owner_app as create_app
from conftest import add_set, track_id
from playwright.sync_api import expect
from test_web_playback import item, local_audio
from web_helpers import (
    PreparedDigDouble,
    check_phone_brand,
    check_phone_navigation,
    fulfil_web_asset,
    fulfil_web_response,
    resize_and_settle,
)

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.db import downloads


@pytest.fixture
def download_page(tmp_path, browser_page, monkeypatch):
    services = Services(AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}))
    add_set(services.db, "https://fixture/set", ["Selector"], ["Maker - Liked Song"])
    tid = track_id(services.db, "Maker - Liked Song")
    services.tracks_review(tid, "up")
    with services.db.connect() as conn:
        services.db.links.set(conn, tid, "tidal", "123", "https://tidal.com/track/123", 100)
    # Availability is local fixture state: never start an actual transfer.
    monkeypatch.setattr("crate_digger.acquisition.service.ready", lambda _: None)
    services.config.downloaders["streamrip"].enabled = True
    services.config.importers["beets"].enabled = True
    services.config.acquisition.enabled = True
    monkeypatch.setattr("crate_digger.acquisition.worker.Coordinator.start", lambda _: None)
    page = browser_page
    with TestClient(create_app(services, token="fixture"), base_url="http://crate.test") as client:
        services.download_coordinator.started = True

        def route(request):
            url = urlsplit(request.request.url)
            assert url.netloc == "crate.test"
            if url.path.startswith("/assets/"):
                fulfil_web_asset(request)
                return
            if url.path == "/api/downloads/events":
                with services.db.read() as conn:
                    snapshot = downloads.snapshot(conn) | {
                        "enabled": services.config.acquisition.enabled
                    }
                request.fulfill(
                    body=f"event: snapshot\ndata: {json.dumps(snapshot)}\n\n",
                    content_type="text/event-stream",
                )
                return
            response = client.request(
                request.request.method,
                url.path + (f"?{url.query}" if url.query else ""),
                headers=request.request.headers,
                content=request.request.post_data,
            )
            fulfil_web_response(request, response)

        page.route("**/*", route)
        yield page, services, tid
        page.context.close()


def check_phone_download_tabs(page):
    page.set_viewport_size({"width": 320, "height": 568})
    page.emulate_media(reduced_motion="no-preference")
    page.goto("http://crate.test/?view=downloads#token=fixture")
    tabs = page.get_by_role("tablist", name="Downloads", exact=True)
    expect(page.get_by_role("heading", level=1)).to_have_text("Downloads")
    expect(tabs.get_by_role("tab", selected=True)).to_have_text("Queue")
    assert page.get_by_role("heading", level=1).evaluate("el => el.scrollWidth <= el.clientWidth")
    assert tabs.evaluate("el => el.scrollWidth <= el.clientWidth")
    page.set_viewport_size({"width": 390, "height": 900})
    page.wait_for_function("() => !document.activeViewTransition")
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-content', '240ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
    }""")
    frames = tabs.get_by_role("tab", name="History", exact=True).evaluate("""async tab => {
        tab.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
        const frames = [];
        for (let i = 0; i < 30; i++) {
            await new Promise(requestAnimationFrame);
            frames.push(...document.getAnimations().filter(a =>
                ['screen-in', 'screen-out'].includes(a.animationName)
            ).map(a => ({name: a.animationName, ...a.effect.getTiming()})));
        }
        return frames;
    }""")
    expect(tabs.get_by_role("tab", selected=True)).to_have_text("History")
    assert {a["name"] for a in frames} == {"screen-in", "screen-out"}
    assert all(a["duration"] == 240 and a["easing"] == "linear" for a in frames)
    page.reload()
    expect(tabs.get_by_role("tab", name="History", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    expect(tabs.get_by_role("tab", selected=True)).to_have_text("History")
    page.wait_for_function("() => !document.activeViewTransition")
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '700ms')")
    tabs.get_by_role("tab", name="Queue", exact=True).dispatch_event("mousedown", {"button": 0})
    expect(tabs.get_by_role("tab", selected=True)).to_have_text("Queue")
    tabs.get_by_role("tab", name="History", exact=True).dispatch_event("mousedown", {"button": 0})
    expect(tabs.get_by_role("tab", selected=True)).to_have_text("History")
    page.wait_for_function("() => !document.activeViewTransition")
    history_length = page.evaluate("history.length")
    tabs.get_by_role("tab", name="Queue", exact=True).click()
    expect(tabs.get_by_role("tab", selected=True)).to_have_text("Queue")
    page.wait_for_function(
        "() => document.getAnimations().some(a => a.animationName === 'screen-in')"
    )
    assert page.evaluate("history.length") == history_length + 1
    page.reload()
    expect(tabs.get_by_role("tab", name="Queue", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    expect(tabs.get_by_role("tab", selected=True)).to_have_text("Queue")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def check_interrupted_history_load(page):
    page.emulate_media(reduced_motion="reduce")
    page.set_viewport_size({"width": 1440, "height": 900})
    expect(page.locator(".downloads-list .track-row")).to_have_count(1)
    page.wait_for_function("() => !document.activeViewTransition")
    held = []
    page.route("**/api/downloads?tab=history&**", lambda route: held.append(route))
    history_tab = page.get_by_role("tab", name="History", exact=True)
    queue_tab = page.get_by_role("tab", name="Queue", exact=True)
    with page.expect_request("**/api/downloads?tab=history&**"):
        history_tab.dispatch_event("mousedown", {"button": 0})
    expect(page.get_by_role("heading", level=1)).to_have_text("Queue")
    expect(page.locator(".downloads-list .track-row")).to_have_count(1)
    queue_tab.dispatch_event("mousedown", {"button": 0})
    with page.expect_response("**/api/downloads?tab=history&**"):
        held.pop().fulfill(json={"items": [], "total": 0})
    page.unroute("**/api/downloads?tab=history&**")
    page.wait_for_function("() => !document.activeViewTransition")
    expect(queue_tab).to_have_attribute("aria-selected", "true")
    history_tab.click()
    expect(page.get_by_role("heading", level=1)).to_have_text("History")
    expect(page.locator(".downloads-list .empty-state")).to_be_visible()
    expect(page.locator(".downloads-list [data-list-loading]")).to_have_count(0)
    queue_tab.click()


def test_on_deck_history_and_progress_sidebar(download_page):
    page, services, tid = download_page
    check_phone_download_tabs(page)
    check_interrupted_history_load(page)
    page.set_viewport_size({"width": 1800, "height": 900})
    expect(page.get_by_role("tab", name="Queue", exact=True)).to_be_visible()
    expect(page.get_by_role("tab", name="History", exact=True)).to_be_visible()
    assert page.get_by_role("tab", name="Active", exact=True).count() == 0
    expect(page.get_by_text("Liked Song", exact=True)).to_be_visible()
    expect(page.locator(".workspace-header h1")).to_have_text("Queue")
    expect(page.locator(".downloads-list .track-row")).to_have_count(1)
    expect(page.locator(".downloads-list .track-select")).to_contain_text("Liked Song")
    assert page.get_by_role("checkbox", name="Select Liked Song").count() == 0
    expect(page.get_by_role("button", name="Download loaded tracks (1)")).to_have_count(0)
    expect(page.locator("#date-heading")).to_have_text("Reviewed")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    resize_and_settle(page, 960, 900)
    page.get_by_role("combobox", name="Search tracks").fill("unmatched")
    page.get_by_role("option", name="Contains “unmatched”").click()
    expect(page.get_by_text("No tracks match your filters.", exact=True)).to_be_visible()
    expect(page.get_by_role("combobox", name="Search tracks", exact=True)).to_be_enabled()
    expect(page.get_by_role("button", name="Toggle track filters", exact=True)).to_be_enabled()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    resize_and_settle(page, 390, 900)
    page.get_by_role("button", name="Reset", exact=True).click()
    expect(page.locator(".downloads-list .track-row")).to_have_count(1)
    expect(page.get_by_role("region", name="Downloads overview")).to_contain_text("1 track ready")
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    services.downloads_add([tid], "initial")
    with services.db.read() as conn:
        job = conn.execute("SELECT id FROM download_jobs").fetchone()[0]
    page.reload()
    queued = page.get_by_role("button", name="Liked Song · Queued", exact=True)
    expect(queued).to_be_in_viewport()
    expect(queued).to_have_attribute("aria-expanded", "false")
    queued.press("Enter")
    cancel = page.get_by_role("button", name="Cancel", exact=True)
    expect(cancel).to_be_visible()
    assert cancel.bounding_box()["height"] >= 44
    queued.press("Enter")
    expect(queued).to_be_focused()
    expect(cancel).to_have_count(0)
    resize_and_settle(page, 320, 568)
    nav = page.get_by_role("navigation", name="Library")
    check_phone_navigation(page, downloads=True)
    active = nav.get_by_role("button", name="Downloads (1)", exact=True)
    expect(active).to_have_attribute("aria-current", "page")
    expect(active.locator(".nav-status")).to_have_text("1")
    services.download_coordinator.stage(job, "download")
    page.goto("http://crate.test/?view=people#token=fixture")
    # The badge keeps the active download reachable without obscuring the phone.
    notification = page.get_by_role("button", name="View downloads", exact=True)
    expect(active.locator(".nav-status")).to_have_text("1")
    expect(notification).to_have_count(0)
    resize_and_settle(page, 1440, 900)
    expect(nav.get_by_role("button", name="Downloads, 1 active", exact=True)).to_be_visible()
    expect(notification).to_have_count(0)
    resize_and_settle(page, 568, 320)
    expect(notification).to_have_count(0)
    active.click()
    expect(page.get_by_role("tab", name="Queue", exact=True)).to_be_visible()
    resize_and_settle(page, 390, 900)
    progress = page.get_by_role("button", name="Liked Song · In progress", exact=True)
    expect(progress).to_be_in_viewport()
    card = page.locator('[data-media-card="cover"]').filter(has=progress)
    expect(card).to_be_visible()
    progress.click()
    expect(progress).to_be_focused()
    expect(card.get_by_label("Download stages")).to_be_visible()
    expect(page.get_by_label("Download stages")).to_contain_text("Downloading")
    # A sidebar toggle and the selected inline job survive switching layouts independently.
    sidebar = page.get_by_role("button", name="Download progress", exact=True)
    resize_and_settle(page, 1440, 900)
    expect(sidebar).to_have_attribute("aria-expanded", "true")
    expect(page.get_by_label("Download stages")).to_have_count(1)
    sidebar.click()
    expect(sidebar).to_have_attribute("aria-expanded", "false")
    resize_and_settle(page, 390, 900)
    expect(progress).to_have_attribute("aria-expanded", "true")
    expect(card.get_by_label("Download stages")).to_be_visible()
    expect(sidebar).to_have_count(0)
    resize_and_settle(page, 1440, 900)
    expect(sidebar).to_have_attribute("aria-expanded", "false")
    resize_and_settle(page, 390, 900)
    expect(card.get_by_label("Download stages")).to_be_visible()
    # Shared run trace must never call the import stage "Importing sets".
    services.download_coordinator.stage(job, "import")
    page.reload()
    progress.click()
    expect(page.get_by_label("Download stages")).to_contain_text("Importing and tagging")
    assert page.get_by_text("Importing sets", exact=True).count() == 0
    resize_and_settle(page, 320, 568)
    nav.get_by_role("button", name="Artists", exact=True).click()
    search = page.get_by_role("combobox", name="Search artists", exact=True)
    expect(search).to_be_enabled()
    services.download_coordinator.update(job, status="succeeded")
    expect(notification).to_be_visible()
    notice = page.locator('[data-slot="toast"]').filter(has=notification)
    expect(notice).to_contain_text("1 track downloaded")
    # Base UI hides Close from assistive technology until the toast has focus.
    expect(notice.locator('[data-slot="toast-close"]')).to_be_visible()
    assert notice.evaluate("el => el.offsetHeight < 100 && el.scrollWidth <= el.clientWidth")
    search.focus()
    expect(notification).to_be_hidden()
    expect(nav.get_by_role("button", name="Downloads", exact=True)).to_be_visible()
    search.blur()
    expect(notification).to_be_visible()
    notification.click()
    expect(page.get_by_role("tab", name="Queue", exact=True)).to_be_visible()
    resize_and_settle(page, 390, 900)
    expect(page.locator(".downloads-list .track-row")).to_have_count(0)
    page.get_by_role("tab", name="History", exact=True).click()
    expect(page.locator(".downloads-list .track-row")).to_have_count(1)
    assert page.get_by_role("button", name="Download again", exact=True).count() == 0
    status = page.get_by_role("button", name="Liked Song · Complete", exact=True)
    expect(status).to_be_visible()
    expect(page.locator(".dig-mural")).to_have_count(0)
    status.click()
    expect(status).to_have_attribute("aria-expanded", "true")
    expect(page.locator(".downloads-list article")).to_have_accessible_name("Liked Song · Complete")
    expect(page.get_by_label("Download stages")).to_be_visible()
    expect(page.locator(".downloads-list article")).not_to_contain_text("Liked Song")
    status.click()
    expect(page.locator(".downloads-list article")).to_have_count(0)
    check_history_filters(page)


def test_phone_headers_share_segmented_tabs(download_page):
    page, _, _ = download_page
    PreparedDigDouble(page)
    page.set_viewport_size({"width": 320, "height": 844})
    page.goto("http://crate.test/?view=queue#token=fixture")
    nav = page.get_by_role("navigation", name="Library")
    tabs = page.get_by_role("tablist")
    references = {}
    for title, first, second in (
        ("Listen", "New", "Reviewed"),
        ("New Dig", "On Deck", "History"),
        ("Downloads", "Queue", "History"),
    ):
        if title != "Listen":
            resize_and_settle(page, 320, 844)
            nav.get_by_role("button", name=title, exact=True).click()
        expect(page.get_by_role("heading", level=1)).to_have_text(title)
        expect(tabs.get_by_role("tab", selected=True)).to_have_text(first)
        page.evaluate("document.fonts.ready")
        for width in (320, 390, 430):
            if width != 320:
                resize_and_settle(page, width, 844)
                tabs.get_by_role("tab", name=first, exact=True).click()
                expect(tabs.get_by_role("tab", selected=True)).to_have_text(first)
            check_phone_navigation(page, downloads=True)
            original = tabs.bounding_box()
            for label in (first, second):
                if label == second and width == 390:
                    tabs.get_by_role("tab", name=first, exact=True).press("ArrowRight")
                    focused = tabs.get_by_role("tab", name=second, exact=True)
                    expect(focused).to_be_focused()
                    assert focused.evaluate("""tab => {
                        const swatch = document.createElement("span");
                        swatch.style.color = "var(--primary)";
                        tab.append(swatch);
                        const primary = getComputedStyle(swatch).color;
                        swatch.remove();
                        const ring = getComputedStyle(tab, "::before");
                        return ring.borderColor === primary && ring.boxShadow.includes(primary);
                    }""")
                elif label == second:
                    tabs.get_by_role("tab", name=label, exact=True).click()
                    page.mouse.move(0, 0)
                expect(tabs.get_by_role("tab", selected=True)).to_have_text(label)
                assert tabs.bounding_box() == original
                check_phone_brand(page)
                expect(page.locator(".workspace-header .search-field")).to_be_visible()
                metrics = tabs.evaluate("""list => {
                    const header = list.closest("header");
                    const heading = header.querySelector("h1");
                    const search = header.querySelector(".search-field");
                    const buttons = [...list.querySelectorAll('[role="tab"]')];
                    const active = buttons.find(el => el.ariaSelected === "true");
                    const rect = el => el.getBoundingClientRect();
                    const controls = [heading, list];
                    const style = getComputedStyle(active);
                    const fill = getComputedStyle(active, "::before");
                    const inset = side => parseFloat(fill[side])
                        + parseFloat(style.getPropertyValue('border-' + side + '-width'));
                    const outer = rect(list);
                    const hit = rect(active);
                    return {
                        fits: [...controls, ...buttons].every(el => el.scrollWidth <= el.clientWidth)
                            && controls.every((el, i) => !i || rect(controls[i-1]).right <= rect(el).left)
                            && outer.right <= innerWidth,
                        targets: buttons.map(el => [rect(el).width, rect(el).height]),
                        insets: [
                            hit.top - outer.top + inset("top"),
                            outer.bottom - hit.bottom + inset("bottom"),
                            active === buttons[0]
                                ? hit.left - outer.left + inset("left")
                                : outer.right - hit.right + inset("right"),
                        ],
                        search: [rect(search).x, rect(search).y, rect(search).width, rect(search).height],
                        top: outer.top,
                        right: innerWidth - outer.right,
                        height: outer.height,
                        titleFont: getComputedStyle(heading).fontSize,
                        font: style.fontSize,
                        radius: fill.borderRadius,
                        group: getComputedStyle(list).backgroundColor,
                        selected: fill.backgroundColor,
                    };
                }""")
                targets = metrics.pop("targets")
                assert all(min(target) >= 44 for target in targets), (width, title, label, targets)
                assert metrics["insets"] == pytest.approx([3, 3, 3], abs=0.5), (
                    width,
                    title,
                    label,
                    metrics,
                )
                assert metrics["fits"], tabs.evaluate("""list =>
                    [...list.closest("header").querySelectorAll("h1,button,[role=tablist]")].map(
                        el => [el.textContent || el.ariaLabel, el.scrollWidth, el.clientWidth,
                               el.getBoundingClientRect().left, el.getBoundingClientRect().right])
                """)
                assert metrics["group"] != "rgba(0, 0, 0, 0)"
                assert metrics["selected"] not in ("rgba(0, 0, 0, 0)", metrics["group"])
                reference = references.setdefault(width, metrics)
                assert metrics == reference, (width, title, label, metrics)


def test_download_playback_queues_reviewed_tracks_in_list_order(download_page):
    page, _, _ = download_page
    page.set_viewport_size({"width": 390, "height": 700})
    tracks = [item(i) | {"verdict": "up", "review": "up"} for i in range(1, 5)]
    items = tracks
    page.route("**/api/downloads?*", lambda route: route.fulfill(json={"items": items, "total": 4}))
    new = [item(3), item(5) | {"links": []}, *[item(i) for i in range(6, 48)]]
    requests = []

    def new_page(route):
        params = parse_qs(urlsplit(route.request.url).query)
        offset, limit = int(params["offset"][0]), int(params["limit"][0])
        requests.append((offset, limit))
        route.fulfill(
            json={"items": new[offset : offset + limit], "total": len(new), "order_key": "fixed"}
        )

    page.route("**/api/queue?*", new_page)
    for track in [*tracks, *new[2:4]]:
        page.route(
            f"**/api/tracks/{track['track_id']}",
            lambda route, request, track=track: route.fulfill(json=track),
        )
    local_audio(page)
    page.goto("http://crate.test/?view=downloads&tab=queue#token=fixture")
    page.get_by_role("button", name="Play Discovery 2", exact=True).click()
    page.wait_for_function("() => document.querySelector('audio').currentTime > 0")
    player = page.get_by_role("dialog", name="Now playing", exact=True)
    expect(player.locator("#playing strong")).to_have_text("Discovery 2")
    assert player.get_by_role("button", name="Download Discovery 2", exact=True).count() == 0
    player.get_by_role("button", name="Play queue", exact=True).click()
    drawer = page.get_by_role("main", name="Play queue", exact=True)
    rows = drawer.locator(".play-queue-track")
    expect(rows).to_have_count(13)
    expect(drawer.locator(".play-queue-track").nth(1)).to_contain_text("Discovery 3")
    expect(drawer.locator(".play-queue-track").nth(2)).to_contain_text("Discovery 4")
    expect(drawer.locator(".play-queue-track").nth(3)).to_contain_text("Discovery 6")
    expect(drawer.locator(".play-queue-track").nth(4)).to_contain_text("Discovery 7")
    expect(drawer.get_by_role("button", name="Discovery 1 Producer", exact=True)).to_have_count(0)
    # Scroll the queue itself while paused, with more than ten playable songs ahead.
    page.locator(".mobile-mini").get_by_role("button", name="Pause", exact=True).click()
    viewport = drawer.locator(".play-queue-scroll")
    for count in (38, 45):
        position = viewport.evaluate(
            "el => { el.scrollTop = el.scrollHeight; return el.scrollTop }"
        )
        assert position > 0
        expect(rows).to_have_count(count)
        expect(viewport).to_have_js_property("scrollTop", position)
    expect(rows.last).to_contain_text("Discovery 47")
    expect(rows.first).to_contain_text("Discovery 2")
    assert page.locator("audio").evaluate("el => el.paused")
    assert requests == [(0, 12), (12, 25), (37, 25)]
    drawer.get_by_role("button", name="Discovery 3 Producer", exact=True).click()
    expect(player.locator("#playing strong")).to_have_text("Discovery 3")
    expect(drawer).to_be_hidden()
    page.wait_for_function("() => document.querySelector('audio').currentTime > 0")
    page.go_back()
    expect(player).to_be_hidden()
    expect(drawer).to_be_hidden()
    resize_and_settle(page, 1024, 768)
    page.locator(".downloads-list .track-select").first.click()
    sheet = page.get_by_role("dialog", name="Track details")
    expect(sheet.locator("#detail-heading h2")).to_have_text("Discovery 1")
    assert sheet.get_by_role("button", name="Download Discovery 1", exact=True).count() == 0
    expect(page.locator("#playing strong")).to_have_text("Discovery 3")
    assert page.locator("audio").evaluate("el => !el.paused && el.currentTime > 0")
    sheet.get_by_role("button", name="Close", exact=True).click()
    expect(sheet).to_be_hidden()
    resize_and_settle(page, 390, 700)
    page.get_by_role("button", name="Listen", exact=True).click()
    page.locator(".mini-identity").click()
    page.get_by_role("button", name="Next track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 4")
    page.wait_for_function("() => document.querySelector('audio').currentTime > 0")
    page.get_by_role("button", name="Next track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 6")
    page.wait_for_function("() => document.querySelector('audio').currentTime > 0")


def test_download_sidebar_matches_dig_and_queues_unloaded_pages(download_page):
    page, _, _ = download_page
    page.set_viewport_size({"width": 1440, "height": 1000})
    tracks = [item(i) | {"downloadable": True} for i in range(1, 5)]
    for i, track in enumerate(tracks):
        track["links"][0]["artwork_url"] = (
            f"https://resources.tidal.com/images/cover-{i}/320x320.jpg"
        )
    page.route(
        "https://resources.tidal.com/**",
        lambda route: route.fulfill(
            content_type="image/svg+xml",
            body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="320"><rect width="320" height="320" fill="#6485a0"/></svg>',
        ),
    )

    def listing(route):
        params = dict(
            part.split("=", 1)
            for part in urlsplit(route.request.url).query.split("&")
            if "=" in part
        )
        if params["tab"] == "history":
            route.fulfill(json={"items": [], "total": 0})
        else:
            route.fulfill(
                json={
                    "items": (tracks + [item(5) | {"downloadable": True}])[
                        int(params["offset"]) : int(params["offset"])
                        + (4 if params["limit"] == "50" else 200)
                    ],
                    "total": 5,
                }
            )

    submitted = []

    def submit(route):
        submitted.append(route.request.post_data_json["track_ids"])
        route.fulfill(json={"items": []})

    first_page = []

    def hold(route):
        first_page.append(route)

    page.route("**/api/downloads?*", listing)
    page.route("**/api/downloads?*", hold)
    page.route("**/api/downloads", submit)
    page.goto("http://crate.test/?view=downloads#token=fixture")
    panel = page.get_by_role("region", name="Downloads overview", exact=True)
    expect(panel.get_by_label("Loading track count")).to_be_visible()
    expect(page.get_by_role("combobox", name="Search tracks", exact=True)).to_be_disabled()
    expect(page.get_by_role("button", name="Toggle track filters", exact=True)).to_be_disabled()
    expect(panel.locator(".dig-run-counts dt")).to_have_text("")
    expect(panel.get_by_text("Active", exact=True)).to_have_count(0)
    page.unroute("**/api/downloads?*", hold)
    assert first_page
    for request in first_page:
        listing(request)
    expect(panel.get_by_label("Loading track count")).to_have_count(0)
    expect(panel.locator(".detail-heading h2")).to_have_text("Queue")
    expect(panel.get_by_role("button", name="Download progress", exact=True)).to_have_count(0)
    expect(panel.get_by_text("Reconnecting… Downloads continue.", exact=True)).to_have_count(0)

    def check_mural():
        expect(panel.locator(".hero-cover img")).to_have_count(4)
        page.wait_for_function("""() => [...document.querySelectorAll('.dig-mural .artwork')].every(tile => {
            const bounds = tile.getBoundingClientRect();
            return bounds.width > 50 && bounds.height > 50;
        })""")
        expect(panel.locator(".dig-run-counts > div").first).to_have_text("Tracks5")
        expect(panel.get_by_text("Active", exact=True)).to_have_count(0)
        button = page.locator(".workspace-header").get_by_role(
            "button", name="Download tracks", exact=True
        )
        expect(button.locator("svg")).to_have_count(0)
        assert button.evaluate("""el => {
            const range = document.createRange();
            range.selectNodeContents(el);
            const text = range.getBoundingClientRect();
            const button = el.getBoundingClientRect();
            const style = getComputedStyle(el);
            return text.left >= button.left + parseFloat(style.paddingLeft)
                && text.right <= button.right - parseFloat(style.paddingRight);
        }""")

    check_mural()
    resize_and_settle(page, 390, 900)
    expect(panel.locator(".dig-mural")).to_have_count(0)
    expect(panel).to_contain_text("5 tracks ready")
    download = panel.get_by_role("button", name="Download all", exact=True)
    assert download.evaluate(
        "button => Math.abs(button.getBoundingClientRect().right - (innerWidth - 16)) < 1"
    )
    expect(page.locator(".downloads-list .row-details").first).to_be_in_viewport()
    expect(download).to_be_in_viewport()
    assert download.bounding_box()["y"] < page.locator(".track-row").first.bounding_box()["y"]
    prompts = []

    def respond(dialog):
        prompts.append(dialog.message)
        if len(prompts) == 1:
            dialog.dismiss()
        else:
            dialog.accept()

    page.on("dialog", respond)
    download.click()
    expect(download).to_be_enabled()
    assert prompts == ["Download all 5 ready tracks?"]
    assert not submitted
    download.click()
    expect(download).to_be_enabled()
    assert submitted == [[1, 2, 3, 4, 5]]
    page.get_by_role("tab", name="History", exact=True).click()
    expect(page.get_by_text("Your download history will appear here.")).to_be_visible()
    expect(panel).to_have_count(0)
    page.get_by_role("tab", name="Queue", exact=True).click()
    expect(download).to_be_enabled()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    page.unroute("**/api/downloads?*", listing)
    check_history_pagination(page)


def check_history_pagination(page):
    offsets = []
    held = []
    paged_tracks = [item(i) | {"downloadable": True} for i in range(1, 106)]

    def paged_listing(route):
        query = parse_qs(urlsplit(route.request.url).query)
        offset = int(query["offset"][0])
        offsets.append(offset)
        items = paged_tracks[offset : offset + 50]
        if query["tab"][0] == "history":
            items = [
                {
                    "id": f"job-{track['track_id']}",
                    "track_id": track["track_id"],
                    "status": "succeeded",
                    "detail": {},
                    "track": track,
                }
                for track in items
            ]
        payload = {"items": items, "total": len(paged_tracks)}
        if offset:
            held.append((route, payload))
        else:
            route.fulfill(json=payload)

    page.route("**/api/downloads?*", paged_listing)
    page.goto("http://crate.test/?view=downloads&tab=history#token=fixture")
    rows = page.locator(".downloads-list .track-row")
    expect(rows).to_have_count(50)
    tabs = page.locator(".mobile-tabs")
    main = page.locator("main")
    baseline = tabs.bounding_box()
    main.hover()
    page.mouse.wheel(0, 160)
    page.wait_for_function("() => document.querySelector('main').scrollTop > 0")
    expect(tabs).to_be_in_viewport(ratio=1)
    assert tabs.bounding_box() == baseline
    page.mouse.wheel(0, -50)
    expect(tabs).to_be_in_viewport(ratio=1)
    for offset, count in [(50, 100), (100, 105)]:
        with page.expect_request(
            lambda request, offset=offset: (
                "/api/downloads?" in request.url and f"offset={offset}" in request.url
            )
        ):
            rows.last.scroll_into_view_if_needed()
        indicator = page.get_by_role("status", name="Loading more tracks", exact=True)
        expect(indicator).to_be_visible()
        expect(rows).to_have_count(offset)
        assert indicator.bounding_box()["height"] <= 44
        expect(page.get_by_role("combobox", name="Search tracks", exact=True)).to_be_enabled()
        expect(page.get_by_role("button", name="Toggle track filters", exact=True)).to_be_enabled()
        route, payload = held.pop(0)
        route.fulfill(json=payload)
        expect(rows).to_have_count(count)
        expect(indicator).to_have_count(0)
    rows.last.scroll_into_view_if_needed()
    expect(rows.last).to_contain_text("Discovery 105")
    # A live snapshot can refresh the first page while the screen mounts.
    assert list(dict.fromkeys(offsets)) == [0, 50, 100]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def check_history_filters(page):
    resize_and_settle(page, 1440, 900)
    # Crossing the breakpoint remounts the list and replaces the mobile search input.
    expect(page.locator(".mobile-body")).to_have_count(0)
    expect(page.locator(".downloads-list .track-row")).to_have_count(1)
    search = page.get_by_role("combobox", name="Search tracks", exact=True)
    expect(search).to_be_enabled()
    search.fill("Maker")
    expect(search).to_have_value("Maker")
    with page.expect_response(
        lambda response: "/api/downloads?tab=history" in response.url and "artists=" in response.url
    ) as filtered:
        page.get_by_role("option", name="Maker", exact=True).click()
    assert filtered.value.ok
    expect(page.locator(".downloads-list .track-row")).to_have_count(1)
    page.get_by_role("button", name="Filter genres", exact=True).click()
    unset = page.get_by_role("option", name="Unset", exact=True)
    expect(unset).to_be_visible()
    expect(unset.locator("[data-genre-tag]")).to_have_count(0)
    page.keyboard.press("Escape")
    page.get_by_role("tab", name="Queue", exact=True).click()
    expect(page.get_by_role("button", name="Reset", exact=True)).to_have_count(0)
    page.get_by_role("tab", name="History", exact=True).click()
    expect(page.get_by_role("button", name="Reset", exact=True)).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 900})
    page.reload()
    expect(page.get_by_role("button", name="Reset", exact=True)).to_be_visible()


@pytest.fixture
def download_check_page(download_page, tmp_path, monkeypatch):
    from crate_digger.integrations.beets.plugin import Beets
    from crate_digger.integrations.streamrip.plugin import Streamrip
    from crate_digger.integrations.tidal.plugin import Tidal

    page, services, _ = download_page
    folder = tmp_path / "downloads"
    folder.mkdir()
    services.config.acquisition.enabled = False
    services.config.importers["beets"].library = folder
    services.config.importers["beets"].python = Path(sys.executable)
    services.config._path.write_text(
        yaml.safe_dump(services.config.model_dump(mode="json", serialize_as_any=True))
    )
    calls = []
    monkeypatch.setattr(
        Tidal, "download_session", lambda _: {"access_token": "fixture-access", "user_id": "42"}
    )

    def streamrip(self, session):
        calls.append("streamrip")
        assert session["access_token"] == "fixture-access"
        return "Streamrip is ready."

    original = Beets.check

    def location(self):
        calls.append("location")
        return original(self)

    monkeypatch.setattr(Streamrip, "check_session", streamrip)
    monkeypatch.setattr(Beets, "check", location)
    return page, services, folder, calls


def test_download_location_has_one_combined_connection_check(download_check_page, tmp_path):
    page, services, folder, calls = download_check_page
    page.set_viewport_size({"width": 1440, "height": 1000})
    page.goto("http://crate.test/?view=downloads#token=fixture")
    # Disabled downloads redirect to Connections. Enabling them reveals the real navigation.
    toggle = page.get_by_role("switch", name="Enable Downloads", exact=True)
    nav = page.get_by_role("button", name="Downloads", exact=True)
    expect(toggle).not_to_be_checked()
    expect(nav).to_have_count(0)
    toggle.check()
    expect(nav).to_be_visible()
    field = page.get_by_label("Download location", exact=True)
    expect(field).to_have_value(str(folder))
    button = page.get_by_role("button", name="Test Downloads connection", exact=True)
    destination = tmp_path / "finished"
    destination.mkdir()
    field.fill(str(destination))
    with services.operation_lock:
        button.click()
        expect(button).to_have_attribute("data-test-status", "done")
    assert services.config.importers["beets"].library == destination
    assert sorted(calls) == ["location", "streamrip"]
    assert list(destination.iterdir()) == []

    def check_alignment(*, mobile=False):
        expect(field).to_be_visible()
        expect(button).to_be_visible()
        field_box = field.bounding_box()
        button_box = button.bounding_box()
        if mobile:
            assert button_box["y"] >= field_box["y"] + field_box["height"]
            assert button_box["height"] >= 44
            assert field_box["width"] > page.viewport_size["width"] / 2
        else:
            assert button_box["x"] >= field_box["x"] + field_box["width"]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    check_alignment()
    resize_and_settle(page, 390, 1000)
    page.get_by_role("button", name="Tidal settings", exact=True).click()
    page.get_by_role("button", name="Downloads settings", exact=True).click()
    expect(page.get_by_role("button", name="Sign in to Tidal", exact=True)).to_be_visible()
    check_alignment(mobile=True)
    resize_and_settle(page, 320, 568)
    check_alignment(mobile=True)
    field.fill(str(folder))
    expect(button).to_have_attribute("data-test-status", "idle")
    field.press("Enter")
    quality = page.get_by_role("radio", name="16/44.1 FLAC", exact=True)
    with page.expect_response(
        lambda r: r.request.method == "PATCH" and "/api/integrations/downloader/" in r.url
    ):
        quality.click()
    page.set_viewport_size({"width": 1440, "height": 1000})
    page.reload()
    expect(quality).to_be_checked()
    expect(toggle).to_be_checked()
    toggle.uncheck()
    expect(nav).to_have_count(0)
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_have_count(0)


def test_track_table_adapts_as_each_panel_closes(download_page):
    page, services, tid = download_page
    page.route(
        "**/api/queue?*",
        lambda route: route.fulfill(
            json={
                "items": [
                    {
                        "track_id": tid,
                        "title": "Liked Song",
                        "artist": "Maker",
                        "primary_genre": {"id": 1, "label": "House"},
                        "facts": {
                            "last_seen": "2026-10-20",
                            "dj_people": [{"person_id": i, "name": f"DJ {i}"} for i in range(1, 6)],
                        },
                    }
                ]
            }
        ),
    )
    page.set_viewport_size({"width": 1512, "height": 945})
    page.goto("http://crate.test/?view=queue#token=fixture")
    trigger = page.get_by_role("tab", name="New", exact=True)
    trigger.click()
    row = page.locator(".track-row").first
    expect(row).to_be_visible()
    # Match the roomy sidebars in the laptop layout before exercising each toggle.
    for handle, delta in [("#resize-nav", 96), ("#resize-detail", -32)]:
        bounds = page.locator(handle).bounding_box()
        x, y = bounds["x"] + bounds["width"] / 2, bounds["y"] + 60
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + delta, y, steps=5)
        page.mouse.up()
    right = "player"
    for toggle in [
        None,
        "Collapse library",
        "Expand library",
        f"Collapse {right}",
        "Collapse library",
    ]:
        if toggle:
            page.get_by_role("button", name=f"{toggle} sidebar", exact=True).click()
            opposite = "Expand" if toggle.startswith("Collapse") else "Collapse"
            expect(
                page.get_by_role("button", name=f"{opposite} {toggle.split()[1]} sidebar")
            ).to_be_visible()
        box = row.bounding_box()
        width = box["width"]
        assert box["height"] <= (96 if width <= 768 else 72)
        assert trigger.bounding_box()["height"] >= 28
        assert trigger.evaluate("""el => {
            const list = el.closest('[role=tablist]');
            return list.clientWidth >= list.scrollWidth && list.clientHeight >= list.scrollHeight;
        }""")
        expect(row.locator(".track-facts")).to_be_visible()
        expect(row.locator(".track-genre")).to_be_visible()
        if not toggle:
            assert width <= 768
        if width <= 1088:
            expect(row.locator(".dj-profile:visible")).to_have_count(2)
            expect(row.locator(".compact-portrait-count")).to_have_text("+3")
        assert row.locator(".track-providers").is_visible() == (width > 832)
        date = row.locator(".last-seen")
        expect(date).to_have_text("20 Oct 2026")
        expect(date).to_be_visible()
        if width <= 768:
            portraits = row.locator(".track-facts").bounding_box()
            assert date.bounding_box()["y"] >= portraits["y"] + portraits["height"]
            title = row.locator(".track-title").bounding_box()
            assert row.locator(".track-genre").bounding_box()["y"] >= title["y"] + title["height"]
        expect(row.locator(".review-actions")).to_be_visible()
        assert row.evaluate("el => el.scrollWidth <= el.clientWidth")

    resize_and_settle(page, 2560, 1376)
    page.get_by_role("button", name="Expand library sidebar").click()
    page.get_by_role("button", name=f"Expand {right} sidebar").click()
    sets = row.locator(".latest-set")
    expect(sets).to_be_visible()
    assert (
        abs(row.locator(".track-title").bounding_box()["width"] - sets.bounding_box()["width"]) < 1
    )
