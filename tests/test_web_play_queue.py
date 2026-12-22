"""Playback queue drawer behaviour."""

from playwright.sync_api import expect
from test_web_browser import mock_routes, open_app
from test_web_playback import check_phone_transport, item, local_audio, use_css_player_backdrop
from test_web_review_controls import swipe
from web_helpers import check_phone_brand, check_phone_navigation, settle


def check_player_return(page, offset):
    # Inspect both snapshots before finishing early. A second sheet entrance
    # would expose the library through the incoming page.
    page.wait_for_function("document.getAnimations().some(a => a.animationName === 'page-in')")
    assert page.evaluate(
        """offset => {
        const animations = document.getAnimations();
        const sheet = document.querySelector('.now-playing-sheet');
        const incoming = animations.find(a => a.animationName === 'page-in').effect;
        const outgoing = animations.find(a => a.animationName === 'page-out').effect;
        const start = incoming.getKeyframes()[0];
        const end = outgoing.getKeyframes().at(-1);
        const from = new DOMMatrix(start.transform);
        const to = new DOMMatrix(end.transform);
        const correct = start.opacity === '0' && end.opacity === '0' &&
            from.m41 === offset[0] && from.m42 === offset[1] &&
            from.m41 === -to.m41 && from.m42 === -to.m42 &&
            getComputedStyle(sheet).opacity === '1' && sheet.getBoundingClientRect().top === 0 &&
            !animations.some(a => a.effect.pseudoElement?.includes('player-body') ||
                a.id === 'queue-promote');
        document.activeViewTransition.skipTransition();
        return correct;
    }""",
        offset,
    )
    page.wait_for_function("!document.activeViewTransition")


def test_play_queue_dismissal_and_selection(browser_page):
    page = browser_page
    page.emulate_media(reduced_motion="no-preference")
    use_css_player_backdrop(page)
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
    grips = drawer.locator("button.queue-grip")
    expect(grips).to_have_count(2)
    grip = drawer.get_by_role("button", name="Reorder Discovery 3 by Producer")
    settle(drawer)
    grip.press("Space")
    settle(drawer.locator(".queue-lifted"))
    page.keyboard.press("Escape")
    expect(drawer.locator(".queue-lifted")).to_have_count(0)
    expect(grip).to_be_focused()
    grip.press("Space")
    expect(grip).to_have_attribute("aria-pressed", "true")
    settle(drawer.locator(".queue-lifted"))
    page.keyboard.press("ArrowUp")
    page.wait_for_function("""() => new DOMMatrix(
        getComputedStyle(document.querySelector('.queue-item')).transform).m42 > 0""")
    page.keyboard.press("Space")
    expect(grips.first).to_have_accessible_name("Reorder Discovery 3 by Producer")
    # Resume from the original list without replacing the arranged queue.
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Pause Discovery 1", exact=True).click()
    page.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    page.locator('[data-track-id="1"]').dblclick()
    expect(page.get_by_role("button", name="Pause Discovery 1", exact=True)).to_be_visible()
    trigger.click()
    expect(grips.first).to_have_accessible_name("Reorder Discovery 3 by Producer")
    expect(page.locator("#playing strong")).to_have_text("Discovery 1")
    page.locator("audio").evaluate("el => el.dispatchEvent(new Event('ended'))")
    expect(page.locator("#playing strong")).to_have_text("Discovery 3")
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    expect(drawer.locator(".play-queue-track")).to_have_count(2)
    expect(drawer.locator(".play-queue-track").first).to_contain_text("Discovery 3")
    expect(drawer.locator(".play-queue-track [data-provider-icon]")).to_have_count(0)
    expect(drawer.locator(".play-queue-track[aria-current]")).to_have_accessible_description(
        "Tidal"
    )
    drawer.evaluate("""el => {
        el.style.setProperty('--motion-player', '10s');
        el.style.setProperty('--ease-standard', 'linear');
    }""")
    target = drawer.get_by_role("button", name="Discovery 2 Producer", exact=True)
    start = target.bounding_box()["y"]
    destination = drawer.locator(".play-queue-track").first.bounding_box()["y"]
    target.click()
    expect(page.locator("#playing strong")).to_have_text("Discovery 2")
    midpoint = drawer.evaluate("""el => {
        const slide = el.getAnimations({subtree:true}).find(a => a.id === 'queue-promote');
        slide.pause();
        slide.currentTime = 5000;
        const y = slide.effect.target.getBoundingClientRect().top;
        slide.finish();
        el.style.removeProperty('--motion-player');
        el.style.removeProperty('--ease-standard');
        return y;
    }""")
    assert destination < start and abs(midpoint - (destination + start) / 2) < 1
    expect(drawer.locator(".play-queue-track")).to_have_count(1)
    expect(target).to_be_focused()
    expect(target).to_have_attribute("aria-current", "true")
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

    page.emulate_media(reduced_motion="reduce")
    # Pin the same queue beside the list without moving the player's controls.
    trigger_x = trigger.bounding_box()["x"]
    trigger.click()
    drawer.get_by_role("button", name="Pin play queue", exact=True).click()
    pinned = page.get_by_role("complementary", name="Play queue", exact=True)
    expect(pinned.locator(".play-queue-track[aria-current]")).to_contain_text("Discovery 2")
    expect(backdrop).to_have_count(0)
    assert abs(trigger.bounding_box()["x"] - trigger_x) < 1
    pinned.get_by_role("button", name="Unpin play queue").click()
    expect(trigger).to_be_focused()
    expect(page.locator("#detail")).to_be_visible()

    # Verify player and review shortcuts while the phone play queue drawer is open.
    page.set_viewport_size({"width": 390, "height": 844})
    page.get_by_role("button", name="Play Discovery 1", exact=True).click()
    page.get_by_role("button", name="Pause", exact=True).click()
    page.get_by_role("button", name="Play queue", exact=True).click()
    drawer = page.get_by_role("main", name="Play queue", exact=True)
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
    page.emulate_media(reduced_motion="no-preference")
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '1500ms')")
    drawer.locator(".queue-item").get_by_role("button", name="Discovery 2 Producer").click()
    check_player_return(page, [-24, 0])
    page.emulate_media(reduced_motion="reduce")
    player = page.get_by_role("dialog", name="Now playing", exact=True)
    expect(player.locator("#playing strong")).to_have_text("Discovery 2")
    expect(drawer).to_be_hidden()
    queue_button = player.get_by_role("button", name="Play queue", exact=True)
    expect(queue_button).to_be_focused()
    page.wait_for_function(
        "!document.querySelector('audio').paused && document.querySelector('audio').currentTime > 0"
    )
    queue_button.click()
    row = drawer.locator(".play-queue-track[aria-current]")
    expect(row).to_contain_text("Discovery 2")
    expect(drawer.locator(".track-transition-snapshot")).to_have_count(0)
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


