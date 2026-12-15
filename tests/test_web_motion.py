"""Motion and layout continuity with local fixtures and real browser animation."""

from playwright.sync_api import expect
from test_web_browser import open_app


def test_panels_toggle_reverse_and_drag_without_lag(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    page.emulate_media(reduced_motion="no-preference")
    open_app(page)
    for panel_id, button_id in [("nav", "toggle-nav"), ("inspector-panel", "toggle-detail")]:
        panel = page.locator(f"#{panel_id}")
        original_width = panel.bounding_box()["width"]
        button = page.locator(f"#{button_id}")
        samples = button.evaluate(
            """(button, id) => {
            const panel = document.getElementById(id);
            const heading = panel.querySelector('.sidebar-heading, .inspector-heading');
            button.click();
            // Seek both flex siblings together. A busy worker can miss every intermediate frame.
            const transitions = panel.parentElement.getAnimations({subtree: true}).filter(
                a => a instanceof CSSTransition && a.transitionProperty === 'flex-grow'
            );
            for (const transition of transitions) transition.pause();
            const samples = [0, 0.2, 0.4, 0.6, 0.8, 1].map(progress => {
                for (const transition of transitions)
                    transition.currentTime = progress * transition.effect.getTiming().duration;
                return [panel.getBoundingClientRect().width, heading.getBoundingClientRect().height];
            });
            for (const transition of transitions) transition.finish();
            return samples;
        }""",
            panel_id,
        )
        assert max(height for _, height in samples) - min(height for _, height in samples) < 1
        assert len({round(width) for width, _ in samples}) > 2
        page.wait_for_function(
            "id => document.getElementById(id).getBoundingClientRect().width < 70", arg=panel_id
        )
        expect(button).to_have_attribute("aria-expanded", "false")
        button.click()
        page.wait_for_function(
            "([id, width]) => Math.abs(document.getElementById(id).getBoundingClientRect().width - width) < 2",
            arg=[panel_id, original_width],
        )
        expect(button).to_have_attribute("aria-expanded", "true")
        # Reverse a toggle before its animation finishes; the last intent wins.
        button.evaluate("button => { button.click(); button.click(); }")
        page.wait_for_function(
            "([id, width]) => Math.abs(document.getElementById(id).getBoundingClientRect().width - width) < 2",
            arg=[panel_id, original_width],
        )
    page.locator("#toggle-nav").evaluate("button => button.click()")
    handle = page.locator("#resize-nav")
    handle.dispatch_event("pointerdown", {"pointerId": 1, "button": 0})
    assert page.locator(".shell").get_attribute("data-panel-motion") is None
    assert page.locator("#nav").evaluate("node => getComputedStyle(node).transitionDuration") in (
        "0s",
        "1e-05s",
    )
    handle.dispatch_event("pointerup", {"pointerId": 1, "button": 0})


def test_screen_and_tab_motion_uses_shared_tokens_without_moving_shell(browser_page):
    page = browser_page
    open_app(page)
    # An override proves the browser uses the shared token, not a JS duration.
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '240ms')")
    for reduced in (False, True):
        page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
        if reduced:
            page.get_by_role("button", name="Listen", exact=True).click()
            expect(page.locator(".track-row").first).to_be_visible()
        for target in [
            page.get_by_role("button", name="Settings", exact=True),
            page.get_by_role("tab", name="Logs", exact=True),
        ]:
            page.wait_for_function("!document.activeViewTransition")
            frames = target.evaluate("""async button => {
                const frames = [];
                button.dispatchEvent(new MouseEvent('mousedown', {bubbles: true, button: 0}));
                button.click();
                for (let frame = 0; frame < 30; frame++) {
                    await new Promise(requestAnimationFrame);
                    frames.push({
                        nav: document.getElementById('nav').getBoundingClientRect().width,
                        footer: document.querySelector('.player').getBoundingClientRect().height,
                        animations: document.getAnimations().filter(a =>
                            ['screen-in', 'screen-out'].includes(a.animationName)
                        ).map(a => ({
                            name: a.animationName,
                            duration: a.effect.getTiming().duration,
                            progress: a.effect.getComputedTiming().progress,
                            frames: a.effect.getKeyframes().map(f => ({opacity: f.opacity, transform: f.transform})),
                        })),
                    });
                }
                return frames;
            }""")
            assert max(f["nav"] for f in frames) - min(f["nav"] for f in frames) < 1
            assert max(f["footer"] for f in frames) - min(f["footer"] for f in frames) < 1
            animations = [a for frame in frames for a in frame["animations"]]
            if reduced:
                assert not animations
            else:
                assert {a["name"] for a in animations} == {"screen-in", "screen-out"}, (
                    target.inner_text()
                )
                assert all(a["duration"] == 240 for a in animations)
                assert any(0 < a["progress"] < 1 for a in animations if a["progress"] is not None)
                for animation in animations:
                    expected = {"0", "1"} if animation["name"] == "screen-in" else {"1"}
                    assert {frame["opacity"] for frame in animation["frames"]} == expected
                    assert all(
                        frame["transform"] in (None, "none") for frame in animation["frames"]
                    )


