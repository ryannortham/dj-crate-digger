"""Playback queue drawer behaviour."""

from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_playback import check_phone_transport, item, local_audio
from web_helpers import check_phone_brand


def test_play_queue_dismissal_and_selection(browser_page):
    page = browser_page
    page.emulate_media(reduced_motion="no-preference")
    open_app(page, queue={"items": [item(), item(2), item(3)]})
    for track_id in (2, 3):
        page.route(
            f"**/api/tracks/{track_id}",
            lambda route, request, track_id=track_id: route.fulfill(json=item(track_id)),
        )
    local_audio(page)
    page.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    trigger = page.get_by_role("button", name="Play queue", exact=True)
    trigger.click()
    drawer = page.get_by_role("dialog", name="Play queue", exact=True)
    expect(drawer).to_be_visible()
    expect(drawer.locator(".play-queue-track")).to_have_count(3)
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
    assert backdrop.bounding_box()["height"] <= page.locator("footer.player").bounding_box()["y"]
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
    page.wait_for_function("!document.getAnimations().some(a => a.id === 'track-crossfade')")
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
    page.mouse.click(2, 2)
    expect(drawer).not_to_be_visible()
    expect(trigger).to_be_focused()

    # Verify player and review shortcuts while the phone play queue drawer is open.
    page.emulate_media(reduced_motion="reduce")
    page.set_viewport_size({"width": 390, "height": 844})
    page.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.get_by_role("button", name="Pause", exact=True).click()
    page.locator(".mini-identity").click()
    page.get_by_role("button", name="Play queue", exact=True).click()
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