def check_queue_drag(page, drawer):
    grips = drawer.locator("button.queue-grip")
    expect(grips).to_have_count(19)

    def centre(index):
        box = grips.nth(index).bounding_box()
        assert min(box["width"], box["height"]) >= 44
        return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    def drag(*, cancel, duration):
        positions = iter((3, 2))

        def check_lift():
            expect(drawer.locator(".queue-lifted")).to_contain_text("Discovery 4")
            expect(drawer.get_by_role("status")).to_have_text(f"Position {next(positions)} of 19.")
            expect(grips.first.locator("..")).to_have_css("transition-duration", duration)

        swipe(page, centre(2), centre(1), cancel=cancel, on_move=check_lift)
        expect(drawer.locator(".queue-lifted")).to_have_count(0)

    drag(cancel=True, duration="0s")
    expect(grips.nth(1)).to_have_accessible_name("Reorder Discovery 3 by Producer")
    page.emulate_media(reduced_motion="no-preference")
    drawer.evaluate("el => el.style.setProperty('--motion-panel', '310ms')")
    drag(cancel=False, duration="0.31s")
    expect(grips.nth(1)).to_have_accessible_name("Reorder Discovery 4 by Producer")
    drawer.evaluate("el => el.style.removeProperty('--motion-panel')")
    page.emulate_media(reduced_motion="reduce")


