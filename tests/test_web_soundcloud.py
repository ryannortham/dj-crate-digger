"""Native SoundCloud playback using local silent AAC HLS, without embeds or network.

Fixture: ffmpeg anullsrc, 30 seconds, AAC mono 32k, HLS fMP4 with ten-second segments.
"""

from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_playback import item, local_audio

FIXTURES = Path(__file__).parent / "fixtures" / "hls"


def force_hlsjs(page):
    page.add_init_script("""const canPlayType = HTMLMediaElement.prototype.canPlayType;
        HTMLMediaElement.prototype.canPlayType = function(type) {
            return type === 'application/vnd.apple.mpegurl' ? '' : canPlayType.call(this, type);
        };""")


def soundcloud_track():
    return {
        **item(),
        "links": [
            {
                "provider": "soundcloud",
                "label": "SoundCloud",
                "playback_mode": "full",
                "url": "https://soundcloud.com/uploader/track",
            }
        ],
    }


def local_hls(page, *, broken=False, native=False, track_id=1, codec=None):
    calls = []
    playlist = (FIXTURES / "playlist.m3u8").read_text()
    for name in ["init.mp4", *[f"segment{index}.m4s" for index in range(4)]]:
        playlist = playlist.replace(name, f"?provider=soundcloud&resource={name}")

    def relay(route):
        request = route.request
        if parse_qs(urlsplit(request.url).query).get("provider") == ["tidal"]:
            route.fallback()
            return
        calls.append(request)
        if request.method == "POST":
            route.fulfill(
                json={
                    "url": f"/api/tracks/{track_id}/playback?provider=soundcloud",
                    **({"codec": codec} if codec else {}),
                    "provider": "soundcloud",
                    "label": "SoundCloud",
                    "mode": "full",
                    "format": "hls",
                    "attribution": {
                        "uploader": "Uploader",
                        "uploader_url": "https://soundcloud.com/uploader",
                    },
                }
            )
        elif broken:
            route.fulfill(status=502, body="unavailable")
        else:
            resource = parse_qs(urlsplit(request.url).query).get("resource", [None])[0]
            if resource:
                if not native:
                    assert request.headers["x-crate-digger-web"] == "1"
                assert resource in {"init.mp4", *[f"segment{i}.m4s" for i in range(4)]}
                route.fulfill(body=(FIXTURES / resource).read_bytes(), content_type="audio/mp4")
            else:
                route.fulfill(body=playlist, content_type="application/vnd.apple.mpegurl")

    page.route(f"**/api/tracks/{track_id}/playback*", relay)
    return calls


def test_soundcloud_plays_seeks_pauses_and_switches_using_the_same_audio_element(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 390, "height": 900})
    track = soundcloud_track()
    track["links"][0]["artwork_url"] = "https://i1.sndcdn.com/artworks-example-t500x500.jpg"
    open_app(page, queue={"items": [track, item(2)]})
    page.route("**/api/tracks/1", lambda route: route.fulfill(json=track))
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    page.route(
        "https://i1.sndcdn.com/**",
        lambda route: route.fulfill(
            body='<svg xmlns="http://www.w3.org/2000/svg" width="500" height="500"><rect width="500" height="500" fill="purple"/></svg>',
            content_type="image/svg+xml",
        ),
    )
    page.reload()
    expect(page.locator(".row-cover img").first).to_be_visible()
    page.locator(".row-details").first.click()
    expect(page.locator(".hero-cover img")).to_be_visible()
    expect(page.locator(".hero-cover")).to_have_attribute("data-artwork", "ready")
    assert not page.locator("audio").get_attribute("src")
    page.locator("#close-detail").click()
    local_audio(page)
    calls = local_hls(page, native=True)
    page.evaluate("window.savedAudio = document.querySelector('audio')")
    page.get_by_role("button", name=f"Play {track['title']}", exact=True).click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0.1")
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    expect(page.locator("#playing")).not_to_contain_text("uploaded by")
    expect(page.get_by_role("dialog", name="Now playing", exact=True)).to_be_visible()
    logo = page.locator('svg[data-provider-logo="soundcloud"]')
    expect(logo).to_have_attribute("fill", "currentColor")
    expect(logo).to_have_css("width", "24px")
    expect(logo).to_have_css("height", "24px")
    expect(page.locator("iframe")).to_have_count(0)
    page.get_by_role("button", name="Pause", exact=True).click()
    assert page.locator("audio").evaluate("element => element.paused")
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    slider = page.get_by_role("slider", name="Playback position")
    bar = slider.locator("xpath=ancestor::*[@data-slot='slider']").bounding_box()
    page.mouse.click(bar["x"] + bar["width"] * 0.75, bar["y"] + bar["height"] / 2)
    slider.press("ArrowRight")
    page.wait_for_function("document.querySelector('audio').currentTime > 20")
    # Stay away from the end while checking responsive continuity.
    page.locator("audio").evaluate("element => element.currentTime = 5")
    page.locator("#close-detail").click()
    page.get_by_role("button", name="Settings", exact=True).click()
    expect(page.get_by_role("button", name="Pause", exact=True)).to_be_visible()
    page.set_viewport_size({"width": 1440, "height": 900})
    assert page.evaluate("window.savedAudio === document.querySelector('audio')")
    assert page.locator("audio").evaluate("element => !element.paused")
    page.get_by_role("button", name="Next track", exact=True).click()
    page.wait_for_function(
        """() => {
            const audio = document.querySelector('audio');
            return (audio.getAttribute('src') === '/api/tracks/2/playback' ||
                audio.src.startsWith('blob:')) && !audio.paused;
        }"""
    )
    assert page.evaluate("window.savedAudio === document.querySelector('audio')")
    expect(page.locator("#playing")).not_to_contain_text("Uploader")
    assert sum(request.method == "POST" for request in calls) == 1
    assert any("resource=segment" in request.url for request in calls)


