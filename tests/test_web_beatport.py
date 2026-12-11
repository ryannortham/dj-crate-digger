"""Beatport settings, safe artwork and provider-aware native listening, using local fixtures."""

import json

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_playback import local_audio

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services


def preview(track_id=1):
    return {
        "track_id": track_id,
        "title": f"Preview {track_id}",
        "artist": "Producer",
        "links": [
            {
                "provider": "beatport",
                "label": "Beatport",
                "playback_mode": "preview",
                "url": "https://www.beatport.com/track/track/7",
                "artwork_url": "https://geo-media.beatport.com/image_size/500x500/cover.jpg",
            }
        ],
        "facts": {
            "credits": [
                {
                    "name": "Producer",
                    "person_id": 7,
                    "role": "artist",
                    "artwork": [
                        {
                            "provider": "beatport",
                            "external_id": "42",
                            "url": None,
                            "profile_url": "https://www.beatport.com/artist/-/42",
                        }
                    ],
                }
            ]
        },
    }


@pytest.mark.parametrize("width", [390, 1440])
@pytest.mark.parametrize("theme", ["dark", "light"])
def test_beatport_only_preview_artwork_profile_and_native_audio(browser_page, width, theme):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    page.add_init_script(f'localStorage.setItem("crate-digger-theme", "{theme}")')
    calls = open_app(page, queue={"items": [preview()]})
    images = []

    def image(route):
        images.append(route.request.url)
        route.fulfill(
            body='<svg xmlns="http://www.w3.org/2000/svg" width="500" height="500"><rect width="500" height="500" fill="purple"/></svg>',
            content_type="image/svg+xml",
        )

    page.route("https://geo-media.beatport.com/**", image)
    page.reload()
    expect(page.locator(".row-cover img")).to_be_visible()
    if width <= 850:
        page.locator(".mini-identity").click()
    audio_calls = local_audio(page, "beatport")
    expect(page.locator(".audio-player")).not_to_contain_text("Beatport preview")
    expect(page.locator('#player-link [data-provider-logo="beatport"]')).to_be_visible()
    expect(
        page.locator("#player-link").get_by_role("link", name="Open in Tidal", exact=True)
    ).to_have_count(0)
    expect(page.get_by_role("link", name="Open in Beatport", exact=True)).to_be_visible()
    expect(
        page.locator("#playing").get_by_role("link", name="Producer", exact=True)
    ).to_have_attribute("href", "?view=people&person=7")
    assert not audio_calls
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    expect(page.locator("audio")).to_have_attribute(
        "src", "/api/tracks/1/playback?provider=beatport"
    )
    assert page.locator("audio").count() == 1
    page.get_by_role("button", name="Pause", exact=True).click()
    assert page.locator("audio").evaluate("node => node.paused")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert images and not any("playback" in path for method, path in calls)