def pull_player(page, start, end, *, cancel=False):
    origin = page.evaluate("history.state.player.page")
    direction = "normal" if origin == "player" else "reverse"
    progress = []

    def check_held_frame():
        # Artwork and metadata scroll together. Controls, reviews and the
        # incoming details must all follow the same finger before touchend.
        frame = page.wait_for_function(
            """direction => {
                const animations = document.getAnimations();
                const group = name => animations.find(a =>
                    a.effect.pseudoElement === '::view-transition-group(' + name + ')');
                const body = group('player-body');
                const rise = animations.find(a => a.animationName === 'player-rise'
                    && a.effect.getTiming().direction === direction);
                if (!body || body.playState !== 'paused') return;
                if (group('sleeve-1')) return;
                const parts = [rise, group('player-toggle'), group('player-previous'),
                    group('player-next'), group('player-reviews'),
                    ...['player-fade', 'details-rise', 'dock-rise', 'identity-rise',
                        'summary-rise'].map(name => animations.find(a => a.animationName === name))];
                if (parts.every(a => a?.playState === 'paused' &&
                    a.currentTime === body.currentTime && a.effect.getTiming().duration === 10000))
                    return body.currentTime;
            }""",
            arg=direction,
        )
        progress.append(frame.json_value())
        # The review strip should only move, never resize between the two screens.
        assert (
            page.evaluate("""getComputedStyle(document.documentElement,
            '::view-transition-group(player-reviews)').height""")
            == "52px"
        )
        if origin == "player":
            # These early frames still show the full seek bar. A second one
            # inside the compact header would be visible behind the controls.
            assert (
                page.evaluate("""getComputedStyle(document.documentElement,
                '::view-transition-new(player-dock-progress)').opacity""")
                == "0"
            )
        else:
            # Returning to the player uses its album gradient until the pull settles.
            backdrop = page.locator(".now-playing-sheet .player-backdrop")
            expect(backdrop).to_be_attached()
            expect(backdrop.locator("canvas")).to_have_count(0)
        assert page.evaluate("history.state.player.page") == origin

    swipe(page, start, end, on_move=check_held_frame, cancel=cancel)
    assert 0 < progress[0] < progress[1] < 10000
    travel = page.evaluate(
        "parseFloat(document.documentElement.style.getPropertyValue('--player-travel'))"
    )
    assert abs(travel * progress[-1] / 10000 - abs(end[1] - start[1])) < 1
    # A second translation inside the moving group can jump sideways on release.
    assert page.evaluate(
        """cancel => {
        const animations = document.getAnimations();
        const centres = [];
        const moving = ['previous', 'toggle', 'next'].every(button => {
            const group = animations.find(a =>
                a.effect.pseudoElement === '::view-transition-group(player-' + button + ')');
            const pair = getComputedStyle(document.documentElement,
                '::view-transition-image-pair(player-' + button + ')');
            const box = getComputedStyle(document.documentElement, group.effect.pseudoElement);
            centres.push(new DOMMatrix(box.transform).m42 + parseFloat(box.height) / 2);
            // Resizing a capture can leave it a frame behind its neighbours.
            const [from, to] = group.effect.getKeyframes();
            return group.playState === 'running' && (group.playbackRate < 0) === cancel
                && from.width === to.width && from.height === to.height
                && pair.translate === 'none' && pair.transform === 'none';
        });
        return moving && Math.max(...centres) - Math.min(...centres) < 1;
    }""",
        cancel,
    )
    page.evaluate("document.activeViewTransition?.skipTransition()")
    page.wait_for_function("!document.activeViewTransition")
    if cancel:
        assert page.evaluate("history.state.player.page") == origin


