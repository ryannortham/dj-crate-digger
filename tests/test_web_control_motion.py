"""Shared control timing and real selection transitions in the browser."""

import pytest
from playwright.sync_api import expect
from test_web_browser import browser_page, open_app  # noqa: F401
from test_web_connections import integrations


@pytest.mark.parametrize("reduced", [False, True])
def test_controls_follow_global_timing_and_reduced_motion(browser_page, reduced):  # noqa: F811
    page = browser_page
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    data = integrations()
    open_app(
        page,
        integrations=data,
        queue={
            "items": [
                {
                    "track_id": 1,
                    "title": "Discovery",
                    "artist": "Producer",
                    "facts": {},
                    "links": [{"provider": "tidal", "url": "https://tidal.com/track/1"}],
                }
            ]
        },
    )
    # Override the theme, so this catches local durations overriding shared tokens.
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-content', '240ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
    }""")

    def shared_timing(locator, pseudo=None):
        expect(locator.first).to_be_visible()
        styles = locator.evaluate_all(
            """(nodes, pseudo) => nodes.map(node => {
                const style = getComputedStyle(node, pseudo);
                return [style.transitionDuration, style.transitionTimingFunction,
                        style.transitionProperty];
            })""",
            pseudo,
        )
        for duration, easing, properties in styles:
            assert duration == ("0s" if reduced else "0.24s")
            assert easing == "linear"
            assert "all" not in properties
            assert "width" not in properties

    shared_timing(page.locator(".nav-button"))
    shared_timing(page.locator(".review-up"))
    shared_timing(page.locator(".track-row"))
    shared_timing(page.locator('[data-slot="slider-thumb"]'))
    page.get_by_role("button", name="Settings", exact=True).click()
    settings_tabs = page.get_by_role("tablist", name="Settings", exact=True)
    expect(settings_tabs.get_by_role("tab", name="Discovery", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    # The outgoing listening tabs remain visible while React prepares navigation.
    # Wait for the destination first, then its transition, before reading pseudo styles.
    page.wait_for_function("!document.activeViewTransition")
    shared_timing(settings_tabs.get_by_role("tab"))
    shared_timing(settings_tabs.get_by_role("tab"), "::after")
    shared_timing(page.locator(".setting-choice"))
    shared_timing(page.locator('[data-slot="radio-group-item"]'))
    shared_timing(page.locator("textarea"))
    page.route(
        "**/api/settings",
        lambda route: route.fulfill(json={"search_target_exploration_share": 0.1}),
    )
    radio = page.get_by_role("radiogroup", name="Explore").get_by_role(
        "radio", name="10%", exact=True
    )
    samples = radio.evaluate("""async radio => {
        const dot = radio.querySelector('[data-slot="radio-group-indicator"]');
        const card = radio.closest('.setting-choice');
        const samples = [];
        radio.click();
        for (let frame = 0; frame < 24; frame++) {
            await new Promise(requestAnimationFrame);
            samples.push([Number(getComputedStyle(dot).opacity),
                          getComputedStyle(card).backgroundColor]);
        }
        return samples;
    }""")
    expect(radio).to_be_checked()
    assert samples[-1][0] == 1
    if reduced:
        assert all(opacity == 1 for opacity, _ in samples)
    else:
        assert any(0 < opacity < 1 for opacity, _ in samples)
        assert len({colour for _, colour in samples}) > 2

    page.get_by_role("tab", name="Connections", exact=True).click()
    page.get_by_label("Configure rekordbox", exact=True).click()
    shared_timing(page.locator('[data-slot="accordion-trigger"] > svg'))
    shared_timing(page.locator('[data-slot="input"]'))
    shared_timing(page.locator('[data-slot="switch"]'))
    shared_timing(page.locator('[data-slot="switch-thumb"]'))
    data[0]["fields"][2]["value"] = False
    page.route(
        "**/api/integrations/collection/rekordbox", lambda route: route.fulfill(json=data[0])
    )
    switch = page.get_by_label("Ignore bundled sampler tracks", exact=True)
    positions = switch.evaluate("""async control => {
        const thumb = control.querySelector('[data-slot="switch-thumb"]');
        const positions = [];
        control.click();
        for (let frame = 0; frame < 24; frame++) {
            await new Promise(requestAnimationFrame);
            positions.push(getComputedStyle(thumb).translate);
        }
        return positions;
    }""")
    expect(switch).not_to_be_checked()
    assert len(set(positions)) == 1 if reduced else len(set(positions)) > 2


@pytest.mark.parametrize("reduced", [False, True])
def test_notifications_and_phone_sheet_follow_shared_motion(browser_page, reduced):  # noqa: F811
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    open_app(page)
    expect(page.locator(".detail-ready")).to_be_visible()
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-content', '240ms');
        document.documentElement.style.setProperty('--motion-panel', '320ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
    }""")
    page.route("**/api/tracks/1/review", lambda route: route.fulfill(status=503, json={}))
    page.route("**/api/tracks/1", lambda route: route.fulfill(status=503, json={}))
    page.locator(".track-row .review-up").click()
    toast = page.locator("[data-sonner-toast]")
    expect(toast).to_contain_text("Could not confirm the review")
    for locator in [
        page.locator("[data-sonner-toaster]"),
        toast,
        toast.locator("[data-close-button]"),
    ]:
        timing = locator.evaluate("""node => {
            const style = getComputedStyle(node);
            return [style.transitionDuration, style.transitionTimingFunction];
        }""")
        assert timing[0] == ("0s" if reduced else "0.24s")
        if not reduced:
            assert timing[1] == "linear"
    toast.locator("[data-close-button]").click()
    page.set_viewport_size({"width": 390, "height": 900})
    page.locator(".track-select").click()
    sheet = page.locator('[data-slot="sheet-content"]')
    expect(sheet).to_be_visible()
    for locator, duration in [(sheet, 0.32), (page.locator('[data-slot="sheet-overlay"]'), 0.24)]:
        timing = locator.evaluate("""node => {
            const style = getComputedStyle(node);
            return [parseFloat(style.animationDuration), style.animationTimingFunction];
        }""")
        assert timing[0] == (0.00001 if reduced else duration)
        if not reduced:
            assert timing[1] == "linear"


@pytest.mark.parametrize("reduced", [False, True])
def test_panel_motion_follows_shared_duration_and_easing(browser_page, reduced):  # noqa: F811
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    open_app(page)
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-panel', '320ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
    }""")
    for button in ["#toggle-nav", "#toggle-detail"]:
        timings = page.locator(button).evaluate("""button => {
            button.click();
            return document.getAnimations().filter(animation =>
                animation instanceof CSSTransition && animation.transitionProperty === 'flex-grow'
            ).map(animation => animation.effect.getTiming());
        }""")
        if reduced:
            assert not timings
        else:
            assert timings
            assert all(
                timing["duration"] == 320 and timing["easing"] == "linear" for timing in timings
            )
