"""Playback queue drawer behaviour."""

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_playback import item, local_audio


@pytest.mark.parametrize("motion", ["reduce", "no-preference"])
@pytest.mark.parametrize("mobile", [False, True])
def test_play_queue_dismissal_and_selection(browser_page, mobile, motion):
    page = browser_page
    page.emulate_media(reduced_motion=motion)
    if mobile:
        page.set_viewport_size({"width": 390, "height": 844})
    open_app(page, queue={"items": [item(), item(2), item(3)]})
    for track_id in (2, 3):
        page.route(
            f"**/api/tracks/{track_id}",
            lambda route, request, track_id=track_id: route.fulfill(json=item(track_id)),
        )
    local_audio(page)
    if mobile:
        page.locator(".track-select").first.click()
        page.locator(".mini-identity").click()
    else:
        page.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    trigger = page.get_by_role("button", name="Play queue", exact=True)
    trigger.click()
    drawer = page.get_by_role("dialog", name="Play queue", exact=True)
    expect(drawer).to_be_visible()
    expect(drawer.locator(".play-queue-track")).to_have_count(3)
    if not mobile:
        inspector = page.locator("aside#inspector")
        if inspector.count() and inspector.bounding_box()["width"] >= 100:
            toast_width = page.locator('[data-slot="toast-viewport"]').evaluate(
                "el => el.getBoundingClientRect().width"
            )
            assert abs(drawer.bounding_box()["width"] - toast_width) < 2
            toast_bottom = page.locator('[data-slot="toast-viewport"]').evaluate(
                "el => el.getBoundingClientRect().bottom"
            )
            drawer_box = drawer.bounding_box()
            assert abs(drawer_box["y"] + drawer_box["height"] - toast_bottom) < 2
    expect(drawer).to_have_css("overflow", "hidden")
    backdrop = page.locator(".play-queue-backdrop")
    expect(backdrop).to_have_css("backdrop-filter", "blur(6px)")
    if mobile:
        assert backdrop.bounding_box()["height"] == page.viewport_size["height"]
    else:
        assert (
            backdrop.bounding_box()["height"] <= page.locator("footer.player").bounding_box()["y"]
        )
    drawer.get_by_role("button", name="Discovery 2 Producer", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    expect(drawer.locator(".play-queue-track")).to_have_count(3)
    expect(drawer.get_by_role("heading", name="Previous", exact=True)).to_be_visible()
    expect(drawer.locator(".play-queue-track").first).to_contain_text("Discovery 1")
    drawer.get_by_role("button", name="Discovery 3 Producer", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 3")
    expect(drawer.locator(".play-queue-track")).to_have_count(2)
    expect(drawer.locator(".play-queue-track").first).to_contain_text("Discovery 2")
    if motion == "no-preference":
        page.wait_for_function("!document.getAnimations().some(a => a.id === 'track-crossfade')")
    if not mobile:
        page.locator('footer button[aria-label="Mute"]').hover()
        tooltip = page.get_by_role("tooltip", name="Mute", exact=True)
        expect(tooltip).to_be_visible()
        assert int(tooltip.evaluate("el => getComputedStyle(el).zIndex")) > 61
        drawer.get_by_role("button", name="Close play queue").hover()
        page.keyboard.press("Escape")
        expect(tooltip).not_to_be_visible()
    page.keyboard.press("Escape")
    expect(drawer).not_to_be_visible()
    expect(trigger).to_be_focused()
    trigger.click()
    if mobile:
        drawer.get_by_role("button", name="Close play queue").click()
    else:
        page.mouse.click(2, 2)
    expect(drawer).not_to_be_visible()
    expect(trigger).to_be_focused()


@pytest.mark.parametrize("mobile", [False, True])
def test_play_queue_preserves_player_shortcuts(browser_page, mobile):
    page = browser_page
    if mobile:
        page.set_viewport_size({"width": 390, "height": 844})
    open_app(page, queue={"items": [item(), item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    local_audio(page)
    if mobile:
        page.locator(".mini-identity").click()
    page.get_by_role("button", name="Play queue", exact=True).click()
    drawer = page.get_by_role("dialog", name="Play queue", exact=True)
    expect(drawer).to_be_focused()
    page.keyboard.press("Space")
    page.wait_for_function(
        "!document.querySelector('audio').paused && document.querySelector('audio').currentTime > 0"
    )
    page.keyboard.press("Space")
    page.wait_for_function("document.querySelector('audio').paused")
    page.keyboard.press("ArrowDown")
    expect(page.locator(".track-row.selected")).to_contain_text("Discovery 2")
    expect(drawer).to_be_visible()
    row = drawer.get_by_role("button", name="Discovery 2 Producer", exact=True)
    row.click()
    page.wait_for_function(
        "!document.querySelector('audio').paused && document.querySelector('audio').currentTime > 0"
    )
    row.press("Space")
    page.wait_for_function("document.querySelector('audio').paused")
    row.press("Space")
    page.wait_for_function(
        "!document.querySelector('audio').paused && document.querySelector('audio').currentTime > 0"
    )
    expect(drawer).to_be_visible()
    page.keyboard.press("ArrowUp")
    expect(page.locator(".track-row.selected")).to_contain_text("Discovery 1")
    with page.expect_request("**/api/tracks/1/review") as review:
        page.keyboard.press("l")
    assert review.value.post_data_json == {"verdict": "up"}
    page.keyboard.press("Escape")
    expect(drawer).not_to_be_visible()


def test_previous_follows_actual_playback_when_jumping_queue(browser_page):
    page = browser_page
    open_app(page, queue={"items": [item(), item(2), item(3)]})
    for track_id in (2, 3):
        page.route(
            f"**/api/tracks/{track_id}",
            lambda route, request, track_id=track_id: route.fulfill(json=item(track_id)),
        )
    local_audio(page)
    page.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    page.get_by_role("button", name="Play Discovery 3", exact=True).click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    page.get_by_role("button", name="Play queue", exact=True).click()
    drawer = page.get_by_role("dialog", name="Play queue", exact=True)
    expect(drawer.locator(".play-queue-track")).to_have_count(2)
    expect(drawer.locator(".play-queue-track").first).to_contain_text("Discovery 1")
    expect(drawer).to_be_focused()
    # Pause/resume must not replace the last distinct track with the current one.
    page.keyboard.press("Space")
    page.wait_for_function("document.querySelector('audio').paused")
    page.keyboard.press("Space")
    page.wait_for_function("!document.querySelector('audio').paused")
    expect(drawer.locator(".play-queue-track").first).to_contain_text("Discovery 1")
    drawer.locator(".play-queue-track").first.click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 1")
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    expect(drawer.locator(".play-queue-track").first).to_contain_text("Discovery 3")


def test_previous_button_walks_actual_playback_history(browser_page):
    page = browser_page
    open_app(page, queue={"items": [item(), item(2), item(3)]})
    for track_id in (2, 3):
        page.route(
            f"**/api/tracks/{track_id}",
            lambda route, request, track_id=track_id: route.fulfill(json=item(track_id)),
        )
    local_audio(page)
    previous = page.get_by_role("button", name="Previous track", exact=True)
    expect(previous).to_be_disabled()
    for track_id in (1, 3, 2):
        page.get_by_role("button", name=f"Play Discovery {track_id}", exact=True).click()
        page.wait_for_function("document.querySelector('audio').currentTime > 0")
    for track_id in (3, 1):
        previous.click()
        expect(page.locator("#playing strong")).to_have_text(f"Discovery {track_id}")
        page.wait_for_function("document.querySelector('audio').currentTime > 0")
    expect(previous).to_be_disabled()


@pytest.mark.parametrize("verdict", ["up", "down", "dismiss"])
def test_review_removes_track_from_next_up_and_advancement(browser_page, verdict):
    page = browser_page
    open_app(page, queue={"items": [item(), item(2), item(3)]})
    for track_id in (2, 3):
        page.route(
            f"**/api/tracks/{track_id}",
            lambda route, request, track_id=track_id: route.fulfill(json=item(track_id)),
        )
    page.route("**/api/tracks/2/review", lambda route: route.fulfill(json={}))
    local_audio(page)
    page.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    row = page.locator('.track-row[data-outcome-track-id="2"]')
    row.locator(".track-select").click()
    label = {"up": "Like", "down": "Dislike", "dismiss": "Skip"}[verdict]
    page.locator("#detail").get_by_role("button", name=f"{label} Discovery 2", exact=True).click()
    page.get_by_role("button", name="Play queue", exact=True).click()
    drawer = page.get_by_role("dialog", name="Play queue", exact=True)
    expect(drawer.get_by_role("button", name="Discovery 2 Producer", exact=True)).to_have_count(0)
    expect(drawer.get_by_role("button", name="Discovery 3 Producer", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Next track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 3")