def test_fatal_hls_error_tries_another_saved_source(browser_page):
    page = browser_page
    force_hlsjs(page)
    track = soundcloud_track()
    track["links"].extend(item()["links"])
    open_app(page, queue={"items": [track]})
    page.route("**/api/tracks/1", lambda route: route.fulfill(json=track))
    local_audio(page, "tidal")
    calls = local_hls(page, broken=True)

    def prepare(route):
        if "exclude=soundcloud" in route.request.url:
            route.fulfill(
                json={
                    "url": "/api/tracks/1/playback?provider=tidal",
                    "provider": "tidal",
                    "label": "Tidal",
                    "mode": "full",
                }
            )
        else:
            route.fallback()

    # Route only preparation retries; let the SoundCloud manifest fail.
    page.route("**/api/tracks/1/playback?exclude=*", prepare)
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function(
        "document.querySelector('audio').getAttribute('src') === '/api/tracks/1/playback?provider=tidal' && !document.querySelector('audio').paused",
        timeout=20000,
    )
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_have_count(0)
    assert calls


def test_soundcloud_stream_failure_uses_error_toast_and_can_retry(browser_page):
    page = browser_page
    force_hlsjs(page)
    page.set_viewport_size({"width": 390, "height": 900})
    track = soundcloud_track()
    open_app(page, queue={"items": [track]})
    page.route("**/api/tracks/1", lambda route: route.fulfill(json=track))
    calls = local_hls(page)
    page.get_by_role("button", name=f"Play {track['title']}", exact=True).click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0.1")
    player = page.get_by_role("dialog", name="Now playing", exact=True)
    height = player.locator(".audio-player").bounding_box()["height"]
    page.locator("audio").evaluate("audio => audio.dispatchEvent(new Event('error'))")
    notification = player.locator('[data-slot="toast"][data-type="error"]')
    expect(notification).to_have_count(1)
    expect(notification).to_contain_text("Playback stopped.")
    expect(notification.locator('[data-slot="toast-description"]')).to_be_visible()
    expect(notification.locator('[data-slot="toast-icon"]')).to_be_visible()
    assert notification.bounding_box()["width"] <= 390
    expect(page.locator(".playback-status")).to_have_count(0)
    assert player.locator(".audio-player").bounding_box()["height"] == height
    # The shared toast action reconnects the same selected recording.
    notification.locator('[data-slot="toast-action"]').click()
    page.wait_for_function(
        "document.querySelector('audio').currentTime > 0.1 && !document.querySelector('audio').paused"
    )
    expect(notification).to_have_count(0)
    expect(player).to_be_visible()
    assert sum(request.method == "POST" for request in calls) == 2
