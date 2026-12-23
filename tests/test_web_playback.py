"""Native playback controls using generated local audio, without provider calls."""

import io
import re
import shutil
import subprocess
import wave
from functools import lru_cache
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app
from web_helpers import resize_and_settle, settle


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


@lru_cache(maxsize=4)
def silent_wav(seconds):
    audio_bytes = io.BytesIO()
    with wave.open(audio_bytes, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\0\0" * 8000 * seconds)
    return audio_bytes.getvalue()


def wait_for_audio(page, seconds, *, after=0):
    """Identify the decoded fixture by duration, even when the player uses a blob URL."""
    page.wait_for_function(
        """([duration, after]) => {
        const audio = document.querySelector("audio");
        return audio.duration === duration && !audio.paused && audio.currentTime > after;
    }""",
        arg=[seconds, after],
    )


def local_audio(page, source=None, *, durations=None):
    calls = PlaybackCalls()

    def relay(route):
        calls.append(route.request.method)
        path = urlsplit(route.request.url).path
        if route.request.method == "POST":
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
            track_id = int(path.split("/")[-2])
            data = silent_wav((durations or {}).get(track_id, 75))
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


def use_css_player_backdrop(page):
    """Use the real CSS fallback so software WebGL doesn't slow control and artwork checks."""
    page.add_init_script("""(() => {
        const get = HTMLCanvasElement.prototype.getContext;
        HTMLCanvasElement.prototype.getContext = function(type, ...args) {
            return type === 'webgl2' ? null : get.call(this, type, ...args);
        };
    })()""")


def check_phone_transport(page, action="Play"):
    expect(
        page.locator('[aria-label="Mute"], [aria-label="Unmute"], .volume-control')
    ).to_have_count(0)
    if page.locator('.now-playing-sheet[data-player-page="player"]').count():
        settle(page.locator("#sheet-embed .player-sheet"))
        sleeve = page.locator("#sheet-embed .playing-art").locator(".hero-cover, .record-sleeve")
        widths = sleeve.evaluate_all("els => els.map(e => e.getBoundingClientRect().width)")
        assert max(widths) >= 120
        play = page.locator("#sheet-embed .transport [data-playback-toggle]").bounding_box()
        tools = page.locator("#sheet-embed .player-tools").bounding_box()
        viewport = page.viewport_size
        if viewport["height"] > viewport["width"]:
            assert tools["y"] - (play["y"] + play["height"]) >= 12
    row = page.locator("#sheet-embed .transport")
    buttons = row.get_by_role("button")
    expect(buttons).to_have_count(3)
    for i, name in enumerate(("Previous track", action, "Next track")):
        expect(buttons.nth(i)).to_have_accessible_name(name)
    assert row.evaluate("""row => {
        const rect = row.getBoundingClientRect();
        const buttons = [...row.querySelectorAll('button')].map(b => b.getBoundingClientRect());
        const [previous, play, next] = buttons.map(b => b.x + b.width / 2);
        const centres = buttons.map(b => b.y + b.height / 2);
        return row.scrollWidth <= row.clientWidth &&
            buttons.every(b => b.width >= 44 && b.height >= 44) &&
            Math.max(...centres) - Math.min(...centres) < 1 &&
            Math.abs(play - rect.x - rect.width / 2) < 1 &&
            Math.abs((play - previous) - (next - play)) < 1;
    }""")


def test_refresh_restores_track_and_position(browser_page):
    page = browser_page
    open_app(page, queue={"items": [item(), item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    calls = local_audio(page)
    page.get_by_role("button", name="Play Discovery 2", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    page.locator("audio").evaluate("node => node.currentTime = 24")
    page.wait_for_function("document.querySelector('audio').currentTime >= 24")
    page.add_init_script("""
        const play = HTMLMediaElement.prototype.play;
        HTMLMediaElement.prototype.play = function () {
            if (!window.allowPlayback)
                return Promise.reject(new DOMException('Blocked', 'NotAllowedError'));
            return play.call(this);
        };
    """)
    # Restore even when the track no longer belongs to the visible queue.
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
    expect(page.locator(".audio-player")).to_have_attribute("data-error", "false")
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_enabled()
    page.wait_for_function("""() => {
        const audio = document.querySelector('audio');
        return audio.paused && audio.duration > 0 && audio.currentTime >= 24;
    }""")
    expect(page.get_by_role("slider", name="Playback position")).to_be_enabled()
    page.evaluate("window.allowPlayback = true")
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function("""() => {
        const audio = document.querySelector('audio');
        return !audio.paused && audio.currentTime >= 24 && audio.currentTime < 30;
    }""")
    # Preparing the next track is independent of restoring this track exactly once.
    assert calls.preparations.count("/api/tracks/2/playback") == 2, calls.preparations


def test_highlighting_preserves_audio_until_double_click_or_play(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 1000})
    open_app(page, queue={"items": [item(), item(2), item(3)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    page.route("**/api/tracks/3", lambda route: route.fulfill(json=item(3)))
    calls = local_audio(page, durations={2: 62, 3: 63})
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
    assert calls.preparations.count("/api/tracks/1/playback") == 1
    page.wait_for_function("document.querySelector('audio').currentTime > 0.2")
    page.evaluate("window.savedAudio = document.querySelector('audio')")
    page.locator(".track-select").nth(1).click()
    expect(page.locator("#detail-heading h2")).to_have_text("Discovery 2")
    expect(page.locator("#playing strong")).to_have_text("Discovery 1")
    expect(page.locator('.track-row.selected [data-track-id="2"]')).to_have_count(1)
    assert page.locator("audio").evaluate(
        "node => node === window.savedAudio && !node.paused && node.currentTime > 0.2"
    )
    assert calls.preparations.count("/api/tracks/1/playback") == 1
    page.mouse.move(0, 0)
    playing = page.locator(".track-row").first.locator(".track-number")
    expect(playing).to_have_attribute("data-playing", "true")
    expect(playing.locator(".track-play")).to_have_css("opacity", "1")
    expect(playing.locator(".track-position")).to_have_css("opacity", "0")
    expect(page.locator(".track-row").nth(1).locator(".track-number")).to_have_attribute(
        "data-playing", "false"
    )
    page.locator('[data-track-id="3"]').dblclick()
    expect(page.locator("#detail-heading h2")).to_have_text("Discovery 3")
    expect(page.locator("#playing strong")).to_have_text("Discovery 3")
    wait_for_audio(page, 63)
    expect(page.locator(".track-row").first.locator(".track-number")).to_have_attribute(
        "data-playing", "false"
    )
    expect(page.locator(".track-row").nth(2).locator(".track-number")).to_have_attribute(
        "data-playing", "true"
    )
    assert page.evaluate("window.savedAudio === document.querySelector('audio')")
    assert calls.preparations.count("/api/tracks/3/playback") == 1
    row = page.locator(".track-row").nth(1)
    row.hover()
    row.get_by_role("button", name="Play Discovery 2", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    wait_for_audio(page, 62)
    assert calls.preparations.count("/api/tracks/2/playback") == 2
    page.get_by_role("button", name="Settings", exact=True).click()
    page.locator("#playing button").click()
    expect(page).to_have_url(re.compile("view=queue"))
    expect(page.locator('.track-row.selected [data-track-id="2"]')).to_have_count(1)
    expect(page.locator("#detail-heading h2")).to_have_text("Discovery 2")


def test_owned_player_uses_detail_date_and_keyboard_shortcuts(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 1000})
    calls = open_app(page, queue={"items": [item(), item(2)]})
    page.route(
        "**/api/tracks/2",
        lambda route: route.fulfill(json={**item(2), "owned": True, "date_added": "2026-09-01"}),
    )
    playback_calls = local_audio(page)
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
    assert playback_calls.preparations.count("/api/tracks/1/playback") == 1
    field.fill("")

    page.locator(".track-number").nth(1).click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    actions = page.locator("#detail-actions")
    expect(actions.locator(".review-actions")).to_have_count(0)
    indicator = actions.get_by_role("img", name="Added to rekordbox: 1 Sept 2026")
    expect(indicator).to_be_visible()
    status = indicator.bounding_box()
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
    calls.clear()
    for key in ("l", "s", "d"):
        page.keyboard.press(key)
    assert not [call for call in calls if call[1].endswith("/review")]
    page.get_by_role("button", name="Previous track", exact=True).click()
    expect(actions.locator(".review-actions button")).to_have_count(3)
    expect(actions.locator(".collection-status")).to_have_count(0)


def test_volume_control_changes_audio_and_preserves_level_between_tracks(browser_page):
    page = browser_page
    page.add_init_script(
        "if (!localStorage.getItem('crate-digger-volume')) localStorage.setItem('crate-digger-volume', 'NaN')"
    )
    page.set_viewport_size({"width": 1800, "height": 900})
    dated_track = {**item(), "facts": {"last_seen": "2026-10-23"}}
    open_app(page, queue={"items": [dated_track, item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    local_audio(page)
    control = page.get_by_role("group", name="Volume control")
    slider = control.get_by_role("slider", name="Volume", exact=True)
    bar = control.locator('[data-slot="slider"]')
    reviews = page.locator(".player-tools .review-actions")
    expect(slider).to_have_attribute("aria-valuenow", "1")

    def check_geometry(width):
        resize_and_settle(page, width, 900)
        bounds, review_bounds = bar.bounding_box(), reviews.bounding_box()
        assert bounds["width"] < review_bounds["width"]
        assert review_bounds["x"] - bounds["x"] - bounds["width"] >= 12
        assert page.locator(".player").evaluate("""player => {
            const rect = player.getBoundingClientRect();
            const toggle = player.querySelector('[data-playback-toggle]').getBoundingClientRect();
            return Math.abs(toggle.x + toggle.width/2 - rect.x - rect.width/2) < 1 &&
                player.querySelector('#playing strong').clientWidth > 0 &&
                [...player.querySelectorAll('button:enabled, a')].every(el => {
                    const b = el.getBoundingClientRect();
                    return el.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2));
                });
        }""")
        icon_bounds = control.locator("button svg").bounding_box()
        assert (
            abs(
                (bounds["y"] + bounds["height"] / 2)
                - (icon_bounds["y"] + icon_bounds["height"] / 2)
            )
            < 1
        )
        assert bounds["width"] >= 44
        assert 6 <= bounds["x"] - icon_bounds["x"] - icon_bounds["width"] <= 12
        footer = page.locator(".player").bounding_box()
        assert footer["y"] <= bounds["y"]
        assert bounds["y"] + bounds["height"] <= footer["y"] + footer["height"]
        assert page.locator(".player-content").evaluate(
            "node => node.scrollWidth <= node.clientWidth"
        )

    check_geometry(1800)
    check_geometry(900)
    check_geometry(1440)
    check_geometry(1280)
    check_geometry(1150)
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
    page.mouse.click(bounds["x"] + bounds["width"] / 2, bounds["y"] + bounds["height"] / 2)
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
    check_slider_focus(page, "Volume")

    # Volume and mute persist across reload and restore cleanly between desktop and phone.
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
    control.get_by_role("button", name="Mute", exact=True).click()
    audio = page.locator("audio").element_handle()
    page.set_viewport_size({"width": 390, "height": 900})
    page.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.get_by_role("button", name="Pause", exact=True).click()
    check_phone_transport(page)
    restore = page.get_by_role("button", name="Enable sound", exact=True)
    expect(restore).to_be_visible()
    assert audio.evaluate("node => node === document.querySelector('audio') && node.muted")
    restore.click()
    expect(restore).to_have_count(0)
    assert audio.evaluate("node => !node.muted && node.paused && node.volume === 0.01")
    page.get_by_role("button", name="Next track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    assert page.locator("audio").evaluate("node => node.volume") == 0.01
    page.go_back()
    expect(page.locator(".mini-identity")).to_be_visible()
    page.set_viewport_size({"width": 1440, "height": 900})
    expect(slider).to_have_attribute("aria-valuenow", "0.01")
    slider.press("Home")
    expect(control.get_by_role("button", name="Unmute", exact=True)).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 844})
    page.locator(".mini-identity").click()
    expect(restore).to_be_visible()
    assert audio.evaluate("node => node === document.querySelector('audio') && node.volume === 0")
    page.go_back()
    expect(page.locator(".mini-identity")).to_be_visible()
    page.reload()
    page.locator(".mini-identity").click()
    expect(restore).to_be_visible()
    audio = page.locator("audio").element_handle()
    assert audio.evaluate("node => node.volume") == 0
    restore.click()
    expect(restore).to_have_count(0)
    assert audio.evaluate("node => !node.muted && node.volume === 1")


def check_seek_hover(page):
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
    check_slider_focus(page, "Playback position")


def test_native_playback_seek_pause_and_layout_continuity(browser_page):
    page = browser_page
    use_css_player_backdrop(page)
    title = "Discovery 1 (Extended Late Night Warehouse Mix)"
    open_app(page, queue={"items": [{**item(), "title": title}, item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    calls = local_audio(page)
    expect(page.locator(".audio-player")).to_be_visible()
    expect(page.locator(".elapsed")).to_be_empty()
    expect(page.locator(".duration")).to_be_empty()
    expect(page.get_by_role("button", name="Play", exact=True)).to_have_css("border-width", "0px")
    assert not calls
    desktop = page.viewport_size
    check_mobile_playback_icons(page)
    resize_and_settle(page, desktop["width"], desktop["height"])
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    expect(page.locator(".duration")).to_have_text("1:15")
    expect(page.locator(".elapsed")).not_to_be_empty()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_have_css("border-width", "0px")
    check_seek_hover(page)
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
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
    for tab in ["Discovery", "Connections", "Logs"]:
        page.get_by_role("tab", name=tab, exact=True).click()
        expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
        expect(page.locator("#playing strong")).to_have_text(title)
        assert page.locator("audio").evaluate(
            "node => node === window.savedAudio && !node.paused && node.currentTime > 45"
        )
        assert page.locator(".audio-player").evaluate("node => node === window.savedControls")
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator("#detail h2")).to_have_text(title)
    page.set_viewport_size({"width": 390, "height": 900})
    page.locator(".mini-identity").click()
    page.go_back()
    expect(page.locator(".mobile-mini .audio-player")).to_be_visible()
    assert page.evaluate("window.savedAudio === document.querySelector('audio')")
    assert page.locator("audio").evaluate("node => !node.paused && node.currentTime > 45")
    page.get_by_role("button", name="Pause", exact=True).click()
    assert page.locator("audio").evaluate("node => node.paused")
    assert calls.preparations.count("/api/tracks/1/playback") == 1
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("button", name="Discovery", exact=True).click()
    expect(page.locator(".audio-player")).to_be_visible()
    footer = page.locator(".player").bounding_box()
    workspace = page.locator("main")
    assert workspace.evaluate(
        """(main, footerTop) => {
        const bottom = main.getBoundingClientRect().bottom;
        const style = getComputedStyle(main);
        const nav = getComputedStyle(document.querySelector('.mobile-tabs .sidebar'));
        const alpha = parseFloat(nav.backgroundColor.split(/[,/]/).at(-1));
        return bottom === innerHeight && bottom - parseFloat(style.paddingBottom) <= footerTop &&
            bottom - parseFloat(style.scrollPaddingBottom) <= footerTop &&
            alpha > 0 && alpha < 1 && nav.backdropFilter.includes('blur');
    }""",
        footer["y"],
    )
    page.locator(".mini-identity").click()
    page.get_by_role("button", name="Next track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Next track", exact=True)).to_be_disabled()
    page.get_by_role("button", name="Previous track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text(title)
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Previous track", exact=True)).to_be_disabled()
    page.go_back()
    expect(page.get_by_role("heading", name="Discovery", exact=True)).to_be_visible()
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator(".track-row.selected")).to_contain_text(title)


def check_wave_crests(page, played):
    # A blocked mask still animates but paints a flat band. Compare the same
    # patch above the rail at two phases, inside the fully opaque centre.
    box = played.bounding_box()
    clip = {
        "x": box["x"] + box["width"] / 2 - 12,
        "y": box["y"] - 10,
        "width": 24,
        "height": 8,
    }

    def frame(phase):
        offsets = played.evaluate(
            """(el, phase) => {
            const waves = el.parentElement.getAnimations({subtree: true})
                .filter(a => a.animationName === 'sleeve-wave');
            return waves.map(wave => {
                wave.currentTime = wave.effect.getTiming().duration * phase;
                const {target, pseudoElement} = wave.effect;
                const style = getComputedStyle(target, pseudoElement);
                return parseFloat(style.maskPosition);
            });
        }""",
            phase,
        )
        return offsets, page.screenshot(clip=clip)

    start, first = frame(0.25)
    end, second = frame(0.75)
    assert len(start) == 3
    assert all(b > a for a, b in zip(start, end, strict=True)), "All three waves must move right"
    assert first != second, "The wave above the played range is flat"


def check_mobile_playback_icons(page):
    """Hold the first preparation while checking the mini and expanded controls."""
    page.set_viewport_size({"width": 390, "height": 844})
    page.emulate_media(reduced_motion="no-preference")
    pending = []
    page.route("**/api/tracks/1/playback", lambda route: pending.append(route))
    row = page.locator("#tracks .track-select").first
    mini = page.locator(".mobile-mini [data-playback-toggle]")
    full = page.locator("#sheet-embed [data-playback-toggle]")

    def check_icon(button, icon):
        glyph = button.locator('svg:not([data-active="false"])')
        expect(glyph).to_have_count(1)
        expect(glyph).to_have_class(re.compile(rf"\blucide-{icon}\b"))
        expect(glyph).to_have_css("fill", "none")
        expect(glyph).to_have_css("opacity", "1")
        assert glyph.evaluate("""glyph => {
          const box = glyph.closest('button').getBoundingClientRect();
          const icon = glyph.getBoundingClientRect();
          return [box.left + box.width / 2 - icon.left - icon.width / 2,
            box.top + box.height / 2 - icon.top - icon.height / 2]
            .every(delta => Math.abs(delta) < 1)
        }""")

    expect(row.locator(".track-play")).to_have_count(0)
    row.click()
    player = page.get_by_role("dialog", name="Now playing", exact=True)
    expect(player).to_be_visible()
    check_icon(full, "loader-circle")
    page.go_back()
    expect(player).to_be_hidden()
    expect(row).to_have_attribute("aria-busy", "true")
    check_icon(mini, "loader-circle")
    expect(mini).to_be_disabled()
    expect(mini).to_have_css("opacity", "1")
    expect(mini.locator("svg")).to_have_css("animation-name", "spin")
    anchor = mini.bounding_box()
    title = page.locator(".mini-identity strong")
    label = title.locator("[data-repeat]")
    expect(label).to_have_attribute("data-repeat", row.locator("strong").inner_text())
    assert label.evaluate("""label => {
        const pan = label.getAnimations().find(a => a.id === 'title-scroll');
        const {delay, duration, iterations} = pan.effect.getTiming();
        pan.currentTime = 0;
        const viewport = label.parentElement;
        const title = label.closest('strong');
        if (viewport.getBoundingClientRect().left >= label.getBoundingClientRect().left ||
            label.getBoundingClientRect().left !== title.getBoundingClientRect().left ||
            getComputedStyle(title).overflowX !== 'visible') return false;
        pan.currentTime = delay + duration * 1.5;
        const offset = new DOMMatrix(getComputedStyle(label).transform).m41;
        return iterations === Infinity && Math.abs(offset + label.offsetWidth / 2) < 1;
    }""")
    expect(page.locator(".mini-identity .track-title > span [data-repeat]")).to_have_count(0)
    title.click()
    check_icon(full, "loader-circle")
    check_phone_transport(page, "Loading…")
    expect(full).to_have_css("opacity", "1")
    sheet_seek = page.locator("#sheet-embed .playback-slider").first
    seek_box = sheet_seek.bounding_box()
    page.emulate_media(reduced_motion="reduce")
    spinner = full.locator(".lucide-loader-circle")
    expect(spinner).to_have_css("animation-name", "none")
    page.emulate_media(reduced_motion="no-preference")
    expect(spinner).to_have_css("animation-name", "spin")
    icons = full.locator(".now-playing-icon")
    icons.evaluate("el => el.style.setProperty('--motion-content', '10s')")
    page.unroute("**/api/tracks/1/playback")
    pending[0].fallback()
    expect(full).to_have_accessible_name("Pause")
    assert icons.evaluate("""el => {
        const fades = el.getAnimations({subtree: true})
            .filter(a => a.transitionProperty === 'opacity');
        const layers = [el.querySelector('.lucide-loader-circle'), el.querySelector('.lucide-pause')];
        return [2500, 5000, 7500].flatMap(time => {
            for (const fade of fades) {
                fade.pause();
                fade.currentTime = time;
            }
            return layers.map(icon => Number(getComputedStyle(icon).opacity));
        });
    }""") == pytest.approx([0.87, 0.13, 0.5, 0.5, 0.13, 0.87], abs=0.01)
    # Interrupt the fade twice. Reduced motion should settle on the latest state.
    full.click()
    expect(full).to_have_accessible_name("Play")
    full.click()
    expect(full).to_have_accessible_name("Pause")
    page.emulate_media(reduced_motion="reduce")
    assert not icons.evaluate("el => el.getAnimations({subtree: true}).length")
    expect(spinner).to_have_css("opacity", "0")
    expect(full.locator(".lucide-play")).to_have_css("opacity", "0")
    check_icon(full, "pause")
    icons.evaluate("el => el.removeAttribute('style')")
    check_phone_transport(page, "Pause")
    expect(page.locator("#sheet-embed .duration")).to_have_text("1:15")
    assert sheet_seek.bounding_box() == seek_box
    played = sheet_seek.locator('[data-slot="slider-range"]')
    assert played.evaluate("""el => !el.parentElement.getAnimations({subtree: true})
        .some(a => a.animationName === 'sleeve-wave')""")
    page.emulate_media(reduced_motion="no-preference")
    expect(spinner).to_have_css("animation-play-state", "paused")

    # All layers start small, grow with the exposed rail and end at the
    # near side of the thumb, which Radix keeps inside the track.
    def wave_heights(state="running"):
        return sheet_seek.evaluate(
            """(slider, state) => {
            const range = slider.querySelector('[data-slot=slider-range]');
            const thumb = slider.querySelector('[data-slot=slider-thumb]');
            const dot = thumb.getBoundingClientRect();
            const bar = range.getBoundingClientRect();
            const style = getComputedStyle(thumb);
            if (style.borderWidth !== '0px' || style.boxShadow !== 'none')
                throw Error('Unexpected rim around the playhead');
            if (dot.width !== 12 || dot.height !== 12 || bar.height !== 4)
                throw Error('Expected a 12px playhead on a 4px rail');
            if (Math.abs(dot.top + dot.height / 2 - bar.top - bar.height / 2) > 0.01)
                throw Error('Playhead is off centre vertically');
            const span = dot.left - bar.left;
            const waves = [getComputedStyle(range, '::before'), getComputedStyle(range, '::after'),
                           getComputedStyle(range.parentElement, '::after')];
            return waves.map(wave => {
                if (wave.animationName !== 'sleeve-wave' || wave.animationPlayState !== state
                    || wave.pointerEvents !== 'none') throw Error('Unexpected wave state');
                if (wave.left !== '0px' || Math.abs(parseFloat(wave.width) - span) > 1)
                    throw Error('Wave is detached from the start or thumb');
                return parseFloat(wave.height);
            });
        }""",
            state,
        )

    peaks = [13.2, 9.6, 7.2]
    # After the thumb inset, a tap at 45px exposes about 42px of rail.
    sheet_seek.click(position={"x": 45, "y": 22})
    assert wave_heights() == pytest.approx([peak * 0.64 for peak in peaks], rel=0.08)
    sheet_seek.click(position={"x": 70, "y": 22})
    assert wave_heights() == pytest.approx(peaks, abs=0.02)
    sheet_seek.click(position={"x": seek_box["width"] * 0.7, "y": 22})
    page.wait_for_function("document.querySelector('audio').currentTime > 50")
    assert wave_heights() == pytest.approx(peaks, abs=0.02)
    check_wave_crests(page, played)
    full.click()
    check_icon(full, "play")
    sheet_seek.click(position={"x": 1, "y": 22})
    assert wave_heights("paused") == [0, 0, 0]
    full.click()
    check_icon(full, "pause")
    page.emulate_media(reduced_motion="reduce")
    page.go_back()
    check_icon(mini, "pause")
    expect(label).to_have_count(0)
    expect(title.locator(".scrolling-title")).to_have_css("text-overflow", "ellipsis")
    card = page.locator("#tracks .cover-card").first
    meter = card.locator(".track-meter")
    expect(meter).to_be_visible()
    assert meter.bounding_box() == card.locator(".row-cover").bounding_box()
    assert card.evaluate("""card => {
        const cover = card.querySelector('.row-cover').getBoundingClientRect();
        const title = card.querySelector('.track-title').getBoundingClientRect();
        return title.left - cover.right === 12;
    }""")
    expect(row).to_have_attribute("data-playing", "true")
    mini.click()
    check_icon(mini, "play")
    expect(row).to_have_attribute("data-playing", "false")
    expect(meter).to_be_visible()
    assert mini.bounding_box() == anchor


def test_track_end_plays_next_linked_track_and_stops_at_list_end(browser_page):
    page = browser_page
    capture_media_actions(page)
    page.add_init_script("""
        Object.defineProperty(navigator, "maxTouchPoints", {value: 5});
        window.screenLocks = 0;
        Object.defineProperty(navigator, "wakeLock", {value: {
            async request() {
                window.screenLocks++;
                return {release: async () => { window.screenLocks--; }};
            }
        }});
    """)
    open_app(
        page,
        queue={"items": [item(), {**item(2), "links": []}, item(3), {**item(4), "links": []}]},
    )
    page.route("**/api/tracks/3", lambda route: route.fulfill(json=item(3)))
    calls = local_audio(page)
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    page.wait_for_function("navigator.mediaSession.playbackState === 'playing'")
    assert page.evaluate("navigator.mediaSession.metadata.title") == "Discovery 1"
    assert page.evaluate("navigator.mediaSession.metadata.artist") == "Producer"
    page.evaluate("window.originalAudio = document.querySelector('audio')")
    page.wait_for_function("screenLocks === 1")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_function("screenLocks === 1")
    page.evaluate("window.mediaActions.pause({action: 'pause'})")
    page.wait_for_function("screenLocks === 0")
    page.wait_for_function("document.querySelector('audio').paused")
    page.wait_for_function("navigator.mediaSession.playbackState === 'paused'")
    page.evaluate("window.mediaActions.seekto({action: 'seekto', seekTime: 24})")
    page.wait_for_function("document.querySelector('audio').currentTime >= 24")
    page.evaluate("window.mediaActions.play({action: 'play'})")
    page.wait_for_function("!document.querySelector('audio').paused")
    page.wait_for_function("screenLocks === 1")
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
    expect(page.locator(".mini-identity")).to_contain_text("Discovery 3")
    page.wait_for_function("!document.querySelector('audio').paused")
    assert page.evaluate("window.emptyLoads") == 0
    page.set_viewport_size({"width": 1440, "height": 900})
    expect(page.locator("#playing strong")).to_have_text("Discovery 3")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    expect(page.locator(".track-row.selected")).to_contain_text("Discovery 3")
    assert calls.count("POST") == 2
    assert page.evaluate("screenLocks") == 1
    page.locator("audio").evaluate("node => node.currentTime = node.duration - 0.1")
    expect(page.get_by_role("button", name="Play", exact=True)).to_be_visible()
    expect(page.locator("#playing strong")).to_have_text("Discovery 3")
    assert page.locator("audio").evaluate("node => node.ended && node.paused")
    assert calls.count("POST") == 2

    page.wait_for_function("screenLocks === 0")
    page.wait_for_function("navigator.mediaSession.metadata.title === 'Discovery 3'")
    page.wait_for_function("window.mediaActions.nexttrack === null")
    page.evaluate("window.mediaActions.previoustrack({action: 'previoustrack'})")
    expect(page.locator("#playing strong")).to_have_text("Discovery 1")
    assert page.evaluate("document.querySelector('audio') === window.originalAudio")

    # A locked phone never scrolls the sentinel into view. Hold the next page
    # past the end of the last loaded recording, then skip its unlinked row.
    page.set_viewport_size({"width": 390, "height": 844})
    pending = []

    def listing(route):
        if "offset=0" in route.request.url:
            route.fulfill(
                json={"items": [item(i) for i in range(1, 13)], "order_key": "fixed", "total": 14}
            )
        else:
            pending.append(route)

    page.route("**/api/queue?*", listing)
    for i in [12, 14]:
        page.route(
            f"**/api/tracks/{i}",
            lambda route: route.fulfill(json=item(int(route.request.url.rsplit("/", 1)[1]))),
        )
    page.add_init_script("sessionStorage.clear()")
    page.reload()
    page.locator(".track-row").nth(11).get_by_role(
        "button", name="Play Discovery 12", exact=True
    ).dispatch_event("click")
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    expect(page.get_by_role("dialog", name="Now playing", exact=True)).to_be_visible()
    page.go_back()
    expect(page.locator(".mini-identity")).to_contain_text("Discovery 12")
    assert len(pending) == 1 and "offset=12" in pending[0].request.url
    audio.evaluate("node => node.currentTime = node.duration - 0.1")
    page.wait_for_function("document.querySelector('audio').ended")
    pending[0].fulfill(
        json={"items": [{**item(13), "links": []}, item(14)], "order_key": "fixed", "total": 14}
    )
    expect(page.locator(".mini-identity")).to_contain_text("Discovery 14")
    page.wait_for_function(
        "!document.querySelector('audio').paused && document.querySelector('audio').currentTime > 0"
    )
    audio.evaluate("node => node.currentTime = node.duration - 0.1")
    page.wait_for_function("document.querySelector('audio').ended")
    assert len(pending) == 1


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
    local_audio(page, durations={2: 62})
    pending = []
    page.route("**/api/tracks/1/playback", lambda route: pending.append(route))
    with page.expect_request("**/api/tracks/1/playback"):
        page.get_by_role("button", name="Play", exact=True).click()
    page.get_by_role("button", name="Play Discovery 2", exact=True).click()
    expect(page.locator(".audio-player")).to_contain_text("Discovery 2")
    wait_for_audio(page, 62)
    audio = page.locator("audio")
    source, position = audio.evaluate("node => [node.currentSrc, node.currentTime]")
    pending[0].fulfill(json={"url": "/api/tracks/1/playback"})
    wait_for_audio(page, 62, after=position)
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_have_count(0)
    assert audio.evaluate("node => node.currentSrc") == source
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_enabled()


def check_slider_focus(page, label):
    thumb = page.get_by_role("slider", name=label, exact=True)
    slider = thumb.locator("xpath=ancestor::*[@data-slot='slider']")
    fill = slider.locator("[data-slot=slider-range]")
    page.mouse.move(0, 0)
    thumb.blur()
    expect(thumb).to_have_css("opacity", "0")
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


def test_next_track_preloads_and_advances_without_another_request(browser_page, tmp_path):
    page = browser_page
    page.add_init_script("""
        window.bufferedFiles = 0;
        const NativeBlob = window.Blob;
        window.Blob = new Proxy(NativeBlob, {
            construct(target, args) {
                const blob = Reflect.construct(target, args);
                if (blob.type === 'audio/wav') window.bufferedFiles++;
                return blob;
            }
        });
    """)
    capture_media_actions(page)
    open_app(page, queue={"items": [item(), item(2), item(3)]})
    page.route("**/api/tracks/3", lambda route: route.fulfill(json=item(3)))
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    calls = local_audio(page)
    page.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.wait_for_function("window.bufferedFiles === 2")
    assert calls.count("POST") == 3
    page.evaluate("window.originalAudio = document.querySelector('audio')")
    # Exercise the native ended/pause event order, rather than synthesising ended.
    page.locator("audio").evaluate("node => node.currentTime = node.duration - 0.05")
    page.wait_for_function("""() => {
        const audio = document.querySelector('audio');
        return audio.src.startsWith('blob:') && !audio.paused && audio.currentTime > 0;
    }""")
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    assert page.evaluate("document.querySelector('audio') === window.originalAudio")
    assert calls.count("POST") == 3
    # Skip immediately after the natural handoff. Track three was already
    # downloaded during track one, even though track two only just started.
    page.evaluate("""() => {
        // The spinner can appear and disappear between Playwright assertions.
        const toggle = document.querySelector('.transport [data-playback-toggle]');
        const spinner = toggle.querySelector('.lucide-loader-circle');
        const times = document.querySelectorAll('.audio-player :is(.elapsed, .duration)');
        window.flickered = false;
        window.iconObserver = new MutationObserver(() => {
            if (spinner.dataset.active === 'true' || [...times].some(t => !t.textContent))
                window.flickered = true;
        });
        iconObserver.observe(spinner, {attributeFilter: ['data-active']});
        for (const time of times)
            iconObserver.observe(time, {childList: true, characterData: true, subtree: true});
        window.secondSource = originalAudio.src;
        mediaActions.nexttrack({action: 'nexttrack'});
    }""")
    expect(page.locator("#playing strong")).to_have_text("Discovery 3")
    page.wait_for_function("""() => originalAudio.src !== secondSource &&
        originalAudio.src.startsWith('blob:') && !originalAudio.paused && originalAudio.currentTime > 0
    """)
    assert not page.evaluate("() => { iconObserver.disconnect(); return flickered }")
    assert calls.count("POST") == calls.count("GET") == 3

    # A source swap tears down Chromium's native player even with the same
    # element. Check the attached source, track-relative controls and true end.
    from test_web_soundcloud import local_hls, soundcloud_track

    audio_file = tmp_path / "tone.m4a"
    sample = tmp_path / "preview.mp3"
    subprocess.run(
        [
            shutil.which("ffmpeg"),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=8",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            str(audio_file),
            str(sample),
        ],
        check=True,
    )
    calls = []
    data = audio_file.read_bytes()
    index = data.index(b"moov") - 4
    assert index > 65536

    def relay(route):
        req = route.request
        calls.append(req.method)
        if "/2/playback" in req.url:
            if req.method == "POST":
                route.fulfill(
                    json={
                        "url": "/api/tracks/2/playback?provider=beatport",
                        "provider": "beatport",
                        "codec": "mp3",
                        "mode": "preview",
                        **({"cache_key": "ab" * 32} if "x-playback-cache" in req.headers else {}),
                    }
                )
            else:
                route.fulfill(body=sample.read_bytes(), content_type="audio/mpeg")
            return
        if req.method == "POST":
            route.fulfill(
                json={
                    "url": req.url.split("crate.test")[1] + "?provider=tidal",
                    "provider": "tidal",
                    "codec": "mp4a.40.2",
                }
            )
        else:
            if "range" in req.headers:
                assert req.headers["range"] == f"bytes={index}-{len(data) - 1}"
                route.fulfill(
                    status=206,
                    headers={"Content-Range": f"bytes {index}-{len(data) - 1}/{len(data)}"},
                    body=data[index:],
                    content_type="audio/mp4",
                )
            else:
                route.fulfill(body=data, content_type="audio/mp4")

    page.route("**/api/tracks/*/playback*", relay)
    hls_calls = local_hls(page, track_id=3, codec="aac")
    tracks = [item(), item(2), item(3)]
    tracks[1]["links"] = [{"provider": "beatport", "playback_mode": "preview"}]
    tracks[2]["links"] = soundcloud_track()["links"]
    page.route(
        "**/api/queue?*",
        lambda r: r.fulfill(json={"items": tracks, "total": len(tracks)}),
    )
    for track in tracks[1:]:
        page.route(
            f"**/api/tracks/{track['track_id']}", lambda route, *, t=track: route.fulfill(json=t)
        )
    page.add_init_script("""
        sessionStorage.clear();
        // Withhold the rest of the sequential response until playback actually advances.
        const request = window.fetch;
        window.fetch = async (url, options) => {
            const response = await request(url, options);
            if (!String(url).endsWith('/1/playback?provider=tidal') || options.headers.Range)
                return response;
            const bytes = new Uint8Array(await response.arrayBuffer());
            return new Response(new ReadableStream({
                start(controller) {
                    controller.enqueue(bytes.slice(0, 65536));
                    window.releaseAudio = () => {
                        window.released = true;
                        controller.enqueue(bytes.slice(65536));
                        controller.close();
                    };
                }
            }), {headers:response.headers});
        };
        const append = SourceBuffer.prototype.appendBuffer;
        SourceBuffer.prototype.appendBuffer = function(bytes) {
            window.audioBuffer = this;
            if (window.released && this.timestampOffset > 0 && !window.full) {
                window.full = true;
                throw new DOMException('Full', 'QuotaExceededError');
            }
            return append.call(this, bytes);
        };
    """)
    page.reload()
    page.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.wait_for_function("window.releaseAudio && document.querySelector('audio').currentTime > 0")
    timing = page.evaluate("""() => {
        const [entry] = performance.getEntriesByName('crate-digger:playback-start');
        return {duration: entry.duration, ...entry.detail};
    }""")
    assert timing["source"] == "cold" and timing["provider"] == "tidal"
    assert timing["duration"] > 0
    assert abs(sum(timing[k] for k in ("prepareMs", "openMs", "bufferMs")) - timing["duration"]) < 1

    def replay(action, track_id):
        page.evaluate("window.lastSource = document.querySelector('audio').src")
        page.get_by_role("button", name=f"{action} track", exact=True).click()
        expect(page.locator("#playing strong")).to_have_text(f"Discovery {track_id}")
        page.wait_for_function("""() => {
            const audio = document.querySelector('audio');
            return audio.src !== lastSource && !audio.paused && audio.currentTime > 0;
        }""")
        assert page.evaluate("""() => performance.getEntriesByName(
            'crate-digger:playback-start').at(-1).detail.source === 'preloaded'""")

    # The first track is still streaming. Its buffered start must play again
    # before we release the rest of the original response.
    replay("Next", 2)
    replay("Previous", 1)
    assert calls.count("POST") == 2 and calls.count("GET") == 3
    # Seeking ahead of the decoder must not restart the held download.
    page.evaluate("""() => {
        window.beforeSeek = document.querySelector('audio').src;
        mediaActions.seekto({action:'seekto', seekTime:6});
    }""")
    page.wait_for_function("document.querySelector('audio').currentTime >= 6")
    assert page.evaluate("document.querySelector('audio').src === beforeSeek")
    page.evaluate("window.releaseAudio()")
    page.wait_for_function("window.full && document.querySelector('audio').currentTime > 0")
    page.evaluate("document.querySelector('audio').currentTime = 4")
    page.wait_for_function(
        "document.querySelector('audio').duration > 15 && Number.isFinite(document.querySelector('audio').duration)"
    )
    page.evaluate("""() => {
        window.audio = document.querySelector("audio");
        window.source = audio.src;
        window.stops = [];
        for (const event of ['pause','ended','emptied','error'])
            audio.addEventListener(event,()=>stops.push(event));
        audio.currentTime = 7.9;
    }""")
    page.wait_for_function("navigator.mediaSession.metadata.title === 'Discovery 2'")
    # Only the first three HLS segments may preload during the MP3 preview.
    page.wait_for_function("audio.buffered.end(audio.buffered.length - 1) > 45")
    assert len(hls_calls) == 6
    assert page.evaluate("audio.src === source && !audio.paused && !stops.length")
    page.evaluate("mediaActions.pause({action:'pause'})")
    page.wait_for_function("audio.paused")
    page.evaluate("mediaActions.seekto({action:'seekto',seekTime:3})")
    page.wait_for_function("Math.abs(audio.currentTime - 11)<0.1")
    saved = page.evaluate("JSON.parse(sessionStorage.getItem('crate-digger-playback'))")
    assert saved["trackId"] == 2 and abs(saved["time"] - 3) < 0.1
    page.evaluate("() => {stops.length=0; audio.currentTime=15.9}")
    page.evaluate("mediaActions.play({action:'play'})")
    page.wait_for_function("navigator.mediaSession.metadata.title === 'Discovery 3'")
    assert page.evaluate("audio.src === source && !audio.paused && !stops.length")
    page.evaluate("mediaActions.seekto({action:'seekto',seekTime:29.9})")
    page.wait_for_function("audio.ended && audio.paused")
    assert calls.count("POST") == 2 and calls.count("GET") == 3
    assert len(hls_calls) == 7

    # Both natural handoffs must leave the encoded media reusable.
    replay("Previous", 2)
    replay("Next", 3)
    assert calls.count("POST") == 2 and calls.count("GET") == 3
    assert len(hls_calls) == 7

    # A secure mobile page must reauthorise after a reload, but the audio
    # should survive losing the page and its in-memory preload window.
    page.set_viewport_size({"width": 390, "height": 844})
    use_css_player_backdrop(page)
    page.route("**/api/queue?*", lambda r: r.fulfill(json={"items": [tracks[1]], "total": 1}))
    calls.clear()
    page.goto("https://crate.test/?view=queue#token=fixture-only")
    page.locator(".track-select").first.click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    page.wait_for_function("""async () => {
        if (!(await indexedDB.databases()).some(db => db.name === 'crate-digger-playback'))
            return false;
        return new Promise((resolve, reject) => {
            const request = indexedDB.open('crate-digger-playback');
            request.onerror = () => reject(request.error);
            request.onsuccess = () => {
                const db = request.result;
                const count = db.transaction('audio').objectStore('audio').count();
                count.onsuccess = () => resolve(count.result === 1);
                db.close();
            };
        });
    }""")
    assert calls == ["POST", "GET"]
    page.go_back()
    expect(page.locator("#sheet-embed")).to_be_hidden()
    page.reload()
    page.locator(".track-select").first.click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    assert calls == ["POST", "GET", "POST"]

    # Dragging previews the position. Only release should interrupt playback.
    seek = page.locator("#sheet-embed .playback-slider").first.bounding_box()
    y = seek["y"] + seek["height"] / 2
    page.mouse.move(seek["x"] + seek["width"] * 0.4, y)
    page.mouse.down()
    page.mouse.move(seek["x"] + seek["width"] * 0.8, y, steps=5)
    assert page.evaluate("document.querySelector('audio').currentTime < 3")
    page.mouse.up()
    page.wait_for_function("document.querySelector('audio').currentTime > 6")

    # Simulate the browser reclaiming previously played frames, then seek
    # backwards into that gap. Rebuild from the cache with no new GET.
    page.evaluate("""() => new Promise(resolve => {
        audioBuffer.addEventListener('updateend', resolve, {once: true});
        audioBuffer.remove(0, 3);
    })""")
    page.evaluate("mediaActions.seekto({action:'seekto', seekTime:1})")
    page.wait_for_function("""() => {
        const audio = document.querySelector('audio');
        return !audio.paused && audio.currentTime > 1 && audio.currentTime < 3;
    }""")
    assert calls == ["POST", "GET", "POST"]


def capture_media_actions(page):
    page.add_init_script("""
        window.mediaActions = {};
        const session = navigator.mediaSession;
        const original = session.setActionHandler.bind(session);
        session.setActionHandler = (action, handler) => {
            window.mediaActions[action] = handler;
            original(action, handler);
        };
    """)
