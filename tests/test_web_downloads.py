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
from web_helpers import fulfil_web_asset, fulfil_web_response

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


@pytest.mark.parametrize("width", [1280, 390])
def test_on_deck_history_and_progress_sidebar(download_page, width):
    page, services, tid = download_page
    page.set_viewport_size({"width": width, "height": 900})
    page.goto("http://crate.test/?view=downloads#token=fixture")
    expect(page.get_by_role("tab", name="Queue", exact=True)).to_be_visible()
    expect(page.get_by_role("tab", name="History", exact=True)).to_be_visible()
    assert page.get_by_role("tab", name="Active", exact=True).count() == 0
    expect(page.get_by_text("Liked Song", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Download loaded tracks (1)")).to_have_count(0)
    services.downloads_add([tid], "initial")
    with services.db.read() as conn:
        job = conn.execute("SELECT id FROM download_jobs").fetchone()[0]
    page.reload()
    expect(page.get_by_role("region", name="Downloads overview")).to_contain_text("Queued")
    services.download_coordinator.stage(job, "download")
    page.reload()
    expect(page.get_by_label("Download stages")).to_contain_text("Downloading")
    # Shared run trace must never call the import stage "Importing sets".
    services.download_coordinator.stage(job, "import")
    page.reload()
    expect(page.get_by_label("Download stages")).to_contain_text("Importing and tagging")
    assert page.get_by_text("Importing sets", exact=True).count() == 0
    services.download_coordinator.update(job, status="succeeded")
    page.reload()
    expect(page.locator(".downloads-list .track-row")).to_have_count(0)
    page.get_by_role("tab", name="History", exact=True).click()
    expect(page.locator(".downloads-list .track-row")).to_have_count(1)
    assert page.get_by_role("button", name="Download again", exact=True).count() == 0


def test_background_progress_toast_uses_downloads_destination(download_page):
    page, services, tid = download_page
    job = services.downloads_add([tid], "initial")["items"][0]["job"]
    services.download_coordinator.stage(job["id"], "download")
    page.goto("http://crate.test/?view=people#token=fixture")
    expect(page.get_by_role("button", name="View downloads", exact=True)).to_be_visible()
    page.get_by_role("button", name="View downloads", exact=True).click()
    expect(page.get_by_role("tab", name="Queue", exact=True)).to_be_visible()
    expect(page.get_by_label("Download stages")).to_be_visible()


@pytest.mark.parametrize("width", [1800, 960, 390])
def test_downloads_uses_library_rows_filters_and_selection(download_page, width, tmp_path):
    page, _, _ = download_page
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="reduce")
    page.goto("http://crate.test/?view=downloads#token=fixture")
    expect(page.locator(".workspace-header h1")).to_have_text("Queue")
    expect(page.locator(".downloads-list .track-row")).to_have_count(1)
    expect(page.locator(".downloads-list .track-select")).to_contain_text("Liked Song")
    assert page.get_by_role("checkbox", name="Select Liked Song").count() == 0
    expect(page.get_by_role("button", name="Download loaded tracks (1)")).to_have_count(0)
    expect(page.locator("#date-heading")).to_have_text("Reviewed")
    page.get_by_role("combobox", name="Search tracks").fill("unmatched")
    page.get_by_role("option", name="Contains “unmatched”").click()
    expect(page.get_by_text("No tracks match your filters.", exact=True)).to_be_visible()
    expect(page.get_by_role("combobox", name="Search tracks", exact=True)).to_be_enabled()
    expect(page.get_by_role("button", name="Toggle track filters", exact=True)).to_be_enabled()
    page.get_by_role("button", name="Reset", exact=True).click()
    expect(page.locator(".downloads-list .track-row")).to_have_count(1)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    page.get_by_role("tab", name="History", exact=True).click()
    expect(page.locator(".empty-state h2")).to_have_count(0)
    expect(page.locator(".empty-state-mark")).to_be_visible()
    expect(page.locator(".empty-state p")).to_have_text("Your download history will appear here.")
    page.screenshot(path=str(tmp_path / f"downloads-{width}.png"), full_page=True)
    print(f"Screenshot: {tmp_path / f'downloads-{width}.png'}")


def test_downloads_hidden_when_disabled(download_page):
    page, services, _ = download_page
    services.config.acquisition.enabled = False
    page.goto("http://crate.test/?view=downloads#token=fixture")
    expect(page.get_by_role("button", name="Downloads", exact=True)).to_have_count(0)
    expect(page.get_by_role("switch", name="Enable Downloads", exact=True)).not_to_be_checked()


def test_download_toggle_updates_navigation_and_persists(download_page):
    page, services, _ = download_page
    services.config.acquisition.enabled = False
    page.goto("http://crate.test/?view=connections#token=fixture")
    toggle = page.get_by_role("switch", name="Enable Downloads", exact=True)
    expect(toggle).not_to_be_checked()
    toggle.check()
    expect(page.get_by_role("button", name="Downloads", exact=True)).to_be_visible()
    assert services.config.acquisition.enabled
    page.reload()
    expect(toggle).to_be_checked()
    toggle.uncheck()
    expect(page.get_by_role("button", name="Downloads", exact=True)).to_have_count(0)
    assert not services.config.acquisition.enabled


def test_connections_uses_one_tidal_sign_in(download_page):
    page, _, _ = download_page
    page.goto("http://crate.test/?view=connections#token=fixture")
    card = page.locator("fieldset").filter(
        has=page.get_by_role("heading", name="Downloads", exact=True)
    )
    expect(card).to_be_visible()
    expect(card.get_by_role("button", name="Sign in to Streamrip")).to_have_count(0)
    expect(card.get_by_role("button", name="Reconnect Streamrip")).to_have_count(0)
    expect(card.get_by_label("Saved Streamrip configuration")).to_have_count(0)
    expect(page.get_by_role("button", name="Sign in to Tidal", exact=True)).to_be_visible()


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("reduced", [False, True])
def test_download_tabs_restore_titles_and_shared_motion(download_page, width, reduced):
    page, _, _ = download_page
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    page.goto("http://crate.test/?view=downloads#token=fixture")
    tabs = page.get_by_role("tablist", name="Downloads", exact=True)
    expect(page.get_by_role("heading", level=1)).to_have_text("Queue")
    page.wait_for_function("!document.activeViewTransition")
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
    expect(page.get_by_role("heading", level=1)).to_have_text("History")
    if reduced:
        assert not frames
    else:
        assert {a["name"] for a in frames} == {"screen-in", "screen-out"}
        assert all(a["duration"] == 240 and a["easing"] == "linear" for a in frames)
    page.reload()
    expect(tabs.get_by_role("tab", name="History", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    expect(page.get_by_role("heading", level=1)).to_have_text("History")
    page.wait_for_function("!document.activeViewTransition")
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '700ms')")
    tabs.get_by_role("tab", name="Queue", exact=True).dispatch_event("mousedown", {"button": 0})
    expect(page.get_by_role("heading", level=1)).to_have_text("Queue")
    tabs.get_by_role("tab", name="History", exact=True).dispatch_event("mousedown", {"button": 0})
    expect(page.get_by_role("heading", level=1)).to_have_text("History")
    page.wait_for_function("!document.activeViewTransition")
    tabs.get_by_role("tab", name="Queue", exact=True).click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Queue")
    page.reload()
    expect(tabs.get_by_role("tab", name="Queue", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    expect(page.get_by_role("heading", level=1)).to_have_text("Queue")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [390, 1440])
def test_download_settings_are_one_section_with_named_quality(download_page, width):
    page, services, _ = download_page
    page.set_viewport_size({"width": width, "height": 1000})
    page.goto("http://crate.test/?view=connections#token=fixture")
    card = page.locator("fieldset").filter(
        has=page.get_by_role("heading", name="Downloads", exact=True)
    )
    expect(card.get_by_role("switch")).to_have_count(1)
    expect(page.get_by_role("heading", name="Streamrip", exact=True)).to_have_count(0)
    expect(page.get_by_role("heading", name="Beets", exact=True)).to_have_count(0)
    expect(page.get_by_label("Beets configuration", exact=True)).to_have_count(0)
    expect(page.get_by_label("Beets database", exact=True)).to_have_count(0)
    expect(
        card.get_by_text("Available quality depends on the track and your Tidal plan.", exact=True)
    ).to_have_count(0)
    expect(
        card.get_by_text("Where completed downloads are saved after tagging.", exact=True)
    ).to_have_count(0)
    quality = card.get_by_role("radiogroup", name="Streamrip quality", exact=True)
    expect(quality.get_by_role("radio")).to_have_text(
        ["256kbps AAC", "320kbps AAC", "16/44.1 FLAC", "24/44.1 FLAC"]
    )
    expect(quality.get_by_role("radio", name="320kbps AAC", exact=True)).to_be_checked()
    with page.expect_response(
        lambda r: r.request.method == "PATCH" and "/api/integrations/downloader/" in r.url
    ):
        quality.get_by_role("radio", name="16/44.1 FLAC", exact=True).click()
    assert services.config.downloaders["streamrip"].quality == 2
    expect(card.get_by_label("Download location", exact=True)).to_have_value(
        str(services.config.importers["beets"].library)
    )
    expect(card.get_by_role("button", name="Browse download location", exact=True)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.reload()
    expect(quality.get_by_role("radio", name="16/44.1 FLAC", exact=True)).to_be_checked()
    card.screenshot(path=str(services.db.path.parent / f"download-settings-{width}.png"))


@pytest.mark.parametrize("width", [1440, 390])
def test_download_tab_waits_for_list_and_cancels_superseded_navigation(download_page, width):
    page, _, _ = download_page
    page.set_viewport_size({"width": width, "height": 900})
    page.goto("http://crate.test/?view=downloads#token=fixture")
    expect(page.locator(".downloads-list .track-row")).to_have_count(1)
    page.wait_for_function("!document.activeViewTransition")
    held = []
    page.route("**/api/downloads?tab=history&**", lambda route: held.append(route))
    history = page.get_by_role("tab", name="History", exact=True)
    queue = page.get_by_role("tab", name="Queue", exact=True)
    history.dispatch_event("mousedown", {"button": 0})
    page.wait_for_timeout(150)
    assert held
    expect(page.get_by_role("heading", level=1)).to_have_text("Queue")
    expect(page.locator(".downloads-list .track-row")).to_have_count(1)
    queue.dispatch_event("mousedown", {"button": 0})
    held.pop().fulfill(json={"items": [], "total": 0})
    page.unroute("**/api/downloads?tab=history&**")
    page.wait_for_timeout(150)
    expect(queue).to_have_attribute("aria-selected", "true")
    history.click()
    expect(page.get_by_role("heading", level=1)).to_have_text("History")
    expect(page.locator(".downloads-list .empty-state")).to_be_visible()
    expect(page.locator(".downloads-list .track-row-skeleton")).to_have_count(0)


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("tab", ["queue", "history"])
def test_download_playback_queues_reviewed_tracks_in_list_order(download_page, width, tab):
    page, _, _ = download_page
    page.set_viewport_size({"width": width, "height": 900})
    tracks = [item(i) | {"verdict": "up", "review": "up"} for i in range(1, 5)]
    items = (
        tracks
        if tab == "queue"
        else [
            {
                "id": f"job-{t['track_id']}",
                "track_id": t["track_id"],
                "status": "succeeded",
                "detail": {},
                "track": t,
            }
            for t in tracks
        ]
    )
    page.route("**/api/downloads?*", lambda route: route.fulfill(json={"items": items, "total": 4}))
    for track in tracks:
        page.route(
            f"**/api/tracks/{track['track_id']}",
            lambda route, request, track=track: route.fulfill(json=track),
        )
    local_audio(page)
    page.goto(f"http://crate.test/?view=downloads&tab={tab}#token=fixture")
    page.get_by_role("button", name="Play Discovery 2", exact=True).click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    if width <= 850:
        page.locator(".mini-identity").click()
    page.get_by_role("button", name="Play queue", exact=True).click()
    drawer = page.get_by_role("dialog", name="Play queue", exact=True)
    expect(drawer.locator(".play-queue-track")).to_have_count(3)
    expect(drawer.locator(".play-queue-track").nth(1)).to_contain_text("Discovery 3")
    expect(drawer.locator(".play-queue-track").nth(2)).to_contain_text("Discovery 4")
    expect(drawer.get_by_role("button", name="Discovery 1 Producer", exact=True)).to_have_count(0)
    drawer.get_by_role("button", name="Discovery 3 Producer", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 3")
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    expect(drawer.get_by_role("button", name="Discovery 4 Producer", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    if width <= 850:
        page.locator("#close-detail").click()
    page.get_by_role("button", name="Listen", exact=True).click()
    if width <= 850:
        page.locator(".mini-identity").click()
    page.get_by_role("button", name="Next track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 4")
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    expect(page.get_by_role("button", name="Next track", exact=True)).to_be_disabled()


@pytest.mark.parametrize("width", [1440, 390])
def test_download_sidebar_matches_dig_and_queues_unloaded_pages(download_page, width, tmp_path):
    page, _, _ = download_page
    page.set_viewport_size({"width": width, "height": 1000})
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

    page.route("**/api/downloads?*", listing)
    page.route("**/api/downloads", submit)
    page.goto("http://crate.test/?view=downloads#token=fixture")
    panel = page.get_by_role("region", name="Downloads overview", exact=True)
    expect(panel.locator(".detail-heading h2")).to_have_text("Queue")
    expect(panel.get_by_role("button", name="Download progress", exact=True)).to_have_count(0)
    expect(panel.get_by_text("Reconnecting… Downloads continue.", exact=True)).to_have_count(0)
    expect(panel.locator(".hero-cover img")).to_have_count(4)
    page.wait_for_function("""() => [...document.querySelectorAll('.dig-mural .artwork')].every(tile => {
        const bounds = tile.getBoundingClientRect();
        return bounds.width > 50 && bounds.height > 50;
    })""")
    expect(panel.locator(".dig-run-counts > div").first).to_have_text("Tracks5")
    expect(panel.get_by_text("Active", exact=True)).to_have_count(0)
    button = panel.get_by_role("button", name="Download tracks", exact=True)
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
    page.screenshot(path=str(tmp_path / f"download-sidebar-{width}.png"), full_page=True)
    panel.get_by_role("button", name="Download tracks", exact=True).click()
    expect(panel.get_by_role("button", name="Download tracks", exact=True)).to_be_enabled()
    assert submitted == [[1, 2, 3, 4, 5]]
    page.get_by_role("tab", name="History", exact=True).click()
    expect(panel.locator(".detail-heading h2")).to_have_text("History")
    expect(panel.get_by_role("button", name="Download tracks", exact=True)).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_download_toggle_remains_available_during_background_work(download_page):
    page, services, _ = download_page
    services.config.acquisition.enabled = False
    page.goto("http://crate.test/?view=connections#token=fixture")
    toggle = page.get_by_role("switch", name="Enable Downloads", exact=True)
    expect(toggle).not_to_be_checked()
    with services.operation_lock:
        toggle.check()
        expect(page.get_by_role("button", name="Downloads", exact=True)).to_be_visible()
        assert services.config.acquisition.enabled
        toggle.uncheck()
        expect(page.get_by_role("button", name="Downloads", exact=True)).to_have_count(0)
        assert not services.config.acquisition.enabled
        expect(page.locator('[data-slot="toast"][data-type="error"]')).to_have_count(0)


@pytest.mark.parametrize("width", [1440, 390])
def test_download_count_uses_skeleton_while_loading(download_page, width):
    page, _, _ = download_page
    page.set_viewport_size({"width": width, "height": 900})
    held = []
    page.route("**/api/downloads?*", lambda route: held.append(route))
    page.goto("http://crate.test/?view=downloads#token=fixture")
    panel = page.get_by_role("region", name="Downloads overview", exact=True)
    expect(panel.get_by_label("Loading track count")).to_be_visible()
    expect(page.get_by_role("combobox", name="Search tracks", exact=True)).to_be_disabled()
    expect(page.get_by_role("button", name="Toggle track filters", exact=True)).to_be_disabled()
    expect(panel.locator(".dig-run-counts dt")).to_have_text("")
    expect(panel.get_by_text("Active", exact=True)).to_have_count(0)
    assert held
    held.pop().fulfill(json={"items": [], "total": 0})
    expect(panel.get_by_label("Loading track count")).to_have_count(0)
    expect(panel.locator(".dig-run-counts dd")).to_have_text("0")


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("tab", ["queue", "history"])
def test_download_lists_automatically_load_all_pages(download_page, width, tab):
    page, _, _ = download_page
    page.set_viewport_size({"width": width, "height": 900})
    offsets = []
    held = []
    tracks = [item(i) | {"downloadable": True} for i in range(1, 106)]

    def listing(route):
        query = parse_qs(urlsplit(route.request.url).query)
        offset = int(query["offset"][0])
        offsets.append(offset)
        items = tracks[offset : offset + 50]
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
        payload = {"items": items, "total": len(tracks)}
        if offset:
            held.append((route, payload))
        else:
            route.fulfill(json=payload)

    page.route("**/api/downloads?*", listing)
    page.goto(f"http://crate.test/?view=downloads&tab={tab}#token=fixture")
    rows = page.locator(".downloads-list .track-row")
    expect(rows).to_have_count(50)
    for offset, count in [(50, 100), (100, 105)]:
        with page.expect_request(
            lambda request, offset=offset: (
                "/api/downloads?" in request.url and f"offset={offset}" in request.url
            )
        ):
            rows.last.scroll_into_view_if_needed()
        expect(page.locator(".downloads-list .track-row-skeleton").first).to_be_visible()
        expect(page.get_by_role("combobox", name="Search tracks", exact=True)).to_be_enabled()
        expect(page.get_by_role("button", name="Toggle track filters", exact=True)).to_be_enabled()
        route, payload = held.pop(0)
        route.fulfill(json=payload)
        expect(rows).to_have_count(count)
    rows.last.scroll_into_view_if_needed()
    expect(rows.last).to_contain_text("Discovery 105")
    # A live snapshot can refresh the first page while the screen mounts.
    assert list(dict.fromkeys(offsets)) == [0, 50, 100]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("tab", ["queue", "history"])
def test_empty_download_lists_disable_search_and_filters(download_page, width, tab):
    page, _, _ = download_page
    page.set_viewport_size({"width": width, "height": 900})
    page.route("**/api/downloads?*", lambda route: route.fulfill(json={"items": [], "total": 0}))
    page.goto(f"http://crate.test/?view=downloads&tab={tab}#token=fixture")
    expect(page.locator(".downloads-list .empty-state")).to_be_visible()
    expect(page.get_by_role("combobox", name="Search tracks", exact=True)).to_be_disabled()
    expect(page.get_by_role("button", name="Toggle track filters", exact=True)).to_be_disabled()


@pytest.mark.parametrize("width", [1440, 390])
def test_download_history_has_independent_shared_filters(download_page, width):
    page, services, tid = download_page
    job = services.downloads_add([tid], "history-filter")["items"][0]["job"]
    services.download_coordinator.update(job["id"], status="succeeded")
    page.set_viewport_size({"width": width, "height": 900})
    page.goto("http://crate.test/?view=downloads&tab=history#token=fixture")
    search = page.get_by_role("combobox", name="Search tracks", exact=True)
    expect(search).to_be_enabled()
    search.fill("Maker")
    with page.expect_response(
        lambda response: "/api/downloads?tab=history" in response.url and "artists=" in response.url
    ) as filtered:
        page.get_by_role("option", name="Maker", exact=True).click()
    assert filtered.value.ok
    expect(page.locator(".downloads-list .track-row")).to_have_count(1)
    page.get_by_role("button", name="Filter genres", exact=True).click()
    expect(page.get_by_role("option", name="Unset", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    page.get_by_role("tab", name="Queue", exact=True).click()
    expect(page.get_by_role("button", name="Reset", exact=True)).to_have_count(0)
    page.get_by_role("tab", name="History", exact=True).click()
    expect(page.get_by_role("button", name="Reset", exact=True)).to_be_visible()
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


@pytest.mark.parametrize("width", [390, 1440])
def test_download_location_has_one_combined_connection_check(download_check_page, tmp_path, width):
    page, services, folder, calls = download_check_page
    page.set_viewport_size({"width": width, "height": 1000})
    page.goto("http://crate.test/?view=connections#token=fixture")
    field = page.get_by_label("Download location", exact=True)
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
    assert button.bounding_box()["x"] >= field.bounding_box()["x"] + field.bounding_box()["width"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    field.fill(str(folder))
    expect(button).to_have_attribute("data-test-status", "idle")
    field.press("Enter")


@pytest.mark.parametrize("failure", ["streamrip", "location"])
def test_download_connection_check_requires_both_parts(download_check_page, monkeypatch, failure):
    from crate_digger.integrations.beets import plugin as beets
    from crate_digger.integrations.streamrip.plugin import Streamrip

    page, _, _, _ = download_check_page

    def fail(*args, **kwargs):
        raise ValueError("Streamrip runtime unavailable.")

    if failure == "streamrip":
        monkeypatch.setattr(Streamrip, "check_session", fail)
    else:

        def denied(*args, **kwargs):
            raise PermissionError()

        monkeypatch.setattr(beets, "NamedTemporaryFile", denied)
    page.goto("http://crate.test/?view=connections#token=fixture")
    button = page.get_by_role("button", name="Test Downloads connection", exact=True)
    button.click()
    expect(button).to_have_attribute("data-test-status", "failed")
    error = page.locator('[data-slot="toast"][data-type="error"]')
    expect(error).to_contain_text(
        "Streamrip runtime unavailable" if failure == "streamrip" else "not writable"
    )


@pytest.mark.parametrize("width", [390, 1440])
def test_download_trace_describes_recorded_results(download_page, width):
    page, services, tid = download_page
    job = services.downloads_add([tid], "trace")["items"][0]["job"]
    audio = {"size": 8100000, "duration": 201, "codec_name": "aac", "sample_rate": "44100"}
    services.download_coordinator.update(
        job["id"],
        status="succeeded",
        stage="verify_import",
        detail={
            "stages": {
                key: {"status": "done"}
                for key in ("download", "verify_download", "import", "verify_import")
            },
            "download": {"provider": "tidal"},
            "verify_download": audio,
            "import": {"path": "/music/PIRAPUS - EVERYNITE.m4a", "genre": {"label": "Drum & Bass"}},
            "verify_import": audio,
        },
    )
    page.set_viewport_size({"width": width, "height": 1000})
    page.goto("http://crate.test/?view=downloads&tab=history#token=fixture")
    page.locator(".downloads-list .track-select").click()
    trace = page.get_by_label("Download stages", exact=True)
    expect(trace).to_be_visible()
    for stage in ("Downloaded", "Checked audio", "Imported and tagged", "Checked library file"):
        trace.get_by_role("button", name=stage, exact=True).click()
    expect(trace).to_contain_text("Received audio from Tidal · 8.1 MB")
    expect(trace).to_contain_text("AAC · 44.1 kHz · 8.1 MB · 3:21")
    expect(trace).to_contain_text("Genre: Drum & Bass. Saved to /music/PIRAPUS - EVERYNITE.m4a")
    expect(trace).to_contain_text("Saved file verified at the download location")
    expect(trace).not_to_contain_text("No item details")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize("status", ["running", "succeeded", "failed"])
def test_download_activity_shares_the_download_trace(download_page, width, status):
    page, services, tid = download_page
    job = services.downloads_add([tid], "activity-trace")["items"][0]["job"]
    services.download_coordinator.update(
        job["id"],
        status=status,
        stage="verify_import",
        error="Final verification failed" if status == "failed" else None,
        detail={
            "stages": {
                "import": {"status": "done"},
                "verify_import": {"status": "running" if status == "running" else "done"},
            },
            "import": {"path": "/music/Artist - Song.m4a", "genre": {"label": "Drum & Bass"}},
        },
    )
    requests = []
    page.on("request", lambda request: requests.append(urlsplit(request.url).path))
    page.set_viewport_size({"width": width, "height": 1000})
    page.goto("http://crate.test/?view=activity#token=fixture")
    page.get_by_role("button", name="Details for Download · Maker — Liked Song", exact=True).click()
    trace = page.get_by_label("Download stages", exact=True)
    expect(trace).to_be_visible()
    trace.get_by_role("button", name="Imported and tagged", exact=True).click()
    expect(trace).to_contain_text("Genre: Drum & Bass. Saved to /music/Artist - Song.m4a")
    if status == "failed":
        expect(
            trace.get_by_role("button", name="Failed to check library file", exact=True)
        ).to_be_visible()
        trace.get_by_role("button", name="Technical details", exact=True).click()
        expect(trace).to_contain_text("Final verification failed")
    assert not any(path.startswith("/api/runs/") and path.endswith("/events") for path in requests)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("tab", ["New", "Reviewed", "Queue", "History"])
def test_track_table_adapts_as_each_panel_closes(download_page, tab, tmp_path):
    page, services, tid = download_page
    listening = tab in {"New", "Reviewed"}
    if tab == "History":
        job = services.downloads_add([tid], "initial")["items"][0]["job"]
        services.download_coordinator.update(job["id"], status="succeeded")
    if tab == "New":
        page.route(
            "**/api/queue?*",
            lambda route: route.fulfill(
                json={
                    "items": [
                        {
                            "track_id": tid,
                            "title": "Liked Song",
                            "artist": "Maker",
                            "facts": {
                                "dj_people": [
                                    {"person_id": i, "name": f"DJ {i}"} for i in range(1, 6)
                                ]
                            },
                        }
                    ]
                }
            ),
        )
    page.set_viewport_size({"width": 1512, "height": 945})
    view = "queue" if listening else "downloads"
    page.goto(f"http://crate.test/?view={view}#token=fixture")
    trigger = page.get_by_role("tab", name=tab, exact=True)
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
    right = "player" if listening else "downloads"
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
        assert row.bounding_box()["height"] <= 72
        assert trigger.bounding_box()["height"] >= 28
        assert trigger.evaluate("""el => {
            const list = el.closest('[role=tablist]');
            return list.clientWidth >= list.scrollWidth && list.clientHeight >= list.scrollHeight;
        }""")
        expect(row.locator(".track-facts")).to_be_visible()
        expect(row.locator(".track-genre")).to_be_visible()
        width = row.evaluate("el => el.offsetWidth")
        if not toggle:
            assert width <= 768
            page.screenshot(path=str(tmp_path / f"{tab}-panels-open.png"))
        if tab == "New" and width <= 1088:
            expect(row.locator(".dj-profile:visible")).to_have_count(2)
            expect(row.locator(".compact-portrait-count")).to_have_text("+3")
        assert row.locator(".track-providers").is_visible() == (width > 832)
        assert row.locator(".last-seen").is_visible() == (width > 768)
        if listening:
            assert row.locator(".review-actions").is_visible() == (width > 928)
        assert row.evaluate("el => el.scrollWidth <= el.clientWidth")

    page.set_viewport_size({"width": 2560, "height": 1376})
    page.get_by_role("button", name="Expand library sidebar").click()
    page.get_by_role("button", name=f"Expand {right} sidebar").click()
    sets = row.locator(".latest-set")
    expect(sets).to_be_visible()
    assert (
        abs(row.locator(".track-title").bounding_box()["width"] - sets.bounding_box()["width"]) < 1
    )
