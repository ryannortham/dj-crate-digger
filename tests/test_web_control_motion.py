"""Global timing overrides and accessible control descriptions in both motion modes."""

from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_connections import integrations


def test_controls_follow_global_timing_and_reduced_motion(browser_page):
    page = browser_page
    data = integrations()
    data[0]["fields"].append(
        {
            "key": "mode",
            "label": "Reading mode",
            "type": "select",
            "value": "Full",
            "choices": ["Full", "Quick"],
            "help": "Choose how much to read.",
        }
    )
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
        for mode, expected in [("reduce", "0s"), ("no-preference", "0.24s")]:
            page.emulate_media(reduced_motion=mode)
            styles = locator.evaluate_all(
                """(nodes, pseudo) => nodes.map(node => {
                    const style = getComputedStyle(node, pseudo);
                    return [style.transitionDuration, style.transitionTimingFunction,
                            style.transitionProperty];
                })""",
                pseudo,
            )
            for duration, easing, properties in styles:
                assert duration == expected
                assert easing == "linear"
                assert "all" not in properties
                assert "width" not in properties

    shared_timing(page.locator(".nav-button"))
    shared_timing(page.locator(".player .review-up"))
    shared_timing(page.locator(".track-row"))
    shared_timing(page.locator('[data-slot="slider-thumb"]'))
    page.get_by_role("button", name="Settings", exact=True).click()
    settings_tabs = page.get_by_role("tablist", name="Settings", exact=True)
    expect(settings_tabs.get_by_role("tab", name="Account", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    # The outgoing listening tabs remain visible while React prepares navigation.
    # Wait for the destination first, then its transition, before reading pseudo styles.
    page.wait_for_function("!document.activeViewTransition")
    shared_timing(settings_tabs.get_by_role("tab"))
    shared_timing(settings_tabs.get_by_role("tab"), "::after")
    settings_tabs.get_by_role("tab", name="Discovery", exact=True).click()
    expect(page.locator('[data-slot="button-group"]').first).to_be_visible()
    expect(page.get_by_role("radiogroup", name="Explore", exact=True)).to_be_visible()
    group = page.get_by_role("radiogroup", name="Explore")
    expect(group).to_have_accessible_description(
        "Use 20% of searches to explore less familiar artists from your collection."
    )
    page.wait_for_function("!document.querySelector('.loading-transition-snapshot')")
    shared_timing(page.locator(".setting-choice"))
    page.route(
        "**/api/settings",
        lambda route: route.fulfill(json={"search_target_exploration_share": 0.1}),
    )
    explore = page.get_by_role("radiogroup", name="Explore").get_by_role(
        "radio", name="10%", exact=True
    )
    explore.click()
    expect(explore).to_be_checked()

    page.get_by_role("tab", name="Connections", exact=True).click()
    page.wait_for_function("!document.querySelector('.loading-transition-snapshot')")

    shared_timing(page.locator('[data-slot="input"]'))
    shared_timing(page.locator('[data-slot="switch"]'))
    shared_timing(page.locator('[data-slot="switch-thumb"]'))
    expect(page.get_by_label("Database folder", exact=True)).to_have_accessible_description("")
    expect(page.get_by_role("combobox", name="Reading mode")).to_have_accessible_description("")
    expect(page.get_by_text("The folder on your server.", exact=True)).to_have_count(0)
    expect(page.get_by_text("Choose how much to read.", exact=True)).to_have_count(0)
    assert page.locator("[aria-describedby]").evaluate_all(r"""nodes => nodes.every(node =>
        node.getAttribute('aria-describedby').split(/\s+/).every(id => document.getElementById(id))
    )""")
    assert page.locator("button button, button a, a button, a a").count() == 0
    page.route(
        "**/api/integrations/collection/rekordbox",
        lambda route: route.fulfill(json=data[0]),
    )
    switch = page.get_by_label("Enable rekordbox", exact=True)
    for reduced in (False, True):
        page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
        data[0]["fields"][0]["value"] = reduced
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
        expect(switch).to_be_checked(checked=reduced)
        assert len(set(positions)) == 1 if reduced else len(set(positions)) > 2
