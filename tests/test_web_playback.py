"""Native playback controls using generated local audio, without provider calls."""

import io
import re
import wave

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app


def item(track_id=1):
    return {
        "track_id": track_id,
        "artist": "Producer",
        "title": f"Discovery {track_id}",
        "facts": {},
        "links": [{"provider": "tidal", "url": "https://tidal.com/track/7"}],
    }


class PlaybackCalls(list[str]):
    def __init__(self):
        super().__init__()
        self.preparations: list[str] = []


def local_audio(page, source=None):
    audio_bytes = io.BytesIO()
    with wave.open(audio_bytes, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\0\0" * 8000 * 75)
    calls = PlaybackCalls()

    def relay(route):
        calls.append(route.request.method)
        if route.request.method == "POST":
            path = route.request.url.split("crate.test")[1].split("?")[0]
            calls.preparations.append(path)
            route.fulfill(
                json={"url": path}
                if source is None
                else {
                    "url": path + f"?provider={source}",
                    "provider": source,
                    "label": "Beatport" if source == "beatport" else "Tidal",
                    "mode": "preview" if source == "beatport" else "full",
                }
            )
        else:
            data = audio_bytes.getvalue()
            requested = route.request.headers.get("range")
            start = int(requested.split("=")[1].split("-")[0]) if requested else 0
            headers = {"Accept-Ranges": "bytes"}
            if requested:
                headers["Content-Range"] = f"bytes {start}-{len(data) - 1}/{len(data)}"
            route.fulfill(
                status=206 if requested else 200,
                body=data[start:],
                content_type="audio/wav",
                headers=headers,
            )

    page.route("**/api/tracks/*/playback*", relay)
    return calls


@pytest.fixture(params=["chromium", "firefox"])
def refresh_page(web_playwright, request):
    options = (
        {"firefox_user_prefs": {"media.autoplay.default": 0}} if request.param == "firefox" else {}
    )
    browser = getattr(web_playwright, request.param).launch(**options)
    try:
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.emulate_media(reduced_motion="reduce")
        yield page
    finally:
        browser.close()


@pytest.mark.parametrize("mode", ["playing", "paused", "blocked", "in_queue"])
def test_refresh_restores_track_and_position(refresh_page, mode):
    page = refresh_page
    open_app(page, queue={"items": [item(), item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    calls = local_audio(page)
    page.get_by_role("button", name="Play Discovery 2", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    page.locator("audio").evaluate("node => node.currentTime = 24")
    page.wait_for_function("document.querySelector('audio').currentTime >= 24")
    if mode == "paused":
        page.get_by_role("button", name="Pause", exact=True).click()
    if mode == "blocked":
        page.add_init_script("""
            const play = HTMLMediaElement.prototype.play;
            HTMLMediaElement.prototype.play = function () {
                if (!window.allowPlayback)
                    return Promise.reject(new DOMException('Blocked', 'NotAllowedError'));
                return play.call(this);
            };
        """)
    # Restore even when the track no longer belongs to the visible queue.
    if mode != "in_queue":
        page.route("**/api/queue?*", lambda route: route.fulfill(json={"items": [item()]}))
    held = []

    def hold_preparation(route):
        if route.request.method == "POST":
            held.append(route)
        else:
            route.fallback()

    page.route("**/api/tracks/2/playback*", hold_preparation)
    with page.expect_request("**/api/tracks/2/playback*"):
        page.reload()
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    seek = page.get_by_role("slider", name="Playback position")
    expect(seek).to_be_disabled()
    expect(seek).to_have_attribute("aria-valuenow", "0")
    assert page.locator(".playback-progress [data-slot=slider-range]").bounding_box()["width"] == 0
    page.unroute("**/api/tracks/2/playback*", hold_preparation)
    for route in held:
        route.fallback()
    if mode == "paused":
        page.wait_for_function("""() => {
            const audio = document.querySelector("audio");
            return audio.paused && audio.duration > 0 && audio.currentTime >= 24;
        }""")
    if mode == "blocked":
        expect(page.locator(".audio-player")).to_have_attribute("data-error", "false")
        expect(page.get_by_role("button", name="Play", exact=True)).to_be_enabled()
        page.wait_for_function("""() => {
            const audio = document.querySelector('audio');
            return audio.paused && audio.duration > 0 && audio.currentTime >= 24;
        }""")
        expect(page.get_by_role("slider", name="Playback position")).to_be_enabled()
        page.evaluate("window.allowPlayback = true")
    if mode in {"paused", "blocked"}:
        assert page.locator("audio").evaluate("node => node.paused")
        if mode == "paused":
            assert calls.preparations.count("/api/tracks/2/playback") == 2, calls.preparations
            expect(seek).to_be_enabled()
        page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function("""() => {
        const audio = document.querySelector('audio');
        return !audio.paused && audio.currentTime >= 24 && audio.currentTime < 30;
    }""")
    # Preparing the next track is independent of restoring this track exactly once.
    assert calls.preparations.count("/api/tracks/2/playback") == 2, calls.preparations
    if mode == "in_queue":
        previous = page.get_by_role("button", name="Previous track", exact=True)
        # Refresh restores the current song, not an inferred queue history.
        expect(previous).to_be_disabled()


@pytest.mark.parametrize(
    "saved",
    [
        "broken json",
        '{"trackId":-1,"time":12,"playing":true}',
        '{"trackId":99,"time":12,"playing":true}',
    ],
)
def test_refresh_ignores_invalid_or_missing_saved_track(browser_page, saved):
    page = browser_page
    open_app(page, queue={"items": [item()]})
    page.route("**/api/tracks/99", lambda route: route.fulfill(status=404, json={"detail": "Gone"}))
    page.evaluate("value => sessionStorage.setItem('crate-digger-playback', value)", saved)
    page.reload()
    expect(page.locator("#playing strong")).to_have_text("Discovery 1")
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_enabled()


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("reviewed", [False, True])
def test_player_title_returns_to_selected_recommendation(browser_page, width, reviewed):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    open_app(page, queue={"items": [item(), item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    page.locator(".row-details" if width <= 850 else ".track-select").nth(1).click()
    if width <= 850:
        page.locator("#close-detail").click()
    if reviewed:
        reviewed_track = {**item(), "verdict": "up"}
        page.route("**/api/tracks/1", lambda route: route.fulfill(json=reviewed_track))
        page.route(
            "**/api/tracks/reviewed?*",
            lambda route: route.fulfill(json={"items": [reviewed_track], "total": 1}),
        )
        page.reload()
        page.wait_for_selector("#playing strong")
    page.get_by_role("button", name="Settings", exact=True).click()
    if width <= 850:
        page.get_by_role("button", name="Now playing: Discovery 1", exact=True).click()
        now_playing = page.get_by_role("dialog", name="Now playing")
        expect(now_playing).to_be_visible()
        expect(now_playing.get_by_role("heading", name="Discovery 1", exact=True)).to_be_visible()
        return
    page.locator("#playing button").click()
    target = "reviewed" if reviewed else "queue"
    expect(page).to_have_url(re.compile(f"view={target}"))
    expect(page.locator('.track-row.selected [data-track-id="1"]')).to_have_count(1)
    if width > 850:
        expect(page.locator("#detail-heading h2")).to_have_text("Discovery 1")


@pytest.mark.parametrize("width", [1440, 390])
def test_highlighting_preserves_audio_until_double_click_or_play(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    open_app(page, queue={"items": [item(), item(2), item(3)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    page.route("**/api/tracks/3", lambda route: route.fulfill(json=item(3)))
    calls = local_audio(page)
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0.2")
    page.evaluate("window.savedAudio = document.querySelector('audio')")
    page.locator(".row-details" if width <= 850 else ".track-select").nth(1).click()
    expect(page.locator("#detail-heading h2")).to_have_text("Discovery 2")
    if width > 850:
        expect(page.locator("#playing strong")).to_have_text("Discovery 1")
    expect(page.locator('.track-row.selected [data-track-id="2"]')).to_have_count(1)
    assert page.locator("audio").evaluate(
        "node => node === window.savedAudio && !node.paused && node.currentTime > 0.2"
    )
    assert calls.preparations.count("/api/tracks/1/playback") == 1
    if width <= 850:
        page.locator("#close-detail").click()
    page.mouse.move(0, 0)
    playing = page.locator(".track-row").first.locator(".track-number")
    expect(playing).to_have_attribute("data-playing", "true")
    expect(playing.locator(".track-play")).to_have_css("opacity", "1")
    expect(playing.locator(".track-position")).to_have_css("opacity", "0")
    expect(page.locator(".track-row").nth(1).locator(".track-number")).to_have_attribute(
        "data-playing", "false"
    )
    if width <= 850:
        page.locator('[data-track-id="3"]').click()
    else:
        page.locator('[data-track-id="3"]').dblclick()
    if width > 850:
        expect(page.locator("#detail-heading h2")).to_have_text("Discovery 3")
    expect(page.locator("#playing strong")).to_have_text("Discovery 3")
    page.wait_for_function("""() => {
        const audio = document.querySelector('audio');
        return audio.getAttribute('src') === '/api/tracks/3/playback' && !audio.paused;
    }""")
    expect(page.locator(".track-row").first.locator(".track-number")).to_have_attribute(
        "data-playing", "false"
    )
    expect(page.locator(".track-row").nth(2).locator(".track-number")).to_have_attribute(
        "data-playing", "true"
    )
    assert page.evaluate("window.savedAudio === document.querySelector('audio')")
    assert calls.preparations.count("/api/tracks/3/playback") == 1
    if width > 850:
        row = page.locator(".track-row").nth(1)
        row.hover()
        row.get_by_role("button", name="Play Discovery 2", exact=True).click()
        expect(page.locator("#playing strong")).to_have_text("Discovery 2")
        page.wait_for_function("""() => {
            const audio = document.querySelector('audio');
            return (audio.getAttribute('src') === '/api/tracks/2/playback' ||
                audio.src.startsWith('blob:')) && !audio.paused;
        }""")
        assert calls.preparations.count("/api/tracks/2/playback") == 2


def test_row_play_icon_starts_selected_and_other_tracks(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1900, "height": 1000})
    open_app(page, queue={"items": [item(), item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    calls = local_audio(page)
    first = page.locator(".track-row").first
    first.hover()
    expect(first.locator(".track-play")).to_have_attribute("fill", "none")
    first.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    pause = first.get_by_role("button", name="Pause Discovery 1", exact=True)
    expect(pause.locator("svg")).to_have_class("lucide lucide-pause track-play text-foreground")
    pause.click()
    page.wait_for_function("document.querySelector('audio').paused")
    expect(first.locator(".track-number")).to_have_attribute("data-playing", "false")
    page.mouse.move(0, 0)
    expect(first.locator(".track-position")).to_have_css("opacity", "1")
    expect(first.locator(".track-play")).to_have_css("opacity", "0")
    first.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    second = page.locator(".track-row").nth(1)
    second.hover()
    second.get_by_role("button", name="Play Discovery 2", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    page.wait_for_function("""() => {
        const audio = document.querySelector('audio');
        return (audio.getAttribute('src') === '/api/tracks/2/playback' ||
                audio.src.startsWith('blob:')) && !audio.paused;
    }""")
    assert calls.count("POST") == 2


@pytest.mark.parametrize("width", [1440, 390])
def test_owned_player_uses_detail_date_and_ignores_review_shortcuts(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    calls = open_app(page, queue={"items": [item(), item(2)]})
    page.route(
        "**/api/tracks/2",
        lambda route: route.fulfill(json={**item(2), "owned": True, "date_added": "2026-09-01"}),
    )
    local_audio(page)
    page.locator(".track-select" if width <= 850 else ".track-number").first.click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    page.locator(".track-select" if width <= 850 else ".track-number").nth(1).click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    if width == 390:
        page.locator(".mini-identity").click()
    actions = page.locator("#detail-actions")
    expect(actions.locator(".review-actions")).to_have_count(0)
    indicator = actions.get_by_role("img", name="Added to rekordbox: 1 Sept 2026")
    expect(indicator).to_be_visible()
    status = indicator.bounding_box()
    if width > 850:
        footer = page.locator(".player").bounding_box()
        provider = page.locator(".player .player-provider-link").bounding_box()
        left_inset = provider["x"] - footer["x"]
        right_inset = footer["x"] + footer["width"] - status["x"] - status["width"]
        assert abs(left_inset - right_inset) < 1
    page.add_style_tag(content="main::-webkit-scrollbar { width: 19px; }")
    page.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )
    assert indicator.bounding_box() == status
    indicator.focus()
    expect(page.locator('[role="tooltip"]:not([data-state="closed"])')).to_contain_text(
        "Added to rekordbox: 1 Sept 2026"
    )
    page.keyboard.press("Escape")
    for key in ("l", "s", "d"):
        page.keyboard.press(key)
    assert not [call for call in calls if call[1].endswith("/review")]
    page.get_by_role("button", name="Previous track", exact=True).click()
    expect(actions.locator(".review-actions button")).to_have_count(3)
    expect(actions.locator(".collection-status")).to_have_count(0)


@pytest.mark.parametrize("width", [1800, 1512, 1440, 1280, 1150])
def test_volume_control_changes_audio_and_preserves_level_between_tracks(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    dated_track = {**item(), "facts": {"last_seen": "2026-10-23"}}
    open_app(page, queue={"items": [dated_track, item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    local_audio(page)
    control = page.get_by_role("group", name="Volume control")
    slider = control.get_by_role("slider", name="Volume", exact=True)
    bar = control.locator('[data-slot="slider"]')
    reviews = page.locator(".player-tools .review-actions")
    bounds, review_bounds = bar.bounding_box(), reviews.bounding_box()
    assert bounds["width"] < review_bounds["width"]
    assert review_bounds["x"] - bounds["x"] - bounds["width"] >= 12
    if width > 1600:
        date_bounds = page.locator(".track-row .last-seen").first.evaluate(
            """node => {
                const { x, width } = node.getBoundingClientRect();
                return { x, width };
            }"""
        )
        assert abs(bounds["x"] - date_bounds["x"] + 4) <= 1
        assert abs(bounds["width"] - date_bounds["width"]) <= 1
    icon_bounds = control.locator("button svg").bounding_box()
    assert (
        abs((bounds["y"] + bounds["height"] / 2) - (icon_bounds["y"] + icon_bounds["height"] / 2))
        < 1
    )
    assert bounds["width"] >= 44
    assert 6 <= bounds["x"] - icon_bounds["x"] - icon_bounds["width"] <= 12
    footer = page.locator(".player").bounding_box()
    assert footer["y"] <= bounds["y"]
    assert bounds["y"] + bounds["height"] <= footer["y"] + footer["height"]
    assert page.locator(".player-content").evaluate("node => node.scrollWidth <= node.clientWidth")
    for toggle in ["#toggle-nav", "#toggle-detail", "#toggle-nav", "#toggle-detail"]:
        page.locator(toggle).click()
        expect(control).to_be_visible()
        assert control.evaluate("""el => {
            const icon = el.querySelector('button').getBoundingClientRect();
            const rail = el.querySelector('[data-slot="slider"]').getBoundingClientRect();
            return Math.abs(icon.y + icon.height / 2 - rail.y - rail.height / 2) < 1
                && rail.width >= 40;
        }""")
    bounds = bar.bounding_box()
    page.mouse.move(0, 0)
    expect(slider).to_have_css("opacity", "0")
    page.mouse.move(bounds["x"] + bounds["width"] / 2, bounds["y"] + bounds["height"] / 2)
    expect(slider).to_have_css("opacity", "1")
    assert page.locator("audio").evaluate("node => node.volume") == 1
    slider.focus()
    slider.press("Home")
    expect(control.get_by_role("button", name="Unmute", exact=True)).to_be_visible()
    expect(control.locator(".lucide-volume-x")).to_have_count(1)
    assert page.locator("audio").evaluate("node => node.volume") == 0
    slider.press("ArrowRight")
    expect(control.locator(".lucide-volume")).to_have_count(1)
    slider.press("End")
    expect(control.locator(".lucide-volume-2")).to_have_count(1)
    slider.press("Home")
    for _ in range(50):
        slider.press("ArrowRight")
    expect(control.locator(".lucide-volume-1")).to_have_count(1)
    level = page.locator("audio").evaluate("node => node.volume")
    assert 0.4 < level < 0.6
    control.get_by_role("button", name="Mute", exact=True).click()
    assert page.locator("audio").evaluate("node => node.muted")
    control.get_by_role("button", name="Unmute", exact=True).click()
    assert page.locator("audio").evaluate("node => !node.muted && node.volume") == level
    page.get_by_role("button", name="Next track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    assert page.locator("audio").evaluate("node => node.volume") == level


def test_volume_and_mute_are_restored_after_reload(browser_page):
    page = browser_page
    open_app(page, queue={"items": [item()]})
    control = page.get_by_role("group", name="Volume control")
    slider = control.get_by_role("slider", name="Volume", exact=True)
    slider.focus()
    slider.press("Home")
    slider.press("ArrowRight")
    expect(slider).to_have_attribute("aria-valuenow", "0.01")
    page.reload()
    expect(slider).to_have_attribute("aria-valuenow", "0.01")
    assert page.locator("audio").evaluate("node => node.volume") == 0.01
    control.get_by_role("button", name="Mute", exact=True).click()
    page.reload()
    expect(control.get_by_role("button", name="Unmute", exact=True)).to_be_visible()
    assert page.locator("audio").evaluate("node => node.muted && node.volume") == 0.01
    control.get_by_role("button", name="Unmute", exact=True).click()
    expect(slider).to_have_attribute("aria-valuenow", "0.01")
    page.reload()
    assert page.locator("audio").evaluate("node => !node.muted && node.volume") == 0.01


@pytest.mark.parametrize("saved", ["NaN", "2", "-1"])
def test_invalid_saved_volume_uses_full_volume(browser_page, saved):
    page = browser_page
    open_app(page, queue={"items": [item()]})
    page.evaluate("value => localStorage.setItem('crate-digger-volume', value)", saved)
    page.reload()
    expect(page.get_by_role("slider", name="Volume", exact=True)).to_have_attribute(
        "aria-valuenow", "1"
    )
    assert page.locator("audio").evaluate("node => node.volume") == 1


def test_playback_bar_previews_hover_without_seeking(browser_page):
    page = browser_page
    open_app(page, queue={"items": [item()]})
    local_audio(page)
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    page.get_by_role("button", name="Pause", exact=True).click()
    page.locator("audio").evaluate("node => { node.currentTime = 15; }")
    seek = page.locator(".playback-progress .playback-slider")
    thumb = seek.locator('[data-slot="slider-thumb"]')
    played = seek.locator('[data-slot="slider-range"]')
    page.mouse.move(0, 0)
    expect(thumb).to_have_css("opacity", "0")
    neutral = played.evaluate("node => getComputedStyle(node).backgroundColor")
    bar = seek.bounding_box()
    page.mouse.move(bar["x"] + bar["width"] * 0.81, bar["y"] + bar["height"] / 2)
    expect(thumb).to_have_css("opacity", "1")
    expect(page.locator(".playback-seek-time")).to_have_text("1:00")
    assert played.evaluate("node => getComputedStyle(node).backgroundColor") != neutral
    assert page.locator("audio").evaluate("node => node.currentTime") == 15
    page.mouse.move(0, 0)
    expect(page.locator(".playback-seek-time")).to_have_count(0)
    expect(thumb).to_have_css("opacity", "0")
    thumb.focus()
    thumb.press("ArrowRight")
    expect(thumb).to_have_css("opacity", "1")
    assert page.locator("audio").evaluate("node => node.currentTime") > 15


def test_native_playback_seek_pause_and_layout_continuity(browser_page):
    page = browser_page
    open_app(page, queue={"items": [item(), item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    calls = local_audio(page)
    expect(page.locator(".audio-player")).to_be_visible()
    expect(page.locator(".elapsed")).to_be_empty()
    expect(page.locator(".duration")).to_be_empty()
    expect(page.get_by_role("button", name="Play", exact=True)).to_have_css("border-width", "0px")
    assert not calls
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    expect(page.locator(".duration")).to_have_text("1:15")
    expect(page.locator(".elapsed")).not_to_be_empty()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_have_css("border-width", "0px")
    seek = page.get_by_role("slider", name="Playback position")
    bar = seek.locator("xpath=ancestor::*[@data-slot='slider']").bounding_box()
    page.mouse.click(bar["x"] + bar["width"] * 0.6, bar["y"] + bar["height"] / 2)
    seek.press("ArrowRight")
    page.wait_for_function("document.querySelector('audio').currentTime > 45")
    page.evaluate("window.savedAudio = document.querySelector('audio')")
    page.locator(".audio-player").evaluate("node => window.savedControls = node")
    page.get_by_role("button", name="Settings", exact=True).click()
    workspace = page.locator("main").bounding_box()
    sidebar = page.locator(".sidebar").bounding_box()
    assert abs(workspace["width"] - (page.viewport_size["width"] - sidebar["width"] - 24)) <= 2
    assert page.locator(".player").bounding_box()["width"] == workspace["width"]
    for tab in ["General", "Connections", "Activity"]:
        page.get_by_role("tab", name=tab, exact=True).click()
        expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
        expect(page.locator("#playing strong")).to_have_text("Discovery 1")
        assert page.locator("audio").evaluate(
            "node => node === window.savedAudio && !node.paused && node.currentTime > 45"
        )
        assert page.locator(".audio-player").evaluate("node => node === window.savedControls")
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator("#detail h2")).to_have_text("Discovery 1")
    page.set_viewport_size({"width": 390, "height": 900})
    page.locator(".mini-identity").click()
    page.locator("#close-detail").click()
    expect(page.locator(".mobile-mini .audio-player")).to_be_visible()
    assert page.evaluate("window.savedAudio === document.querySelector('audio')")
    assert page.locator("audio").evaluate("node => !node.paused && node.currentTime > 45")
    page.get_by_role("button", name="Pause", exact=True).click()
    assert page.locator("audio").evaluate("node => node.paused")
    assert calls.preparations.count("/api/tracks/1/playback") == 1
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="General", exact=True).click()
    expect(page.locator(".audio-player")).to_be_visible()
    footer = page.locator(".player").bounding_box()
    workspace = page.locator("main").bounding_box()
    assert workspace["y"] + workspace["height"] <= footer["y"]
    page.locator(".mini-identity").click()
    page.get_by_role("button", name="Next track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Next track", exact=True)).to_be_disabled()
    page.get_by_role("button", name="Previous track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 1")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Previous track", exact=True)).to_be_disabled()
    page.locator("#close-detail").click()
    expect(page.get_by_role("tab", name="General", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator(".track-row.selected")).to_contain_text("Discovery 1")


def test_space_toggles_playback_without_stealing_control_keys(browser_page):
    page = browser_page
    open_app(page, queue={"items": [item()]})
    calls = local_audio(page)
    page.locator(".track-select").first.focus()
    page.keyboard.press("Space")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    page.keyboard.down("Space")
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()
    page.keyboard.down("Space")  # Holding the key must not resume playback.
    page.keyboard.up("Space")
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()
    page.get_by_role("button", name="Play", exact=True).press("Space")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    page.get_by_role("button", name="Pause", exact=True).press("Space")
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()

    page.get_by_role("button", name="Like Discovery 1", exact=True).first.press("Space")
    expect(page.locator("#detail-actions .review-up")).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()
    field = page.get_by_role("combobox", name="Search tracks", exact=True)
    expect(field).to_be_visible()
    field.fill("two")
    field.press("Space")
    expect(field).to_have_value("two ")
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()
    field.evaluate("node => node.blur()")
    page.keyboard.press("Control+Space")
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()
    page.keyboard.press("Space")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    assert calls.count("POST") == 1


@pytest.mark.parametrize("width", [390, 1440])
def test_transport_skips_unplayable_tracks_and_disables_at_playable_ends(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    preview = {
        **item(5),
        "links": [{"provider": "beatport", "label": "Beatport", "playback_mode": "preview"}],
    }
    open_app(
        page,
        queue={
            "items": [
                {**item(), "links": []},
                item(2),
                {**item(3), "links": []},
                {**item(4), "links": [{"provider": "tidal", "playback_mode": None}]},
                preview,
                {**item(6), "links": []},
            ]
        },
    )
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    page.route("**/api/tracks/5", lambda route: route.fulfill(json=preview))
    calls = local_audio(page)
    if width <= 850:
        page.locator(".track-select").nth(1).click()
        page.locator(".mini-identity").click()
    else:
        page.get_by_role("button", name="Play Discovery 2", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    previous = page.get_by_role("button", name="Previous track", exact=True)
    next_track = page.get_by_role("button", name="Next track", exact=True)
    expect(previous).to_be_disabled()
    expect(next_track).to_be_enabled()
    page.evaluate("window.savedAudio = document.querySelector('audio')")
    next_track.click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 5")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    expect(page.locator(".audio-player")).to_be_visible()
    expect(next_track).to_be_disabled()
    expect(previous).to_be_enabled()
    previous.click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    expect(previous).to_be_disabled()
    expect(next_track).to_be_enabled()
    assert page.evaluate("window.savedAudio === document.querySelector('audio')")
    assert calls.preparations.count("/api/tracks/2/playback") == 2
    assert set(calls.preparations) == {"/api/tracks/2/playback", "/api/tracks/5/playback"}


def test_track_end_plays_next_linked_track_and_stops_at_list_end(browser_page):
    page = browser_page
    open_app(
        page,
        queue={"items": [item(), {**item(2), "links": []}, item(3), {**item(4), "links": []}]},
    )
    page.route("**/api/tracks/3", lambda route: route.fulfill(json=item(3)))
    calls = local_audio(page)
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    page.locator("audio").evaluate("node => node.currentTime = node.duration - 0.1")
    expect(page.locator("#playing strong")).to_have_text("Discovery 3")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    expect(page.locator(".track-row.selected")).to_contain_text("Discovery 3")
    assert calls.count("POST") == 2
    page.locator("audio").evaluate("node => node.currentTime = node.duration - 0.1")
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()
    expect(page.locator("#playing strong")).to_have_text("Discovery 3")
    assert page.locator("audio").evaluate("node => node.ended && node.paused")
    assert calls.count("POST") == 2


def test_mobile_track_end_keeps_audio_attached(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 390, "height": 844})
    open_app(page, queue={"items": [item(), item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    local_audio(page)
    page.get_by_role("button", name="Play", exact=True).click()
    audio = page.locator("audio")
    page.wait_for_function("document.querySelector('audio').duration > 0")
    audio.evaluate("""node => {
        window.emptyLoads = 0;
        const load = node.load.bind(node);
        node.load = () => {
            if (!node.getAttribute("src")) window.emptyLoads++;
            load();
        };
        node.currentTime = node.duration - 0.1;
    }""")
    expect(page.locator(".mini-identity")).to_contain_text("Discovery 2")
    page.wait_for_function("!document.querySelector('audio').paused")
    assert page.evaluate("window.emptyLoads") == 0


def test_playback_errors_retry_and_stale_selection(browser_page):
    page = browser_page
    open_app(page, queue={"items": [item(), item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    page.route(
        "**/api/tracks/1/playback",
        lambda route: route.fulfill(status=502, json={"detail": "Tidal login expired."}),
    )
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "Tidal login expired."
    )
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_enabled()
    local_audio(page)
    pending = []
    page.route("**/api/tracks/1/playback", lambda route: pending.append(route))
    with page.expect_request("**/api/tracks/1/playback"):
        page.get_by_role("button", name="Play", exact=True).click()
    page.get_by_role("button", name="Play Discovery 2", exact=True).click()
    expect(page.locator(".audio-player")).to_contain_text("Discovery 2")
    page.wait_for_function("""() => {
        const audio = document.querySelector('audio');
        return (audio.getAttribute('src') === '/api/tracks/2/playback' ||
                audio.src.startsWith('blob:')) && !audio.paused;
    }""")
    pending[0].fulfill(json={"url": "/api/tracks/1/playback"})
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_have_count(0)
    assert page.locator("audio").get_attribute("src") == "/api/tracks/2/playback"
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_enabled()


@pytest.mark.parametrize("label", ["Playback position", "Volume"])
def test_slider_pointer_leave_restores_neutral_style_without_losing_keyboard_access(
    browser_page, label
):
    page = browser_page
    page.set_viewport_size({"width": 1800, "height": 900})
    open_app(page, queue={"items": [item()]})
    local_audio(page)
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function('document.querySelector("audio").currentTime > 0')
    page.get_by_role("button", name="Pause", exact=True).click()
    thumb = page.get_by_role("slider", name=label, exact=True)
    slider = thumb.locator("xpath=ancestor::*[@data-slot='slider']")
    fill = slider.locator("[data-slot=slider-range]")
    page.mouse.move(0, 0)
    neutral = fill.evaluate("el => getComputedStyle(el).backgroundColor")
    box = slider.bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    expect(thumb).to_be_focused()
    page.mouse.move(0, 0)
    expect(thumb).to_have_css("opacity", "0")
    expect(fill).to_have_css("background-color", neutral)
    page.keyboard.press("Tab")
    page.keyboard.press("Shift+Tab")
    expect(thumb).to_be_focused()
    thumb.press("ArrowRight")
    expect(thumb).to_have_css("opacity", "1")
    assert fill.evaluate("el => getComputedStyle(el).backgroundColor") != neutral


def test_next_track_preloads_and_advances_without_another_request(refresh_page):
    page = refresh_page
    page.add_init_script("""
        const NativeBlob = window.Blob;
        window.Blob = new Proxy(NativeBlob, {
            construct(target, args) {
                const blob = Reflect.construct(target, args);
                if (blob.type === 'audio/wav') window.nextAudioBuffered = true;
                return blob;
            }
        });
    """)
    open_app(page, queue={"items": [item(), item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    calls = local_audio(page)
    page.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.wait_for_function("window.nextAudioBuffered === true")
    assert calls.count("POST") == 2
    page.evaluate("window.originalAudio = document.querySelector('audio')")
    # Exercise the native ended/pause event order, rather than synthesising ended.
    page.locator("audio").evaluate("node => node.currentTime = node.duration - 0.05")
    page.wait_for_function("""() => {
        const audio = document.querySelector('audio');
        return audio.src.startsWith('blob:') && !audio.paused && audio.currentTime > 0;
    }""")
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    assert page.evaluate("document.querySelector('audio') === window.originalAudio")
    assert calls.count("POST") == 2
    assert calls.count("GET") == 2


def test_media_session_controls_native_playback(refresh_page):
    page = refresh_page
    page.add_init_script("""
        window.mediaActions = {};
        const session = navigator.mediaSession;
        const original = session.setActionHandler.bind(session);
        session.setActionHandler = (action, handler) => {
            window.mediaActions[action] = handler;
            original(action, handler);
        };
    """)
    open_app(page, queue={"items": [item(), item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    local_audio(page)
    page.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.wait_for_function("navigator.mediaSession.playbackState === 'playing'")
    assert page.evaluate("navigator.mediaSession.metadata.title") == "Discovery 1"
    assert page.evaluate("navigator.mediaSession.metadata.artist") == "Producer"
    page.evaluate("window.originalAudio = document.querySelector('audio')")
    page.evaluate("window.mediaActions.pause({action: 'pause'})")
    page.wait_for_function("document.querySelector('audio').paused")
    page.wait_for_function("navigator.mediaSession.playbackState === 'paused'")
    page.evaluate("window.mediaActions.seekto({action: 'seekto', seekTime: 24})")
    page.wait_for_function("document.querySelector('audio').currentTime >= 24")
    page.evaluate("window.mediaActions.play({action: 'play'})")
    page.wait_for_function("!document.querySelector('audio').paused")
    page.evaluate("window.mediaActions.nexttrack({action: 'nexttrack'})")
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    page.wait_for_function("navigator.mediaSession.metadata.title === 'Discovery 2'")
    page.wait_for_function("window.mediaActions.nexttrack === null")
    page.evaluate("window.mediaActions.previoustrack({action: 'previoustrack'})")
    expect(page.locator("#playing strong")).to_have_text("Discovery 1")
    assert page.evaluate("document.querySelector('audio') === window.originalAudio")


def test_phone_volume_uses_mute_and_preserves_saved_level(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 390, "height": 900})
    page.add_init_script("localStorage.setItem('crate-digger-volume', '0.4')")
    open_app(page, queue={"items": [item(), item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    local_audio(page)
    page.locator(".mini-identity").click()
    control = page.get_by_role("group", name="Volume control")
    expect(control.get_by_role("slider", name="Volume", exact=True)).to_have_count(0)
    control.get_by_role("button", name="Mute", exact=True).click()
    assert page.locator("audio").evaluate("node => node.muted && node.volume === 0.4")
    control.get_by_role("button", name="Unmute", exact=True).click()
    assert page.locator("audio").evaluate("node => !node.muted && node.volume === 0.4")
    page.get_by_role("button", name="Next track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    assert page.locator("audio").evaluate("node => node.volume") == 0.4
