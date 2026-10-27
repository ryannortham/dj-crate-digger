"""Native playback controls using generated local audio, without provider calls."""

import io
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


def local_audio(page, source=None):
    audio_bytes = io.BytesIO()
    with wave.open(audio_bytes, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\0\0" * 8000 * 75)
    calls = []

    def relay(route):
        calls.append(route.request.method)
        if route.request.method == "POST":
            path = route.request.url.split("crate.test")[1].split("?")[0]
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
    page.locator('[data-track-id="2"]').click()
    expect(page.locator("#detail-heading h2")).to_have_text("Discovery 2")
    expect(page.locator("#playing strong")).to_have_text("Discovery 1")
    expect(page.locator('.track-row.selected [data-track-id="2"]')).to_have_count(1)
    assert page.locator("audio").evaluate(
        "node => node === window.savedAudio && !node.paused && node.currentTime > 0.2"
    )
    assert calls.count("POST") == 1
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
        page.get_by_role("button", name="Play Discovery 3", exact=True).click()
        page.locator('[data-track-id="3"]').click()
    else:
        page.locator('[data-track-id="3"]').dblclick()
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
    assert calls.count("POST") == 2
    if width > 850:
        row = page.locator(".track-row").nth(1)
        row.hover()
        row.get_by_role("button", name="Play Discovery 2", exact=True).click()
        expect(page.locator("#playing strong")).to_have_text("Discovery 2")
        page.wait_for_function("""() => {
            const audio = document.querySelector('audio');
            return audio.getAttribute('src') === '/api/tracks/2/playback' && !audio.paused;
        }""")
        assert calls.count("POST") == 3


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
        return audio.getAttribute('src') === '/api/tracks/2/playback' && !audio.paused;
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
    page.get_by_role("button", name="Play Discovery 2", exact=True).click()
    if width == 390:
        page.locator(".track-select").nth(1).click()
        page.locator("#close-detail").click()
    actions = page.locator(".player #detail-actions")
    expect(actions.locator(".review-actions")).to_have_count(0)
    indicator = actions.get_by_role("img", name="Added to rekordbox: 1 Sept 2026")
    expect(indicator).to_be_visible()
    footer = page.locator(".player").bounding_box()
    provider = page.locator(".player .player-provider-link").bounding_box()
    status = indicator.bounding_box()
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


def test_native_playback_seek_pause_and_layout_continuity(browser_page):
    page = browser_page
    open_app(page, queue={"items": [item(), item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    calls = local_audio(page)
    expect(page.locator(".audio-player")).to_be_visible()
    assert not calls
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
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
    for tab in ["Discovery", "Connections", "Activity", "Shortcuts"]:
        page.get_by_role("tab", name=tab, exact=True).click()
        expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
        expect(page.locator("#playing strong")).to_have_text("Discovery 1")
        assert page.locator("audio").evaluate(
            "node => node === window.savedAudio && !node.paused && node.currentTime > 45"
        )
        assert page.locator(".audio-player").evaluate("node => node === window.savedControls")
    page.get_by_role("button", name="Recommendations", exact=True).click()
    expect(page.locator("#detail h2")).to_have_text("Discovery 1")
    page.set_viewport_size({"width": 390, "height": 900})
    page.locator(".track-select").first.click()
    page.locator("#close-detail").click()
    expect(page.locator("#compact-playback .audio-player")).to_be_visible()
    assert page.evaluate("window.savedAudio === document.querySelector('audio')")
    assert page.locator("audio").evaluate("node => !node.paused && node.currentTime > 45")
    page.get_by_role("button", name="Pause", exact=True).click()
    assert page.locator("audio").evaluate("node => node.paused")
    assert calls.count("POST") == 1
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Discovery", exact=True).click()
    expect(page.locator(".audio-player")).to_be_visible()
    footer = page.locator(".player").bounding_box()
    workspace = page.locator("main").bounding_box()
    assert workspace["y"] + workspace["height"] <= footer["y"]
    page.get_by_role("button", name="Next track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Next track", exact=True)).to_be_disabled()
    page.get_by_role("button", name="Previous track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 1")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Previous track", exact=True)).to_be_disabled()
    expect(page.get_by_role("tab", name="Discovery", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    page.get_by_role("button", name="Recommendations", exact=True).click()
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
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Discovery", exact=True).click()
    field = page.locator("textarea").first
    expect(field).to_be_visible()
    page.route("**/api/settings", lambda route: route.fulfill(json={}))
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
    assert calls.count("POST") == 3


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


def test_playback_errors_retry_and_stale_selection(browser_page):
    page = browser_page
    open_app(page, queue={"items": [item(), item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    page.route(
        "**/api/tracks/1/playback",
        lambda route: route.fulfill(status=502, json={"detail": "Tidal login expired."}),
    )
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.locator(".audio-player [role=status]")).to_have_text("Tidal login expired.")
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
        return audio.getAttribute('src') === '/api/tracks/2/playback' && !audio.paused;
    }""")
    pending[0].fulfill(json={"url": "/api/tracks/1/playback"})
    expect(page.locator(".audio-player [role=status]")).to_be_empty()
    assert page.locator("audio").get_attribute("src") == "/api/tracks/2/playback"
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_enabled()