@pytest.mark.parametrize("width", [390, 1440])
def test_prepared_fallback_updates_brand_without_a_source_selector(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    track = preview()
    track["links"].insert(
        0,
        {
            "provider": "tidal",
            "label": "Tidal",
            "playback_mode": "full",
            "url": "https://tidal.com/track/10",
        },
    )
    open_app(page, queue={"items": [track]})
    if width <= 850:
        page.locator(".mini-identity").click()
    calls = local_audio(page, "beatport")
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    expect(page.locator(".audio-player")).not_to_contain_text("Beatport preview")
    expect(page.locator('#player-link [data-provider-logo="beatport"]')).to_be_visible()
    expect(
        page.locator("#player-link").get_by_role("link", name="Open in Tidal", exact=True)
    ).to_have_count(0)
    expect(page.get_by_role("combobox", name="Playback source", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Pause", exact=True).click()
    assert page.locator("audio").evaluate("node => node.paused")
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    expect(page.locator("audio")).to_have_attribute(
        "src", "/api/tracks/1/playback?provider=beatport"
    )
    expect(
        page.locator("#player-link").get_by_role("link", name="Open in Tidal", exact=True)
    ).to_have_count(0)
    expect(page.locator('#player-link [data-provider-logo="beatport"]')).to_be_visible()
    expect(
        page.locator("#playing").get_by_role("button", name=track["title"], exact=True)
    ).to_be_visible()
    expect(page.locator("#player-link a")).to_have_attribute("href", track["links"][1]["url"])
    expect(page.locator(".audio-player").get_by_text("Beatport preview", exact=True)).to_have_count(
        0
    )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert calls.count("POST") == 1


def test_media_failure_tries_remaining_source_once_and_cancels_on_navigation(browser_page):
    page = browser_page
    track = preview()
    track["links"].insert(
        0,
        {
            "provider": "tidal",
            "label": "Tidal",
            "playback_mode": "full",
            "url": "https://tidal.com/track/10",
        },
    )
    open_app(page, queue={"items": [track, preview(2)]})
    local_audio(page, "beatport")
    attempts = []
    pending = []

    def fail_first(route):
        attempts.append(route.request.url)
        if "exclude=tidal" in route.request.url:
            pending.append(route)
        else:
            route.fulfill(
                json={
                    "url": "/api/tracks/1/playback?provider=tidal",
                    "provider": "tidal",
                    "label": "Tidal",
                    "mode": "full",
                }
            )

    page.route(
        "**/api/tracks/1/playback*",
        lambda route: fail_first(route) if route.request.method == "POST" else route.abort(),
    )
    with page.expect_request(lambda request: "exclude=tidal" in request.url):
        page.get_by_role("button", name="Play", exact=True).click()
    expect(page.get_by_role("button", name="Loading…", exact=True)).to_be_visible()
    assert len(attempts) == 2 and len(pending) == 1
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=preview(2)))
    page.get_by_role("button", name="Play Preview 2", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Preview 2")
    page.wait_for_function("""() => {
        const audio = document.querySelector('audio');
        return audio.getAttribute('src') === '/api/tracks/2/playback?provider=beatport'
            && !audio.paused;
    }""")
    pending[0].fulfill(
        json={
            "url": "/api/tracks/1/playback?provider=beatport",
            "provider": "beatport",
            "label": "Beatport",
            "mode": "preview",
        }
    )
    assert page.locator("audio").get_attribute("src") == "/api/tracks/2/playback?provider=beatport"
    assert page.locator("audio").evaluate("node => !node.paused")


def test_track_end_advances_from_full_source_to_a_preview_source(browser_page):
    page = browser_page
    first = preview()
    first["links"] = [
        {
            "provider": "tidal",
            "label": "Tidal",
            "playback_mode": "full",
            "url": "https://tidal.com/track/10",
        }
    ]
    open_app(page, queue={"items": [first, preview(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=preview(2)))
    local_audio(page)
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    page.locator("audio").evaluate("node => node.currentTime = node.duration - 0.1")
    expect(page.locator("#playing strong")).to_have_text("Preview 2")
    expect(page.locator(".audio-player")).not_to_contain_text("Beatport preview")
    expect(page.locator('#player-link [data-provider-logo="beatport"]')).to_be_visible()
    expect(
        page.locator("#player-link").get_by_role("link", name="Open in Tidal", exact=True)
    ).to_have_count(0)
    page.wait_for_function("!document.querySelector('audio').paused")


@pytest.mark.parametrize("width", [390, 1440])
def test_settings_capabilities_controls_reconciliation_and_disable(browser_page, tmp_path, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    services = Services(AppConfig(database={"path": tmp_path / "db"}))
    rows = services.integrations_list()
    beatport = next(row for row in rows if row["name"] == "beatport")
    open_app(page, integrations=rows)
    writes = []

    def save(route):
        body = json.loads(route.request.post_data)
        writes.append(body)
        field = next(field for field in beatport["fields"] if field["key"] == body["field"])
        if field["type"] == "password":
            field["configured"] = True
        else:
            field["value"] = body["value"]
        if body["field"] == "enabled":
            beatport["enabled"] = body["value"]
        # Settings must reconcile a persisted ordinary field even after an HTTP failure.
        route.fulfill(status=500 if body["field"] == "enabled" else 200, json=beatport)

    page.route("**/api/integrations/provider/beatport", save)
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Connections", exact=True).click()

    card = page.get_by_role("group", name="Beatport", exact=True)
    expect(card.get_by_text("Not connected", exact=True)).to_have_count(0)
    expect(card.get_by_label("Login mode", exact=True)).to_have_count(0)
    expect(card.get_by_label("Application client ID", exact=True)).to_have_count(0)
    expect(card.get_by_label("Application client secret", exact=True)).to_have_count(0)
    expect(card.get_by_label("Beatport username", exact=True)).to_be_visible()
    expect(card.get_by_label("Beatport username", exact=True)).to_have_attribute("type", "text")
    expect(card.get_by_label("Beatport password", exact=True)).to_have_attribute("type", "password")
    expect(card.get_by_text("Access unverified", exact=True)).to_have_count(0)
    expect(card.get_by_text("Full playback", exact=True)).to_have_count(0)
    expect(card.get_by_text("Not supported", exact=False)).to_have_count(0)
    expect(card.get_by_label("Prefer other playback sources", exact=True)).to_have_count(0)
    expect(card.get_by_label("Fill missing artwork", exact=True)).to_have_count(0)
    expect(card.get_by_role("button", name="Sign in to Beatport", exact=True)).to_be_disabled()
    card.get_by_label("Enable Beatport", exact=True).click()
    expect(card.get_by_role("button", name="Sign in to Beatport", exact=True)).to_be_visible()
    expect(card.get_by_label("Tracks to match", exact=True)).to_have_count(0)
    card.get_by_label("Beatport username", exact=True).fill("account-fixture-username")
    with page.expect_response(
        lambda response: (
            response.request.method == "PATCH"
            and '"username"' in (response.request.post_data or "")
        )
    ):
        card.get_by_label("Beatport username", exact=True).press("Tab")
    expect(card.get_by_label("Beatport username", exact=True)).to_have_value(
        "account-fixture-username"
    )
    card.get_by_label("Beatport password", exact=True).fill("account-fixture-password")
    with page.expect_response(
        lambda response: (
            response.request.method == "PATCH" and "password" in (response.request.post_data or "")
        )
    ):
        card.get_by_label("Beatport password", exact=True).press("Tab")
    expect(card.get_by_label("Beatport password", exact=True)).to_have_value("")
    page.get_by_role("tab", name="Activity", exact=True).click()
    page.get_by_role("tab", name="Connections", exact=True).click()
    expect(card.get_by_label("Prefer other playback sources", exact=True)).to_have_count(0)
    expect(card.get_by_text("Couldn’t save.", exact=False)).to_have_count(0)
    expect(card.get_by_label("Tracks to match", exact=True)).to_have_count(0)
    card.get_by_label("Enable Beatport", exact=True).click()
    expect(card.get_by_role("button", name="Sign in to Beatport", exact=True)).to_be_disabled()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert all(set(write) == {"field", "value"} for write in writes)


@pytest.mark.parametrize("connected", [False, True])
def test_settings_connect_reconnect_and_failed_capability_check(browser_page, tmp_path, connected):
    page = browser_page
    services = Services(AppConfig(database={"path": tmp_path / "db"}))
    services.config.providers["beatport"].enabled = True
    row = next(item for item in services.integrations_list() if item["name"] == "beatport")
    row["connection"]["connected"] = connected
    open_app(page, integrations=[row])
    starts = []

    def run(route):
        if route.request.method != "POST":
            route.fallback()
            return
        starts.append(json.loads(route.request.post_data))
        row["connection"]["connected"] = True
        route.fulfill(
            json={
                "id": 7,
                "kind": "integrations-login",
                "status": "done",
                "result": {"logged_in": True},
            }
        )

    page.route("**/api/runs", run)
    page.route(
        "**/api/integrations/provider/beatport/check",
        lambda route: route.fulfill(
            json={
                "status": "failed",
                "message": "Beatport has not granted application catalogue access.",
            }
        ),
    )
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Connections", exact=True).click()

    page.get_by_role(
        "button",
        name="Reconnect Beatport" if connected else "Sign in to Beatport",
        exact=True,
    ).click()
    expect(page.get_by_role("button", name="Reconnect Beatport", exact=True)).to_be_enabled()
    assert starts == [{"kind": "integrations-login", "params": {"name": "beatport"}}]
    page.get_by_role("button", name="Test Beatport connection", exact=True).click()
    expect(
        page.locator('[data-slot="toast"][data-type="error"] [data-slot="toast-title"]')
    ).to_have_count(0)
    expect(
        page.locator('[data-slot="toast"][data-type="error"] [data-slot="toast-description"]')
    ).to_have_text("Couldn’t connect to Beatport. Check its settings.")
    expect(
        page.get_by_role("group", name="Beatport", exact=True).get_by_role("alert")
    ).to_have_count(0)
    expect(page.get_by_text("Test passed", exact=True)).to_have_count(0)