def check_player_gestures(page, player, details):
    def check_edge(x):
        assert player.evaluate(
            """(root, x) => {
                const art = root.querySelector('#playing').parentElement.querySelector('.sleeve-face');
                const rect = art.getBoundingClientRect();
                return document.elementsFromPoint(x, rect.top + rect.height / 2).includes(art);
            }""",
            x,
        )

    def check_slide(track, direction, opacity=1, *, interrupt=False):
        expect(player.locator("#playing strong")).to_have_text(f"Discovery {track}")
        assert player.evaluate(
            """(root, [direction, opacity, interrupt]) => {
            const animations = root.getAnimations({subtree: true});
            const slide = id => animations.find(a => a.id === id);
            const offset = (id, index) =>
                new DOMMatrix(slide(id).effect.getKeyframes()[index].transform).m41;
            const fades = animations.filter(a => a.id === 'track-crossfade');
            const fadesInPlace = (target, from, to) => {
                const fade = fades.find(a => a.effect.target === target);
                if (!fade) return false;
                const effect = fade.effect;
                const {duration, delay} = effect.getTiming();
                const frames = effect.getKeyframes();
                const exit = 5000 * opacity;
                fade.pause();
                fade.currentTime = delay + duration / 2;
                return Math.abs(+getComputedStyle(target).opacity - (from + to) / 2) < 0.01 &&
                    Math.abs(duration - (to ? 10000 - exit : exit)) < 0.01 &&
                    Math.abs(delay - (to ? exit : 0)) < 0.01 &&
                    frames.every(frame => !frame.transform && !frame.translate) &&
                    Math.abs(+frames[0].opacity - from) < 0.001 && +frames.at(-1).opacity === to;
            };
            const correct = slide('cover-in').effect.getTiming().duration === 10000 &&
                direction * offset('cover-in', 0) > 0 &&
                direction * offset('cover-out', 1) < 0 &&
                fadesInPlace(root.querySelector('#playing'), 0, 1) &&
                fadesInPlace(root.querySelector('.track-transition-snapshot .detail-identity'), opacity, 0);
            if (interrupt) {
                for (const a of [slide('cover-in'), slide('cover-out'), ...fades]) {
                    a.pause();
                    a.currentTime = 2500;
                }
            } else slide('cover-in').finish();
            return correct;
        }""",
            [direction, opacity, interrupt],
        )
        if not interrupt:
            expect(player.locator(".track-transition-snapshot")).to_have_count(0)
        page.wait_for_function("document.querySelector('audio').currentTime > 0")

    def drag_back(*, cancel=False, origin=0):
        frames = []

        def held():
            if not origin and frames:
                check_edge(page.viewport_size["width"] - 1)
            frames.append(
                player.evaluate(
                    """root => {
                    const title = root.querySelector('#playing');
                    const cover = title.parentElement.querySelector('.sleeve-face');
                    const preview = root.querySelector('.track-transition-snapshot .sleeve-face')
                        ?? cover.querySelector('.sleeve-preview.previous');
                    const viewport = cover.closest('[data-slot=scroll-area-viewport]');
                    return [new DOMMatrix(getComputedStyle(cover).transform).m41,
                        +getComputedStyle(title).opacity, title.getBoundingClientRect().left,
                        cover.getBoundingClientRect().left - preview.getBoundingClientRect().left,
                        viewport.scrollWidth - viewport.clientWidth];
                }"""
                )
            )

        # A small first move precedes Chromium's touchmove threshold.
        distance = 6 if cancel else 80
        swipe(
            page,
            (120, 230),
            (280, 230),
            via=(120 + distance, 230),
            on_move=held,
            cancel=cancel,
            flick=not cancel,
        )
        first, last = frames
        # The old and new sleeves must stay a screen apart even on reversal.
        assert all(
            abs(frame[3] - page.viewport_size["width"]) < 1 and frame[4] == 0 for frame in frames
        )
        assert abs(first[0] - origin - distance) < 1
        assert abs(last[0] - origin - 160) < 1
        assert first[2] == last[2]
        assert 1 > first[1] > last[1] > 0
        return last[1]

    sleeve = player.locator(".playing-art")
    sleeve.tap()
    expect(player).to_be_visible()
    # Direct start on track 3 with no earlier plays. Both controls must
    # reach the preceding playable row, even before playback resumes.
    previous = player.get_by_role("button", name="Previous track")
    expect(previous).to_be_enabled()
    swipe(page, (130, 230), (290, 230))
    expect(player.locator("#playing strong")).to_have_text("Discovery 2")
    assert not player.locator(".track-transition-snapshot").count()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    page.emulate_media(reduced_motion="no-preference")
    # Both neighbours must have pixels before the first touch. A lazy image
    # hidden until touchmove can paint a blank frame even with a warm cache.
    page.wait_for_function("""() => {
        const images = document.querySelectorAll('#sheet-embed .sleeve-preview img');
        return images.length === 2 && [...images].every(img => img.naturalWidth);
    }""")
    drag_back(cancel=True)
    expect(player.locator("#playing")).to_have_css("opacity", "1")
    expect(player.locator("#playing strong")).to_have_text("Discovery 2")
    # Leave time to inspect the actual keyframes even on busy workers. Finish each
    # transition explicitly so none of that duration is added to the test.
    page.evaluate("document.documentElement.style.setProperty('--motion-player', '10s')")
    player.evaluate("el => el.style.setProperty('--motion-content', '5s')")

    def current_image():
        return player.locator(
            "[data-player-transition] > .track-transition-content .hero-cover img"
        ).element_handle()

    def check_outgoing(image):
        expect(player.locator(".track-transition-snapshot")).to_be_attached()
        # A clone can lose the decoded pixels during the first frames of release.
        assert image.evaluate("""img => img.naturalWidth &&
            !!img.closest('.track-transition-snapshot') && img.isConnected""")

    held_image = current_image()
    # The first released frame starts before the selection update. Both
    # slides must continue from that time instead of restarting at rest.
    held_image.evaluate("""img => {
        window.addEventListener('touchend', () => {
            const slide = img.closest('.sleeve-face').getAnimations()
                .find(a => a.id === 'cover-release');
            window.releaseTime = slide?.startTime;
        }, {once:true});
    }""")
    # Hold the new audio before metadata. Even a cached switch can otherwise
    # hide the playhead and both clocks for a single frame.
    seek = player.locator(".playback-slider").element_handle()
    pending_audio = []
    page.route("**/api/tracks/1/playback", lambda route: pending_audio.append(route), times=1)
    with page.expect_request("**/api/tracks/1/playback"):
        opacity = drag_back()
    check_outgoing(held_image)
    assert seek.evaluate("""rail => {
        const thumb = rail.querySelector('[data-slot="slider-thumb"]');
        const progress = rail.closest('.playback-progress');
        return rail.isConnected && rail.hasAttribute('data-disabled') &&
            getComputedStyle(thumb).opacity === '1' && thumb.ariaValueNow === '0' &&
            progress.querySelector('.elapsed').textContent === '0:00' &&
            progress.querySelector('.duration').ariaHidden === 'true';
    }""")
    pending_audio.pop().fallback()
    times = player.evaluate("""root => {
        const slides = root.getAnimations({subtree:true})
            .filter(a => ['cover-in', 'cover-out', 'track-crossfade'].includes(a.id));
        return [window.releaseTime, ...slides.map(a => a.startTime)];
    }""")
    assert len(times) == 5 and None not in times and max(times) - min(times) < 0.01, times
    check_slide(1, -1, opacity)
    assert seek.evaluate("rail => rail.isConnected && !rail.hasAttribute('data-disabled')")
    expect(previous).to_be_disabled()
    player.get_by_role("button", name="Next track").tap()
    # Reverse while the outgoing title is half visible and the next is still hidden.
    check_slide(2, 1, interrupt=True)
    previous.tap()
    check_slide(1, -1, 0.5)
    # Swipe back before the next slide has finished.
    held_image = current_image()
    swipe(page, (290, 230), (130, 230), on_move=lambda: check_edge(0), flick=True)
    expect(player.locator("#playing strong")).to_have_text("Discovery 2")
    check_outgoing(held_image)
    expect(player.locator("#detail-heading .sleeve-preview.next")).to_be_visible()
    expect(player.locator("#detail-heading .sleeve-preview.previous")).to_be_hidden()
    # Freeze the incoming cover partway through the slide. The next drag
    # must add to this position and the release must start at the same point.
    origin = player.evaluate("""root => {
        for (const animation of root.getAnimations({subtree:true})) {
            if (!['cover-in', 'cover-out', 'track-crossfade'].includes(animation.id)) continue;
            animation.pause();
            animation.currentTime = 4000;
        }
        const cover = root.querySelector('[data-player-transition] > .track-transition-content .sleeve-face');
        return new DOMMatrix(getComputedStyle(cover).transform).m41;
    }""")
    # At this speed the slide coasts out from release. At 40% of its
    # duration, the remaining distance follows (1 - 0.4) cubed.
    assert abs(origin - (page.viewport_size["width"] - 160) * 0.6**3) < 1
    held_image = current_image()
    opacity = drag_back(origin=origin)
    check_outgoing(held_image)
    expect(player.locator("#playing strong")).to_have_text("Discovery 1")
    assert player.evaluate(
        """(root, x) => {
        const slide = root.getAnimations({subtree:true}).find(a => a.id === 'cover-out');
        return Math.abs(new DOMMatrix(slide.effect.getKeyframes()[0].transform).m41 - x) < 1;
    }""",
        origin + 160,
    )
    check_slide(1, -1, opacity)
    player.evaluate("el => el.style.removeProperty('--motion-content')")
    # A pull can start anywhere on the seek rail, with some sideways drift.
    rail = player.locator(".playback-slider")
    bar = rail.bounding_box()
    x, y = bar["x"] + bar["width"] * 0.75, bar["y"] + bar["height"] / 2
    audio = page.locator("audio")
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    before = audio.evaluate("""el => {
        el.addEventListener('seeking', () => window.jumped = true, {once:true});
        return el.currentTime;
    }""")
    swipe(page, (x, y), (x - 30, y - 30))
    pull_player(page, (x, y), (x - 25, y - 155), cancel=True)
    expect(player).to_be_visible()
    pull_player(page, (x, y), (x + 12, y - 80))
    expect(details.locator("#detail-heading h2")).to_have_text("Discovery 1")
    assert audio.evaluate(
        "(el, t) => !el.paused && !el.seeking && !window.jumped && el.currentTime > t", before
    )
    pull_player(page, (130, 92), (130, 172))
    expect(player).to_be_visible()
    page.evaluate("document.documentElement.style.removeProperty('--motion-player')")
    page.emulate_media(reduced_motion="reduce")
    player.get_by_role("button", name="Pause", exact=True).tap()
    page.touchscreen.tap(x, y)
    assert abs(audio.evaluate("el => el.currentTime / el.duration") - 0.75) < 0.01
    tapped = audio.evaluate("el => el.currentTime")

    def held_scrub():
        expect(audio).to_have_js_property("currentTime", tapped)
        assert rail.evaluate("el => parseFloat(el.style.getPropertyValue('--seek-position')) < 0.7")

    # Starting on the thumb, keep scrubbing even when the finger drifts up.
    swipe(page, (x, y), (x - bar["width"] / 2, y - 150), via=(x - 40, y), on_move=held_scrub)
    assert abs(audio.evaluate("el => el.currentTime / el.duration") - 0.25) < 0.01
    # Scrolling and the existing header dismissal use the same navigation history.
    sleeve.hover()
    page.mouse.wheel(0, 100)
    expect(details).to_be_visible()
    # A gesture within a long list must keep its native momentum.
    viewport = details.locator("#sheet-detail [data-slot=scroll-area-viewport]").first
    details.locator("#detail-content").evaluate("el => el.style.minHeight = '2000px'")
    viewport.evaluate("""el => {
        window.list = el;
        el.scrollTop = 1100;
        el.addEventListener('scrollend', () => {
            if (el.scrollTop < 1000) window.flingFinished = true;
        });
    }""")
    swipe(page, (200, 275), (200, 425))
    page.wait_for_function("window.list.scrollTop < 1000")
    expect(details).to_be_visible()
    expect(
        details.locator('#sheet-detail > [data-slot="scroll-area-scrollbar"]')
    ).not_to_be_visible()
    page.wait_for_function("window.flingFinished")

    # From just below the top, the same touch can cross the boundary. Check
    # that the original list stays mounted and the transition follows the
    # finger past the top without adding scroll space or changing history.
    page.emulate_media(reduced_motion="no-preference")
    # A cancelled pull on the sticky panel must retain the expanded content
    # and position even though the preview temporarily hides the list.
    viewport.evaluate("el => el.scrollTop = 420")
    swipe(page, (130, 92), (130, 147), cancel=True)
    page.wait_for_function("!document.activeViewTransition")
    assert viewport.evaluate("el => el === window.list && el.scrollTop === 420")
    viewport.evaluate("el => el.scrollTop = 30")
    progress = []

    def held():
        frame = page.wait_for_function(
            """distance => {
                const body = document.getAnimations().find(a => a.animationName === 'player-rise');
                const list = window.list;
                if (list.scrollTop || list.firstElementChild.offsetTop) return;
                const travel = parseFloat(getComputedStyle(document.documentElement)
                    .getPropertyValue("--player-travel"));
                const progress = distance / travel;
                if (body?.playState === 'paused' && list.isConnected
                    && Math.abs(body.effect.getComputedTiming().progress - (1 - progress)) < .01)
                    return progress;
            }""",
            arg=120 if progress else 45,
        )
        progress.append(frame.json_value())
        # The details list must move the same distance as the review strip,
        # even when the first scroll event has already moved it down the screen.
        assert page.evaluate("""() => {
            const reviews = '::view-transition-group(player-reviews)';
            const group = document.getAnimations().find(a => a.effect.pseudoElement === reviews);
            const start = new DOMMatrix(group.effect.getKeyframes()[0].transform).m42;
            const y = pseudo => new DOMMatrix(getComputedStyle(document.documentElement,
                pseudo).transform).m42;
            return history.state.player.page === 'details' &&
                Math.abs(y(reviews) - start - y('::view-transition-old(player-body)')) < 1;
        }""")

    # Drift past 45 degrees after the list has handed off the vertical drag.
    swipe(page, (120, 310), (280, 460), via=(120, 385), on_move=held, cancel=True)
    page.wait_for_function("!document.activeViewTransition")
    expect(viewport).to_have_js_property("scrollTop", 0)
    assert viewport.evaluate("el => el === window.list")
    viewport.evaluate("el => el.scrollTop = 30")
    # The first 30px take the list to the top. The next 80px switch screens.
    swipe(page, (200, 310), (200, 420))
    page.wait_for_function("history.state.player.page === 'player'")
    expect(player).to_be_visible()
    page.emulate_media(reduced_motion="reduce")
    player.locator(".player-skip").tap()
    expect(details).to_be_visible()
    swipe(page, (210, 30), (210, 110))
    expect(player).to_be_visible()