def test_phone_back_closes_queue_before_player_and_rotation_keeps_audio(web_browser):
    page = web_browser.new_page(
        viewport={"width": 430, "height": 932},
        has_touch=True,
        is_mobile=True,
        reduced_motion="reduce",
    )
    open_app(page, queue={"items": [item(), item(2)]})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=item(2)))
    local_audio(page)
    page.get_by_role("button", name="Play Discovery 1", exact=True).tap()
    page.get_by_role("button", name="Pause", exact=True).tap()
    page.locator(".mini-identity").tap()
    player = page.get_by_role("dialog", name="Now playing", exact=True)
    audio = page.locator("audio").element_handle()
    for width, height in [(320, 568), (390, 844), (932, 430), (430, 932)]:
        page.set_viewport_size({"width": width, "height": height})
        expect(player).to_be_visible()
        check_phone_brand(player, centre=22 if height <= 760 else 30)
        expect(page.locator("#nav")).to_have_count(0)
        expect(page.get_by_role("tooltip")).to_have_count(0)
        check_phone_transport(page)
        expect(player.get_by_role("button", name="Enable sound")).to_have_count(0)
        navigation = []
        for name in ("Track details", "Play queue"):
            button = player.get_by_role("button", name=name, exact=True)
            expect(button).to_be_in_viewport(ratio=1)
            navigation.append(button.bounding_box())
        details, queue = navigation
        assert details["height"] == queue["height"] >= 44
        assert abs(details["width"] - queue["width"]) < 1
        assert abs(details["y"] - queue["y"]) < 1
        assert audio.evaluate("node => node === document.querySelector('audio') && node.paused")
    page.get_by_role("button", name="Play queue", exact=True).tap()
    drawer = page.get_by_role("dialog", name="Play queue", exact=True)
    expect(drawer).to_be_visible()
    expect(page.locator('[role="dialog"]')).to_have_count(1)
    expect(player).to_be_hidden()
    expect(drawer).to_be_focused()
    expect(page.locator("#sheet-embed")).to_be_hidden()
    check_phone_brand(drawer)
    page.get_by_role("button", name="Settings", exact=True).tap()
    expect(page.get_by_role("navigation", name="Settings sections")).to_be_visible()
    expect(drawer).to_be_hidden()
    expect(player).to_be_hidden()
    page.go_back()
    expect(drawer).to_be_visible()
    expect(player).to_be_hidden()
    assert audio.evaluate("node => node === document.querySelector('audio') && node.paused")
    page.go_back()
    expect(drawer).to_be_hidden()
    expect(player).to_be_visible()
    expect(player.get_by_role("button", name="Play queue", exact=True)).to_be_focused()
    # An interrupted transition must leave the sheet and its viewport in place.
    page.emulate_media(reduced_motion="no-preference")
    page.evaluate("""() => {
        window.sheet = document.querySelector('#inspector');
        window.viewport = document.querySelector('#sheet-detail [data-slot=scroll-area-viewport]');
        document.documentElement.style.setProperty('--motion-content', '1500ms');
    }""")
    player.get_by_role("button", name="Play queue", exact=True).tap()
    expect(drawer).to_be_visible()
    page.wait_for_function("document.getAnimations().some(a => a.animationName === 'player-in')")
    assert page.evaluate("""() => {
        const animations = document.getAnimations();
        return animations.some(a => a.animationName === 'player-in' &&
            a.effect.getTiming().duration === 1500) &&
            !animations.some(a => a.effect.pseudoElement?.includes('workspace'));
    }""")
    page.go_back()
    expect(player).to_be_visible()
    page.wait_for_function("!document.activeViewTransition")
    assert page.evaluate("""() => window.sheet === document.querySelector('#inspector') &&
        window.viewport === document.querySelector('#sheet-detail [data-slot=scroll-area-viewport]')""")
    page.evaluate("document.documentElement.style.removeProperty('--motion-content')")
    page.emulate_media(reduced_motion="reduce")
    player.get_by_role("button", name="Track details", exact=True).tap()
    details = page.get_by_role("dialog", name="Track details", exact=True)
    expect(details.locator("#detail-heading h2")).to_have_text("Discovery 1")
    assert page.evaluate("""() => !document.activeViewTransition &&
        window.viewport === document.querySelector('#sheet-detail [data-slot=scroll-area-viewport]')""")
    audio.evaluate("node => node.dispatchEvent(new Event('ended'))")
    expect(details.locator(".mini-identity")).to_have_accessible_name("Now playing: Discovery 2")
    expect(details.locator("#detail-heading h2")).to_have_text("Discovery 1")
    expect(details.get_by_role("button", name="Like Discovery 1", exact=True)).to_be_visible()
    page.go_back()
    expect(player.locator("#playing strong")).to_have_text("Discovery 2")
    player.get_by_role("button", name="Pause", exact=True).tap()
    page.go_back()
    expect(player).to_be_hidden()
    expect(page.locator(".mobile-mini")).to_be_visible()

    # The full-screen sheet should fade over the library with only a short lift.
    page.emulate_media(reduced_motion="no-preference")
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-panel', '1200ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
    }""")
    page.locator(".mini-identity").tap()
    for state in ("open", "closed"):
        if state == "closed":
            page.go_back()
        sheet = page.locator(f'.now-playing-sheet[data-state="{state}"]')
        midpoint = sheet.evaluate("""el => {
            for (const animation of el.getAnimations()) {
                animation.pause();
                animation.currentTime = 600;
            }
            const point = [Number(getComputedStyle(el).opacity), el.getBoundingClientRect().top];
            if (el.dataset.state === 'open')
                for (const animation of el.getAnimations()) animation.finish();
            return point;
        }""")
        assert midpoint == [0.5, 12]
    page.go_forward()
    opening = page.locator('.now-playing-sheet[data-state="open"]')
    assert (
        opening.evaluate("""el => el.getAnimations().find(a =>
        a.transitionProperty === 'opacity').effect.getKeyframes()[0].opacity""")
        == "0.5"
    )
    page.emulate_media(reduced_motion="reduce")
    page.go_back()
    expect(player).to_be_hidden()
    page.get_by_role("button", name="Dismiss player").tap()
    expect(page.locator(".mobile-mini")).to_have_count(0)
    expect(page.locator("#tracks")).to_be_visible()