def test_settings_or_dig_tab_group_uses_shared_motion_and_handles_interrupted_switches(
    browser_page,
):
    page = browser_page
    track = {
        "track_id": 1,
        "artist": "Producer",
        "title": "Discovery",
        "facts": {},
        "links": [{"provider": "tidal", "url": "https://tidal.com/track/1"}],
    }
    open_app(page, queue={"items": [track], "total": 1})
    page.route("**/api/tracks/reviewed**", lambda r: r.fulfill(json={"items": [], "total": 0}))
    page.route(
        "**/api/people/history?*",
        lambda r: r.fulfill(
            json={
                "items": [
                    {
                        "person_id": 1,
                        "name": "Selector",
                        "sets": [],
                        "recommendations": [],
                        "completed_at": "2026-10-27",
                    }
                ],
                "total": 1,
            }
        ),
    )
    scenarios = [
        (1440, False, "Settings", "Settings", "Logs", "Account"),
        (390, True, "New Dig", "Dig views", "History", "On Deck"),
    ]
    for width, reduced, navigation, group, destination, origin in scenarios:
        page.set_viewport_size({"width": width, "height": 900})
        page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
        page.get_by_role("button", name=navigation, exact=True).click()
        tabs = page.get_by_role("tablist", name=group, exact=True)
        expect(tabs.get_by_role("tab", name=origin, exact=True)).to_have_attribute(
            "aria-selected", "true"
        )
        if group == "Settings":
            # Start measuring once Account has mounted.
            expect(page.get_by_role("button", name="Change username", exact=True)).to_be_visible()
        page.wait_for_function("!document.activeViewTransition")
        page.evaluate("""() => {
            window.originalAudio = document.querySelector('audio');
            document.documentElement.style.setProperty('--motion-content', '240ms');
            document.documentElement.style.setProperty('--ease-standard', 'linear');
        }""")
        assert page.evaluate("window.originalAudio !== null")
        for label in [destination, origin]:
            frames = tabs.get_by_role("tab", name=label, exact=True).evaluate("""async tab => {
                tab.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));
                const frames = [];
                for (let frame = 0; frame < 26; frame++) {
                    await new Promise(requestAnimationFrame);
                    frames.push({
                        width: document.querySelector('main').getBoundingClientRect().width,
                        footer: document.querySelector('.player').getBoundingClientRect().height,
                        animations: document.getAnimations().filter(a =>
                            ['screen-in', 'screen-out'].includes(a.animationName)
                        ).map(a => ({
                            name: a.animationName,
                            duration: a.effect.getTiming().duration,
                            easing: a.effect.getTiming().easing,
                        })),
                    });
                }
                return frames;
            }""")
            expect(tabs.get_by_role("tab", name=label, exact=True)).to_have_attribute(
                "aria-selected", "true"
            )
            assert max(f["width"] for f in frames) - min(f["width"] for f in frames) < 1
            assert max(f["footer"] for f in frames) - min(f["footer"] for f in frames) < 1
            animations = [a for frame in frames for a in frame["animations"]]
            if reduced:
                assert not animations
            else:
                assert {a["name"] for a in animations} == {"screen-in", "screen-out"}
                assert all(a["duration"] == 240 and a["easing"] == "linear" for a in animations)
            page.wait_for_function("!document.activeViewTransition")

        page.evaluate("document.documentElement.style.setProperty('--motion-content', '700ms')")
        tabs.get_by_role("tab", name=destination, exact=True).dispatch_event(
            "mousedown", {"button": 0}
        )
        expect(tabs.get_by_role("tab", name=destination, exact=True)).to_have_attribute(
            "aria-selected", "true"
        )
        if not reduced:
            page.wait_for_function("!!document.activeViewTransition")
        tabs.get_by_role("tab", name=origin, exact=True).dispatch_event("mousedown", {"button": 0})
        expect(tabs.get_by_role("tab", name=origin, exact=True)).to_have_attribute(
            "aria-selected", "true"
        )
        page.wait_for_function("!document.activeViewTransition")
        assert page.evaluate("document.querySelector('audio') === window.originalAudio")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_loading_transition_crossfades_with_shared_tokens(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    pending = []
    pending_images = []

    def hold_people(route):
        pending.append(route)

    def hold_image(route):
        pending_images.append(route)

    for reduced in (False, True):
        pending.clear()
        pending_images.clear()
        page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
        cover_url = f"https://resources.tidal.com/images/motion-{int(reduced)}/320x320.jpg"
        open_app(
            page,
            queue={
                "items": [
                    {
                        "track_id": 1,
                        "artist": "Producer",
                        "title": "Discovery",
                        "facts": {},
                        "links": [
                            {
                                "provider": "tidal",
                                "label": "Tidal",
                                "artwork_url": cover_url,
                            }
                        ],
                    }
                ],
                "total": 1,
            },
        )
        page.route("https://resources.tidal.com/**", hold_image)
        try:
            page.goto("http://crate.test/?view=queue")
            cover = page.locator(".track-row .row-cover")
            expect(cover).to_have_attribute("data-artwork", "loading")
            page.evaluate("""() => {
                document.documentElement.style.setProperty('--motion-content', '240ms');
                document.documentElement.style.setProperty('--ease-standard', 'linear');
            }""")
            page.wait_for_function(
                "() => document.querySelector('.track-row .row-cover img') !== null"
            )
            assert pending_images

            page.evaluate("""() => {
                window._artworkAnimations = [];
                window._stopArtworkSampling = false;
                const sample = () => {
                    for (const anim of document.getAnimations({ subtree: true })) {
                        if (['artwork-reveal', 'artwork-fallback-out'].includes(anim.animationName)) {
                            window._artworkAnimations.push({
                                name: anim.animationName,
                                duration: anim.effect.getTiming().duration,
                                easing: anim.effect.getTiming().easing,
                                frames: anim.effect.getKeyframes().map(f => ({
                                    opacity: f.opacity,
                                    transform: f.transform,
                                })),
                            });
                        }
                    }
                    if (!window._stopArtworkSampling) requestAnimationFrame(sample);
                };
                requestAnimationFrame(sample);
            }""")
            while pending_images:
                pending_images.pop().fulfill(
                    body='<svg xmlns="http://www.w3.org/2000/svg" width="160" height="160"><rect width="160" height="160" fill="purple"/></svg>',
                    content_type="image/svg+xml",
                )
            expect(cover).to_have_attribute("data-artwork", "ready")
            if not reduced:
                page.wait_for_function(
                    "!document.querySelector('.track-row .row-cover[data-artwork-reveal]')"
                )
            page.evaluate("window._stopArtworkSampling = true")
            artwork_animations = page.evaluate("window._artworkAnimations")
            if reduced:
                assert not artwork_animations
            else:
                assert {a["name"] for a in artwork_animations} == {
                    "artwork-reveal",
                    "artwork-fallback-out",
                }
                assert all(
                    a["duration"] == 240 and a["easing"] == "linear" for a in artwork_animations
                )
                for animation in artwork_animations:
                    expected = (
                        {"0", "1"} if animation["name"] == "artwork-reveal" else {"0", "0.45"}
                    )
                    assert {frame["opacity"] for frame in animation["frames"]} == expected
                    assert all(
                        frame["transform"] in (None, "none") for frame in animation["frames"]
                    )
        finally:
            page.unroute("https://resources.tidal.com/**", hold_image)
        page.route("**/api/people?*", hold_people)
        try:
            page.get_by_role("button", name="Artists", exact=True).click()
            expect(page.get_by_role("status", name="Loading artists")).to_be_visible()
            page.wait_for_function("!document.activeViewTransition")
            assert pending
            mark = page.locator(".main-panel > .page-watermark")
            expect(mark).to_have_css("opacity", "1")
            expect(mark).to_have_attribute("aria-hidden", "true")
            expect(mark).to_have_css("pointer-events", "none")
            expect(mark.locator("svg")).to_have_css(
                "animation-name", "none" if reduced else "watermark-pulse"
            )
            expect(page.locator("[data-page-loading] > .loading-transition-content")).to_have_css(
                "opacity", "0"
            )
            expect(page.locator(".workspace-header")).to_be_visible()
            expect(page.locator("#playing strong")).to_have_text("Discovery")

            page.evaluate("""() => {
                window._loadingAnimations = [];
                window._stopSampling = false;
                const sample = () => {
                    for (const anim of document.getAnimations({ subtree: true })) {
                        if (['loading-crossfade-in', 'loading-crossfade-out'].includes(anim.id)) {
                            window._loadingAnimations.push({
                                id: anim.id,
                                duration: anim.effect.getTiming().duration,
                                easing: anim.effect.getTiming().easing,
                                frames: anim.effect.getKeyframes().map(f => ({
                                    opacity: f.opacity,
                                    transform: f.transform,
                                })),
                            });
                        }
                    }
                    if (!window._stopSampling) requestAnimationFrame(sample);
                };
                requestAnimationFrame(sample);
            }""")

            pending.pop().fulfill(
                json={
                    "items": [
                        {
                            "person_id": 1,
                            "name": "Selector One",
                            "collection_tracks": 4,
                            "liked_tracks": 2,
                            "skipped_tracks": 0,
                            "disliked_tracks": 0,
                            "genre_tags": ["House"],
                        }
                    ],
                    "total": 1,
                }
            )
            expect(page.get_by_role("button", name="Selector One", exact=True)).to_be_visible()
            page.wait_for_function("!document.querySelector('.loading-transition-snapshot')")
            page.evaluate("window._stopSampling = true")
            animations = page.evaluate("window._loadingAnimations")
            expect(mark).to_have_css("opacity", "0")
            expect(page.locator("main [data-page-loading]")).to_have_count(0)

            if reduced:
                assert not animations
            else:
                assert {a["id"] for a in animations} == {
                    "loading-crossfade-in",
                    "loading-crossfade-out",
                }
                assert all(a["duration"] == 240 and a["easing"] == "linear" for a in animations)
                for animation in animations:
                    assert {frame["opacity"] for frame in animation["frames"]} == {"0", "1"}
                    assert all(
                        frame["transform"] in (None, "none") for frame in animation["frames"]
                    )
        finally:
            page.unroute("**/api/people?*", hold_people)