def test_phone_back_closes_queue_before_player_and_rotation_keeps_audio(web_browser):
    page = web_browser.new_page(
        viewport={"width": 430, "height": 932},
        has_touch=True,
        is_mobile=True,
        reduced_motion="reduce",
    )
    tracks = [item(i) for i in range(1, 21)]
    for track in tracks[:3]:
        track["links"][0]["artwork_url"] = f"https://resources.tidal.com/{track['track_id']}.svg"
    use_css_player_backdrop(page)
    mock_routes(page, queue={"items": tracks})
    page.route(
        "https://resources.tidal.com/**",
        lambda route: route.fulfill(
            content_type="image/svg+xml",
            headers={"Access-Control-Allow-Origin": "*"},
            body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="320">'
            '<rect width="320" height="320" fill="red"/></svg>',
        ),
    )
    for i in (1, 2, 3, 4, 20):
        page.route(
            f"**/api/tracks/{i}", lambda route, request, i=i: route.fulfill(json=tracks[i - 1])
        )
    local_audio(page)
    page.goto("http://crate.test/?view=queue#token=fixture-only")
    expect(page.locator(".row-details")).to_have_count(20)
    page.evaluate("window.tabs = document.querySelector('.mobile-tabs')")
    # Opening details on the last row must not resize the list and clamp its scroll.
    main = page.locator("main")
    bottom = main.evaluate("el => { el.scrollTop = el.scrollHeight; return el.scrollTop }")
    page.locator(".row-details").last.tap()
    details = page.get_by_role("main", name="Track details", exact=True)
    expect(details.locator("#detail-heading h2")).to_have_text("Discovery 20")
    check_phone_navigation(page)
    expect(page.locator(".mobile-mini")).to_have_count(0)
    assert main.evaluate("el => el.scrollTop") == bottom > 0
    page.get_by_role("button", name="Listen", exact=True).tap()
    expect(details).to_be_hidden()
    expect(main).to_have_js_property("scrollTop", bottom)
    # Two history entries for Track details must retain separate identities.
    page.locator(".row-details").nth(1).tap()
    expect(details.locator("#detail-heading h2")).to_have_text("Discovery 2")
    page.go_back()
    expect(details).to_be_hidden()
    page.go_back()
    expect(details.locator("#detail-heading h2")).to_have_text("Discovery 20")
    page.go_forward()
    expect(details).to_be_hidden()
    # A temporary loading icon would change the space available for the title
    # while the details load. The queue already supplies the provider link.
    pending = []
    page.route("**/api/tracks/3", lambda route: pending.append(route), times=1)
    with page.expect_request("**/api/tracks/3"):
        page.get_by_role("button", name="Play Discovery 3", exact=True).tap()
    player = page.get_by_role("dialog", name="Now playing", exact=True)
    expect(player.locator("#playing strong")).to_have_text("Discovery 3")
    expect(player.locator("#playing #player-link")).to_be_visible()
    expect(player.locator("#playing [data-list-loading]")).to_have_count(0)
    pending.pop().fallback()
    page.wait_for_function("document.querySelector('audio').currentTime > 0")
    expect(player.get_by_role("button", name="Close", exact=True)).to_have_count(0)
    swipe(page, (195, 30), (195, 130))
    current = page.locator(".track-select[data-current]")
    expect(page.locator(".cover-card").filter(has=current).locator(".track-meter")).to_be_visible()
    position = page.locator("audio").evaluate("el => el.currentTime")
    current.tap()
    expect(player.locator("#playing strong")).to_have_text("Discovery 3")
    assert page.locator("audio").evaluate("(el,t) => !el.paused && el.currentTime >= t", position)
    player.get_by_role("button", name="Pause", exact=True).tap()
    audio = page.locator("audio").element_handle()
    for width, height in [(320, 568), (932, 430), (430, 932)]:
        page.set_viewport_size({"width": width, "height": height})
        expect(player).to_be_visible()
        check_phone_brand(player, centre=22 if height <= 760 else 30)
        expect(page.locator("#nav")).to_have_count(0)
        expect(page.get_by_role("tooltip")).to_have_count(0)
        check_phone_transport(page)
        review = player.locator(".review-actions").bounding_box()
        details_button = player.get_by_role("button", name="Track details", exact=True)
        assert details_button.bounding_box()["y"] >= review["y"] + review["height"]
        expect(player.get_by_role("button", name="Enable sound")).to_have_count(0)
        queue = player.get_by_role("button", name="Play queue", exact=True)
        expect(queue).to_be_in_viewport(ratio=1)
        expect(queue).to_have_text("")
        queue_box = queue.bounding_box()
        assert min(queue_box["width"], queue_box["height"]) >= 44
        heading = player.locator("#playing").bounding_box()
        provider = player.locator("#playing #player-link a").bounding_box()
        assert abs(provider["x"] - heading["x"]) < 1
        assert abs(queue_box["x"] + queue_box["width"] - heading["x"] - heading["width"]) < 1
        assert (
            abs(queue_box["y"] + queue_box["height"] / 2 - provider["y"] - provider["height"] / 2)
            < 1
        )
        assert audio.evaluate("node => node === document.querySelector('audio') && node.paused")
    check_player_gestures(page, player, details)
    page.get_by_role("button", name="Play queue", exact=True).tap()
    drawer = page.get_by_role("main", name="Play queue", exact=True)
    expect(drawer).to_be_visible()
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.locator(".mobile-tabs")).to_have_count(1)
    assert page.evaluate("window.tabs === document.querySelector('.mobile-tabs')")
    expect(player).to_be_hidden()
    expect(drawer).to_be_focused()
    expect(page.locator("#sheet-embed")).to_be_hidden()
    check_phone_brand(drawer)
    mini = page.locator(".mobile-mini")
    nav = page.get_by_role("navigation", name="Library")
    rows = drawer.locator(".play-queue-track")
    expect(rows).to_have_count(20)
    expect(rows.locator("[data-provider-icon]")).to_have_count(0)
    check_queue_drag(page, drawer)
    assert audio.evaluate("node => node === document.querySelector('audio') && node.paused")
    for width, height in [(320, 568), (932, 430), (430, 932)]:
        page.set_viewport_size({"width": width, "height": height})
        rows.last.scroll_into_view_if_needed()
        expect(rows.last).to_be_in_viewport(ratio=1)
        expect(mini).to_be_in_viewport(ratio=1)
        expect(nav).to_be_in_viewport(ratio=1)
        assert rows.last.evaluate("""row => {
            const sheet = row.closest('.mobile-body');
            const mini = sheet.querySelector('.mobile-mini').getBoundingClientRect();
            const nav = sheet.querySelector('.mobile-tabs').getBoundingClientRect();
            const grip = row.parentElement.querySelector('.queue-grip').getBoundingClientRect();
            return row.getBoundingClientRect().bottom <= mini.top && mini.bottom <= nav.top &&
                grip.left >= row.querySelector('.track-title').getBoundingClientRect().right &&
                grip.right <= sheet.getBoundingClientRect().right;
        }""")
    mini.get_by_role("button", name="Play", exact=True).tap()
    mini.get_by_role("button", name="Pause", exact=True).tap()
    nav.get_by_role("button", name="Listen", exact=True).tap()
    expect(page.locator("#inspector")).to_be_hidden()
    expect(page.locator("#tracks")).to_be_visible()
    expect(nav.get_by_role("button", name="Listen", exact=True)).to_be_focused()
    page.go_back()
    expect(drawer).to_be_visible()
    expect(rows.nth(2)).to_contain_text("Discovery 4")
    expect(rows.last).to_be_in_viewport(ratio=1)
    assert audio.evaluate("node => node === document.querySelector('audio') && node.paused")
    swipe(page, (90, 30), (290, 30))
    expect(drawer).to_be_hidden()
    expect(player).to_be_visible()
    expect(player.get_by_role("button", name="Play queue", exact=True)).to_be_focused()
    # Interrupting a transition keeps the library and shared controls mounted.
    page.emulate_media(reduced_motion="no-preference")
    page.evaluate("""() => {
        window.viewport = document.querySelector('main');
        document.documentElement.style.setProperty('--motion-content', '1500ms');
    }""")
    player.get_by_role("button", name="Play queue", exact=True).tap()
    expect(drawer).to_be_visible()
    page.wait_for_function("document.getAnimations().some(a => a.animationName === 'page-in')")
    assert page.evaluate("""() => {
        const animations = document.getAnimations();
        return animations.some(a => a.animationName === 'page-in' &&
            a.effect.getTiming().duration === 1500) &&
            !animations.some(a => a.effect.pseudoElement?.includes('workspace'));
    }""")
    page.go_back()
    expect(player).to_be_visible()
    page.wait_for_function("!document.activeViewTransition")
    assert page.evaluate("""() => window.tabs === document.querySelector('.mobile-tabs') &&
        window.viewport === document.querySelector('main')""")
    page.evaluate("document.documentElement.style.removeProperty('--motion-content')")
    page.emulate_media(reduced_motion="reduce")
    player.get_by_role("button", name="Track details", exact=True).press("Enter")
    expect(details.locator("#detail-heading h2")).to_have_text("Discovery 1")
    expect(page.get_by_role("navigation", name="Library")).to_be_in_viewport(ratio=1)
    assert page.evaluate("""() => !document.activeViewTransition &&
        window.viewport === document.querySelector('main')""")
    page.get_by_role("button", name="Artists", exact=True).press("Enter")
    expect(details).to_be_hidden()
    expect(page.get_by_role("button", name="Artists", exact=True)).to_have_attribute(
        "aria-current", "page"
    )
    expect(nav.get_by_role("button", name="Artists", exact=True)).to_be_focused()
    page.go_back()
    expect(details.locator("#detail-heading h2")).to_have_text("Discovery 1")
    assert audio.evaluate("node => node === document.querySelector('audio') && node.paused")
    audio.evaluate("node => node.dispatchEvent(new Event('ended'))")
    expect(page.locator(".mobile-mini")).to_have_count(0)
    expect(details.locator("#detail-heading h2")).to_have_text("Discovery 2")
    expect(details.get_by_role("button", name="Like Discovery 2", exact=True)).to_be_visible()
    page.emulate_media(reduced_motion="no-preference")
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '1500ms')")
    page.go_back()
    check_player_return(page, [0, -24])
    page.evaluate("document.documentElement.style.removeProperty('--motion-content')")
    page.emulate_media(reduced_motion="reduce")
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
    page.locator(".mini-identity").tap()
    player.get_by_role("button", name="Play queue", exact=True).tap()
    expect(rows.first).to_contain_text("Discovery 2")
    # Auto-advance while browsing, then while away from the queue. Back
    # should only restore the old scroll position if the song hasn't changed.
    for away, track_id in [(False, 4), (True, 3)]:
        rows.last.scroll_into_view_if_needed()
        expect(rows.first).not_to_be_in_viewport()
        if away:
            nav.get_by_role("button", name="Listen", exact=True).tap()
            expect(drawer).to_be_hidden()
        audio.evaluate("node => node.dispatchEvent(new Event('ended'))")
        expect(mini).to_contain_text(f"Discovery {track_id}")
        if away:
            page.go_back()
        expect(rows.first).to_have_attribute("aria-current", "true")
        expect(rows.first).to_contain_text(f"Discovery {track_id}")
        expect(rows.first).to_be_in_viewport(ratio=1)
        expect(drawer.locator(".play-queue-scroll")).to_have_js_property("scrollTop", 0)
    mini.get_by_role("button", name="Pause", exact=True).tap()
    page.go_back()
    expect(player).to_be_visible()
    page.go_back()
    expect(player).to_be_hidden()
    page.get_by_role("button", name="Dismiss player").tap()
    expect(page.locator(".mobile-mini")).to_have_count(0)
    expect(page.locator("#tracks")).to_be_visible()
