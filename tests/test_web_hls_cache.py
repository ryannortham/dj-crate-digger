"""HLS preloading and refresh restoration through the real authenticated relay."""

from collections import Counter
from urllib.parse import urlsplit

import httpx
import pytest
from auth_helpers import OwnerClient as TestClient
from auth_helpers import create_owner_app as create_app
from conftest import add_set
from playwright.sync_api import expect
from test_soundcloud_playback import account_stream
from test_web_browser import open_app
from test_web_playback import item, local_audio
from test_web_soundcloud import FIXTURES, force_hlsjs, soundcloud_track

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.integrations.soundcloud.account import AccountSession
from crate_digger.integrations.soundcloud.plugin import SoundCloud


@pytest.fixture(params=["chromium", "firefox"])
def hls_page(web_playwright, request):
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


@pytest.fixture
def relay(tmp_path, monkeypatch):
    monkeypatch.setenv("CRATE_DIGGER_SOUNDCLOUD_ACCOUNT_TOKEN", "private-token")
    monkeypatch.setattr(AccountSession, "stream", lambda self, external_id: account_stream())
    requests = Counter()

    def respond(request):
        requests[request.url.path] += 1
        if request.url.host == "playback.media-streaming.soundcloud.cloud":
            if request.url.path.endswith(".m3u8"):
                return httpx.Response(
                    200,
                    text=(FIXTURES / "playlist.m3u8").read_text(),
                    headers={"Content-Type": "application/vnd.apple.mpegurl"},
                )
            body = (FIXTURES / request.url.path.rsplit("/", 1)[-1]).read_bytes()
            return httpx.Response(200, content=body, headers={"Content-Type": "audio/mp4"})
        pytest.fail(f"Unexpected upstream request: {request.url.host}")

    initialise = SoundCloud.__init__
    monkeypatch.setattr(
        SoundCloud,
        "__init__",
        lambda self, settings: initialise(self, settings, httpx.MockTransport(respond)),
    )
    services = Services(
        AppConfig.model_validate(
            {
                "database": {"path": str(tmp_path / "db")},
                "providers": {
                    "soundcloud": {
                        "enabled": True,
                        "session_path": str(tmp_path / "session.json"),
                    }
                },
            }
        )
    )
    add_set(services.db, "https://example.test/set", ["DJ"], ["A - First", "B - Second"])
    with services.db.connect() as conn:
        for tid in (1, 2):
            services.db.links.set(
                conn, tid, "soundcloud", "7", "https://soundcloud.com/uploader/track", 100
            )
    with TestClient(create_app(services, token="fixture")) as client:

        def connect(page, tid):
            page.expose_function("relayRequests", lambda: dict(requests))
            poll = (
                "setInterval(async () => { window.relayState = await window.relayRequests(); }, 20)"
            )
            page.add_init_script(poll)
            page.evaluate(poll)

            def route(request):
                url = urlsplit(request.request.url)
                response = client.request(
                    request.request.method,
                    url.path + (f"?{url.query}" if url.query else ""),
                    headers={
                        "Authorization": "Bearer fixture",
                        **{
                            name: value
                            for name, value in request.request.headers.items()
                            if name.lower() == "range"
                        },
                    },
                )
                request.fulfill(
                    status=response.status_code,
                    body=response.content,
                    headers=dict(response.headers),
                )

            page.route(f"**/api/tracks/{tid}/playback*", route)

        yield connect, requests


@pytest.mark.parametrize("native", [False, True])
def test_hls_next_track_fetches_audio_before_selection(hls_page, relay, native):
    page = hls_page
    if not native:
        force_hlsjs(page)
    following = {**soundcloud_track(), "track_id": 2, "title": "Next HLS"}
    open_app(page, queue={"items": [item(), following]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=following))
    local_audio(page)
    connect, requests = relay
    connect(page, 2)
    page.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    page.wait_for_function("window.relayState?.['/track/segment2.m4s'] === 1")
    assert requests["/track/init.mp4"] == 1
    for index in range(3):
        assert requests[f"/track/segment{index}.m4s"] == 1
    assert requests["/track/segment3.m4s"] == 0
    before = requests.copy()
    expect(page.locator("#playing strong")).to_have_text("Discovery 1")
    page.get_by_role("button", name="Next track", exact=True).click()
    page.wait_for_function(
        "!document.querySelector('audio').paused && document.querySelector('audio').currentTime > 0"
    )
    expect(page.locator("#playing strong")).to_have_text("Next HLS")
    for path in before:
        assert requests[path] == before[path]
    expect(page.locator("audio")).to_have_count(1)


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("paused", [False, True])
def test_hls_refresh_uses_relay_buffers_and_saved_position(hls_page, relay, native, paused):
    page = hls_page
    if not native:
        force_hlsjs(page)
    track = soundcloud_track()
    open_app(page, queue={"items": [track]})
    page.route("**/api/tracks/1", lambda route: route.fulfill(json=track))
    connect, requests = relay
    connect(page, 1)
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0.1")
    page.locator("audio").evaluate("audio => audio.currentTime = 21")
    page.wait_for_function("document.querySelector('audio').currentTime >= 21")
    if paused:
        page.get_by_role("button", name="Pause", exact=True).click()
    page.wait_for_function("window.relayState?.['/track/segment3.m4s'] === 1")
    before = requests.copy()
    page.reload()
    page.wait_for_function("document.querySelector('audio')?.currentTime >= 21")
    if paused:
        assert page.locator("audio").evaluate("audio => audio.paused")
    else:
        page.wait_for_function("!document.querySelector('audio').paused")
    assert requests == before
    expect(page.locator("audio")).to_have_count(1)
