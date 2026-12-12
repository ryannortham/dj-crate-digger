"""Motion and layout continuity with local fixtures and real browser animation."""

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app


@pytest.mark.parametrize("reduced", [False, True])
def test_panel_chevrons_reveal_over_sidebar_logo_and_keep_collapsed_inspector_visible(
    browser_page,
    reduced,
):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    open_app(page)
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-fast', '200ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
    }""")
    for panel, toggle_id, direction in [
        (".sidebar", "toggle-nav", 1),
        ("#inspector", "toggle-detail", -1),
    ]:
        toggle = page.locator(f"#{toggle_id}")
        icon = toggle.locator("svg")
        other = page.locator("#toggle-detail" if direction == 1 else "#toggle-nav")
        for collapsed in [False, True]:
            always_visible = collapsed and direction == -1
            page.locator("main").hover()
            expect(toggle).to_have_css("opacity", "1" if always_visible else "0")
            if direction == 1:
                expect(page.locator(".sidebar .brand-logo")).to_have_css("opacity", "1")
            if always_visible:
                expect(icon).to_have_css("transform", "matrix(1, 0, 0, 1, 0, 0)")
            else:
                offset = icon.evaluate(
                    "node => new DOMMatrix(getComputedStyle(node).transform).m41"
                )
                assert offset * direction > 0
            page.locator(panel).hover()
            if not reduced and not always_visible:
                page.wait_for_function(
                    "id => { const o = +getComputedStyle(document.getElementById(id)).opacity; "
                    "return o > 0 && o < 1; }",
                    arg=toggle_id,
                )
                # Reverse an unfinished reveal, then hover again to finish it.
                page.locator("main").hover()
                expect(toggle).to_have_css("opacity", "0")
                page.locator(panel).hover()
            expect(toggle).to_have_css("opacity", "1")
            if collapsed and direction == 1:
                expect(page.locator(".sidebar .brand-logo")).to_have_css("opacity", "0")
            expect(icon).to_have_css("transform", "matrix(1, 0, 0, 1, 0, 0)")
            expect(other).to_have_css("opacity", "0")
            duration = icon.evaluate("node => getComputedStyle(node).transitionDuration")
            assert duration == ("0s" if reduced else "0.2s")
            page.locator("main").hover()
            expect(toggle).to_have_css("opacity", "1" if always_visible else "0")
            toggle.focus()
            expect(toggle).to_have_css("opacity", "1")
            toggle.press("Enter")
            expect(toggle).to_have_attribute("aria-expanded", str(collapsed).lower())
            toggle.blur()


@pytest.mark.parametrize("reduced", [False, True])
def test_sidebar_contents_do_not_snap_during_toggle(browser_page, reduced):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    open_app(page)
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-panel', '400ms');
        document.documentElement.style.setProperty('--motion-fast', '200ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
    }""")
    # Include both endpoints: a snap at the collapse threshold or cleanup must fail too.
    for reverse, expanded in [(False, False), (False, True), (True, True)]:
        frames = page.locator("#toggle-nav").evaluate(
            """async (toggle, reverse) => {
                const panel = document.getElementById('nav');
                const buttons = [...panel.querySelectorAll('.nav-button')];
                const sample = () => ({
                    width: panel.getBoundingClientRect().width,
                    headingInset: panel.getBoundingClientRect().right - toggle.getBoundingClientRect().right,
                    items: buttons.map(button => {
                        const label = button.querySelector('span');
                        const icon = button.querySelector('svg').getBoundingClientRect();
                        return {
                            connected: button.isConnected,
                            x: icon.x - panel.getBoundingClientRect().x,
                            y: icon.y,
                            labelWidth: label.getBoundingClientRect().width,
                            labelHeight: label.getBoundingClientRect().height,
                            opacity: Number(getComputedStyle(label).opacity),
                        };
                    }),
                });
                const frames = [sample()];
                const start = performance.now();
                toggle.click();
                let reversed = false;
                let settledFrames = 0;
                await new Promise(resolve => requestAnimationFrame(function sampleFrame(now) {
                    if (reverse && !reversed && now - start >= 100) {
                        toggle.click();
                        reversed = true;
                        settledFrames = 0;
                    }
                    frames.push(sample());
                    const moving = document.querySelector('[data-panel-motion]');
                    settledFrames = moving ? 0 : settledFrames + 1;
                    if (now - start < 800 && ((reverse && !reversed) || settledFrames < 2))
                        requestAnimationFrame(sampleFrame);
                    else resolve();
                }));
                return frames;
            }""",
            reverse,
        )
        for frame in frames:
            assert abs(frame["headingInset"] - frames[0]["headingInset"]) < 1
            for item, initial in zip(frame["items"], frames[0]["items"], strict=True):
                assert item["connected"]
                for dimension in ["x", "y", "labelWidth", "labelHeight"]:
                    assert abs(item[dimension] - initial[dimension]) < 1, (dimension, frames)
        assert all(item["opacity"] == int(expanded) for item in frames[-1]["items"])
        if not reduced:
            assert len({round(frame["width"]) for frame in frames}) > 2
            assert any(0 < item["opacity"] < 1 for frame in frames for item in frame["items"])
        expect(page.locator("#toggle-nav")).to_have_attribute(
            "aria-expanded", str(expanded).lower()
        )
        assert page.locator(".shell").get_attribute("data-panel-motion") is None


@pytest.mark.parametrize("reduced", [False, True])
def test_inspector_drag_collapse_hides_contents_before_release(browser_page, reduced):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    open_app(page)
    body = page.locator(".inspector-body")
    handle = page.locator("#resize-detail")
    start = handle.bounding_box()
    x, y = start["x"] + start["width"] / 2, start["y"] + start["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(1420, y, steps=15)
    assert page.locator("#inspector-panel").bounding_box()["width"] == 48
    # onLayoutChanged only fires on release; the collapsed bar must already be empty.
    expect(body).to_have_attribute("aria-hidden", "true")
    expect(body).to_have_attribute("inert", "")
    expect(body).to_be_hidden()
    expect(page.locator("#toggle-detail")).to_have_attribute("aria-expanded", "false")
    page.mouse.up()
    expect(body).to_be_hidden()
    # Re-expand using the same divider, still without releasing the pointer.
    end = handle.bounding_box()
    page.mouse.move(end["x"] + end["width"] / 2, y)
    page.mouse.down()
    page.mouse.move(x, y, steps=15)
    expect(body).to_have_attribute("aria-hidden", "false")
    expect(body).to_be_visible()
    expect(page.locator("#toggle-detail")).to_have_attribute("aria-expanded", "true")
    page.mouse.up()
    assert page.locator(".workspace-panels").get_attribute("data-panel-motion") is None


@pytest.mark.parametrize("reduced", [False, True])
def test_panels_toggle_reverse_and_drag_without_lag(browser_page, reduced):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    open_app(page)
    for panel_id, button_id in [("nav", "toggle-nav"), ("inspector-panel", "toggle-detail")]:
        panel = page.locator(f"#{panel_id}")
        original_width = panel.bounding_box()["width"]
        button = page.locator(f"#{button_id}")
        samples = button.evaluate(
            """async (button, id) => {
            const panel = document.getElementById(id);
            const heading = panel.querySelector('.sidebar-heading, .inspector-heading');
            const samples = [];
            const start = performance.now();
            button.click();
            await new Promise(resolve => requestAnimationFrame(function sample(now) {
                samples.push([panel.getBoundingClientRect().width, heading.getBoundingClientRect().height]);
                if (now - start < 300) requestAnimationFrame(sample);
                else resolve();
            }));
            return samples;
        }""",
            panel_id,
        )
        assert max(height for _, height in samples) - min(height for _, height in samples) < 1
        if not reduced:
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


def test_library_sidebar_keeps_labels_inside_buttons_until_it_snaps_closed(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    open_app(page)
    handle = page.locator("#resize-nav").bounding_box()
    x, y = handle["x"] + handle["width"] / 2, handle["y"] + handle["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    for offset in range(0, 181, 10):
        page.mouse.move(x - offset, y)
        sidebar = page.locator(".sidebar")
        if "collapsed" in (sidebar.get_attribute("class") or ""):
            break
        assert sidebar.evaluate("""sidebar => {
            return [...sidebar.querySelectorAll('.nav-button .nav-label')].every(label => {
                const button = label.closest('button').getBoundingClientRect();
                const text = label.getBoundingClientRect();
                return text.left >= button.left && text.right <= button.right;
            });
        }""")
    page.mouse.up()
    expect(page.locator("#toggle-nav")).to_have_attribute("aria-expanded", "false")


@pytest.mark.parametrize("width", [1440, 390])
def test_player_height_is_stable_for_unlinked_tracks_and_errors(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    tracks = [
        {
            "track_id": 1,
            "title": "Linked",
            "artist": "Producer",
            "facts": {},
            "links": [{"provider": "tidal", "url": "https://tidal.com/track/1"}],
        },
        {"track_id": 2, "title": "Unlinked", "artist": "Producer", "facts": {}, "links": []},
    ]
    open_app(page, queue={"items": tracks})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=tracks[1]))
    page.route(
        "**/api/tracks/1/playback",
        lambda route: route.fulfill(
            status=502,
            json={"detail": "Playback is temporarily unavailable. Please try again later."},
        ),
    )
    height = page.locator(".player").bounding_box()["height"]
    title_x = page.locator(".player #playing").bounding_box()["x"]
    assert height < (100 if width == 1440 else 125)
    page.get_by_role("button", name="Play", exact=True).click()
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "temporarily unavailable"
    )
    assert page.locator(".player").bounding_box()["height"] == height
    # Keyboard selection keeps the phone sheet closed.
    page.locator(".track-select").first.focus()
    page.keyboard.press("ArrowDown")
    expect(page.locator(".track-row.selected .track-title strong")).to_have_text("Unlinked")
    expect(page.locator("#playing strong")).to_have_text("Linked")
    expect(page.get_by_role("button", name="Play", exact=True)).to_have_count(1)
    assert page.locator(".player").bounding_box()["height"] == height
    assert page.locator(".player #playing").bounding_box()["x"] == title_x
    if width == 390:
        before = page.locator("main").bounding_box()
        page.locator(".track-select").last.click()
        expect(page.locator("#detail-heading h2")).to_have_text("Unlinked")
        expect(page.locator("#inspector .mobile-mini")).to_be_visible()
        assert page.locator("main").bounding_box() == before
        page.locator("#close-detail").click()
        expect(page.locator(".player")).to_be_visible()
        assert page.locator("main").bounding_box() == before


@pytest.mark.parametrize(("width", "reduced"), [(390, False), (820, True), (1440, False)])
def test_player_geometry_survives_collection_and_recommendation_switches(
    browser_page, width, reduced
):
    from test_web_playback import item, local_audio

    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    tracks = [
        item(),
        {
            **item(2),
            "title": "Collected song",
            "links": [{"provider": "beatport", "playback_mode": "preview"}],
        },
        {
            **item(3),
            "title": "A recommendation with an unusually long remix title " * 3,
            "artist": "Producer, Remixer and Featured Vocalist " * 3,
        },
    ]
    open_app(page, queue={"items": tracks})
    pending = []
    page.route("**/api/tracks/2", lambda route: pending.append(route))
    page.route("**/api/tracks/3", lambda route: route.fulfill(json=tracks[2]))
    local_audio(page)
    page.get_by_role("button", name="Play", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    if width <= 850:
        # The expanded title can wrap; browsing always reserves one playback row.
        mini = page.locator(".mobile-mini")
        baseline = mini.bounding_box()
        page.evaluate("window.originalPlayerAudio = document.querySelector('audio')")
        for index in (1, 2, 0):
            page.locator(".track-select").nth(index).click()
            expect(mini.locator("strong")).to_have_text(tracks[index]["title"])
            assert mini.bounding_box() == baseline
            if index == 1:
                pending[0].fulfill(json={**tracks[1], "owned": True})
                expect(mini).to_contain_text("Preview")
        assert page.evaluate("document.querySelector('audio') === window.originalPlayerAudio")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        return
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-content', '240ms');
        window.originalPlayerAudio = document.querySelector('audio');
        window.playerLayout = () => [
            '.player', '.player-content', '.player .track-transition',
            '.player #playing', '.player-centre', '.player .playback-progress',
            '.player-tools', '.player #detail-actions',
        ].map(selector => {
            const {x,y,width,height} = document.querySelector(selector).getBoundingClientRect();
            return [x,y,width,height];
        });
        window.samplePlayerLayout = async () => {
            const frames = [];
            for (let frame = 0; frame < 18; frame++) {
                await new Promise(requestAnimationFrame);
                frames.push(window.playerLayout());
            }
            return frames;
        };
    }""")
    baseline = page.evaluate("window.playerLayout()")

    def assert_stable(frames):
        for frame in frames:
            for index, (before, after) in enumerate(zip(baseline, frame, strict=True)):
                assert all(abs(a - b) < 1 for a, b in zip(before, after, strict=True)), (
                    index,
                    before,
                    after,
                )

    def switch(name):
        frames = page.get_by_role("button", name=name, exact=True).evaluate(
            "async button => { button.click(); return window.samplePlayerLayout(); }"
        )
        assert_stable(frames)

    switch("Next track")
    expect(page.locator("#playing strong")).to_have_text("Collected song")
    assert len(pending) == 1
    pending[0].fulfill(json={**tracks[1], "owned": True, "date_added": "2026-09-01"})
    assert_stable(page.evaluate("window.samplePlayerLayout()"))
    expect(page.locator("#detail-actions .collection-status")).to_be_visible()
    expect(page.locator("#detail-actions .review-actions")).to_have_count(0)
    switch("Next track")
    expect(page.locator("#detail-actions .review-actions button")).to_have_count(3)
    switch("Previous track")
    expect(page.locator("#detail-actions .collection-status")).to_be_visible()
    switch("Previous track")
    expect(page.locator("#detail-actions .review-actions button")).to_have_count(3)
    interrupted = page.get_by_role("button", name="Next track", exact=True).evaluate("""async button => {
        button.click();
        await new Promise(requestAnimationFrame);
        const first = window.playerLayout();
        document.querySelector('button[aria-label="Previous track"]').click();
        return [first, ...await window.samplePlayerLayout()];
    }""")
    assert_stable(interrupted)
    expect(page.locator("#playing strong")).to_have_text(tracks[0]["title"])
    assert page.evaluate("document.querySelector('audio') === window.originalPlayerAudio")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_navigation_transitions_keep_audio_and_latest_tab(browser_page):
    page = browser_page
    page.emulate_media(reduced_motion="no-preference")
    open_app(page)
    page.evaluate("""() => {
        window.originalAudio = document.querySelector('audio');
    }""")
    page.get_by_role("button", name="Settings", exact=True).click()
    expect(page.get_by_role("tab", name="General", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    page.get_by_role("tab", name="Connections", exact=True).dispatch_event(
        "mousedown", {"button": 0}
    )
    page.get_by_role("tab", name="Activity", exact=True).dispatch_event("mousedown", {"button": 0})
    expect(page.locator("#heading")).to_have_text("Activity")
    expect(page.get_by_role("tab", name="Activity", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    assert page.evaluate("document.querySelector('audio') === window.originalAudio")


@pytest.mark.parametrize("reduced", [False, True])
def test_list_tabs_cache_rows_and_ignore_late_responses_without_changing_song(
    browser_page,
    reduced,
):
    page = browser_page
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    current = {
        "track_id": 1,
        "title": "Current song",
        "artist": "Producer",
        "facts": {},
        "links": [{"provider": "tidal", "url": "https://tidal.com/track/1"}],
    }
    calls = open_app(page, queue={"items": [current], "total": 1})
    requests = []
    page.route("**/api/tracks/reviewed**", lambda route: requests.append(route))
    page.evaluate("window.originalAudio = document.querySelector('audio')")
    assert page.evaluate("window.originalAudio !== null")
    height = page.locator(".player").bounding_box()["height"]
    page.get_by_role("tab", name="Reviewed", exact=True).click()
    expect(page.get_by_role("tab", name="Reviewed", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    expect(page.get_by_role("status", name="Preparing your tracks")).to_be_visible()
    page.get_by_role("tab", name="New", exact=True).click()
    expect(page.locator(".track-select")).to_contain_text("Current song")
    expect(page.get_by_role("status", name="Preparing your tracks")).to_have_count(0)
    # The previous tab's slow response must populate only that tab's cache.
    assert len(requests) == 1
    requests[0].fulfill(
        json={
            "items": [
                {
                    "track_id": 2,
                    "title": "Reviewed song",
                    "artist": "Producer",
                    "facts": {},
                    "links": [],
                    "verdict": "up",
                }
            ],
            "total": 1,
        }
    )
    expect(page.locator(".track-select")).to_contain_text("Current song")
    page.get_by_role("tab", name="Reviewed", exact=True).click()
    expect(page.locator(".track-select")).to_contain_text("Reviewed song")
    page.get_by_role("tab", name="New", exact=True).click()
    expect(page.locator(".track-select")).to_contain_text("Current song")
    page.wait_for_function("!document.activeViewTransition")
    for label, title in [
        ("Reviewed", "Reviewed song"),
        ("New", "Current song"),
        ("Reviewed", "Reviewed song"),
    ]:
        frames = page.get_by_role("tab", name=label, exact=True).evaluate("""async tab => {
            const frames = [];
            tab.dispatchEvent(new MouseEvent('mousedown', {bubbles: true, button: 0}));
            for (let frame = 0; frame < 20; frame++) {
                await new Promise(requestAnimationFrame);
                frames.push({
                    pending: !!document.querySelector('.track-skeleton'),
                    rows: document.querySelectorAll('.track-row').length,
                    animations: document.getAnimations().map(a => a.animationName),
                    chrome: ['main', '.page-header', '#listening-tabs'].map(selector => {
                        const node = document.querySelector(selector);
                        const {x, y, width, height} = node.getBoundingClientRect();
                        return {x, y, width, height};
                    }),
                });
            }
            return frames;
        }""")
        assert all(not frame["pending"] and frame["rows"] == 1 for frame in frames)
        if reduced:
            assert all("screen-in" not in frame["animations"] for frame in frames)
        else:
            assert any("screen-in" in frame["animations"] for frame in frames)
        assert all(frame["chrome"] == frames[0]["chrome"] for frame in frames)
        expect(page.locator(".track-select")).to_contain_text(title)
        expect(page.locator("#playing strong")).to_have_text("Current song")
        assert page.locator(".player").bounding_box()["height"] == height
        assert page.evaluate("document.querySelector('audio') === window.originalAudio")
    assert len(requests) == 1
    assert sum(path == "/api/queue" for _, path in calls) == 1


@pytest.mark.parametrize("reduced", [False, True])
def test_screen_and_tab_motion_uses_shared_tokens_without_moving_shell(browser_page, reduced):
    page = browser_page
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    open_app(page)
    # An override proves the browser uses the shared token, not a JS duration.
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '240ms')")
    for target in [
        page.get_by_role("button", name="Settings", exact=True),
        page.get_by_role("tab", name="Activity", exact=True),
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
                assert all(frame["transform"] in (None, "none") for frame in animation["frames"])


@pytest.mark.parametrize(
    ("width", "reduced", "navigation", "group", "destination", "origin"),
    [
        (1440, False, "Listen", "Listening", "Reviewed", "New"),
        (390, True, "Listen", "Listening", "Reviewed", "New"),
        (390, False, "Settings", "Settings", "Activity", "General"),
        (1440, True, "Settings", "Settings", "Activity", "General"),
        (1440, False, "New Dig", "Dig views", "History", "On Deck"),
        (390, True, "New Dig", "Dig views", "History", "On Deck"),
    ],
)
def test_every_tab_group_uses_shared_motion_and_handles_interrupted_switches(
    browser_page, width, reduced, navigation, group, destination, origin
):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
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
    page.get_by_role("button", name=navigation, exact=True).click()
    tabs = page.get_by_role("tablist", name=group, exact=True)
    expect(tabs.get_by_role("tab", name=origin, exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    if group == "Settings":
        # General loads in its own chunk. Start measuring once the origin has mounted.
        expect(page.get_by_role("radiogroup", name="Explore", exact=True)).to_be_visible()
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
    tabs.get_by_role("tab", name=destination, exact=True).dispatch_event("mousedown", {"button": 0})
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


def test_inspector_contents_do_not_rewrap_during_toggle(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    page.emulate_media(reduced_motion="no-preference")
    open_app(page)
    page.locator("#detail-heading h2").evaluate(
        "node => node.textContent = 'A long track title with enough words to wrap at the expanded width'"
    )
    body_width = page.locator(".inspector-body").bounding_box()["width"]
    title_height = page.locator("#detail-heading h2").bounding_box()["height"]
    for _ in range(2):
        frames = page.locator("#toggle-detail").evaluate("""async button => {
            const frames = [];
            button.click();
            for (let frame = 0; frame < 20; frame++) {
                await new Promise(requestAnimationFrame);
                if (!document.querySelector('[data-panel-motion]')) continue;
                frames.push({
                    width: document.querySelector('.inspector-body').getBoundingClientRect().width,
                    height: document.querySelector('#detail-heading h2').getBoundingClientRect().height,
                    panel: document.querySelector('#inspector-panel').getBoundingClientRect().width,
                });
            }
            return frames;
        }""")
        assert len({round(frame["panel"]) for frame in frames}) > 2
        assert all(abs(frame["width"] - body_width) < 1 for frame in frames), (body_width, frames)
        assert all(abs(frame["height"] - title_height) < 1 for frame in frames)
    # The outer navigation group must not resize or fade the nested inspector.
    frames = page.locator("#toggle-nav").evaluate("""async button => {
        const frames = [];
        button.click();
        for (let frame = 0; frame < 20; frame++) {
            await new Promise(requestAnimationFrame);
            const body = document.querySelector('.inspector-body');
            frames.push({width: body.getBoundingClientRect().width, opacity: getComputedStyle(body).opacity});
        }
        return frames;
    }""")
    assert all(abs(frame["width"] - body_width) < 1 for frame in frames), (body_width, frames)
    assert all(frame["opacity"] == "1" for frame in frames)


@pytest.mark.parametrize("collapsed", [False, True])
def test_navigation_preserves_resized_sidebars(browser_page, collapsed):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    open_app(page)
    page.route("**/api/tracks/reviewed**", lambda route: route.fulfill(json={"items": []}))
    page.get_by_role("separator", name="Player width").press("ArrowLeft")
    page.get_by_role("separator", name="Library width").press("ArrowRight")
    page.wait_for_function("document.getElementById('nav').getBoundingClientRect().width > 290")
    page.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )
    if collapsed:
        page.locator("#toggle-nav").click()
        page.locator("#toggle-detail").click()
    nav_width = page.locator("#nav").bounding_box()["width"]
    detail_width = page.locator("#inspector-panel").bounding_box()["width"]
    page.evaluate("window.originalAudio = document.querySelector('audio')")
    for target in ["New Dig", "Settings"]:
        # Sample every rendered frame, not just the final layout.
        widths = page.get_by_role("button", name=target, exact=True).evaluate(
            """async button => {
                const widths = [];
                button.click();
                for (let frame = 0; frame < 15; frame++) {
                    await new Promise(requestAnimationFrame);
                    widths.push(document.getElementById('nav').getBoundingClientRect().width);
                }
                return widths;
            }"""
        )
        assert all(abs(width - nav_width) < 1 for width in widths)
        page.get_by_role("button", name="Listen", exact=True).click()
        expect(page.locator("#inspector-panel")).to_be_visible()
        assert abs(page.locator("#nav").bounding_box()["width"] - nav_width) < 1
        assert abs(page.locator("#inspector-panel").bounding_box()["width"] - detail_width) < 1
    page.get_by_role("tab", name="Reviewed", exact=True).click()
    assert abs(page.locator("#inspector-panel").bounding_box()["width"] - detail_width) < 1

    assert page.evaluate("document.querySelector('audio') === window.originalAudio")
    page.get_by_role("button", name="Settings", exact=True).click()
    page.reload()
    expect(page.get_by_role("tab", name="General", exact=True)).to_be_visible()
    assert abs(page.locator("#nav").bounding_box()["width"] - nav_width) < 1
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator("#inspector-panel")).to_be_visible()
    assert abs(page.locator("#inspector-panel").bounding_box()["width"] - detail_width) < 1
    page.set_viewport_size({"width": 1600, "height": 900})
    page.wait_for_function(
        "width => Math.abs(document.getElementById('nav').getBoundingClientRect().width - width) < 1",
        arg=nav_width,
    )
    assert abs(page.locator("#inspector-panel").bounding_box()["width"] - detail_width) < 1


def test_collapse_and_navigation_in_one_task_preserves_inspector_width(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    open_app(page)
    expect(page.locator("#detail-content")).to_be_visible()
    # No rendering opportunity between collapse and navigation: ResizeObserver
    # cannot report the collapsed pixels before React removes the panel.
    width = page.evaluate("""() => {
        document.getElementById('toggle-detail').click();
        const width = document.getElementById('inspector-panel').getBoundingClientRect().width;
        document.getElementById('sync').click();
        return width;
    }""")
    assert width == 48
    expect(page.locator('#workspace[data-view="dig"]')).to_be_visible()
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator("#inspector-panel")).to_be_visible()
    assert page.locator("#inspector-panel").bounding_box()["width"] == width


@pytest.mark.parametrize("width", [1440, 1024, 390])
def test_first_recommendations_load_reserves_player_height(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    page.goto("http://crate.test/?view=dig")
    expect(page.locator("#heading")).to_have_text("On Deck")
    requests = []
    page.route("**/api/queue?*", lambda route: requests.append(route))
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.get_by_role("status", name="Preparing your tracks")).to_be_visible()
    pending = page.locator("main").bounding_box()
    player_height = page.locator(".player").bounding_box()["height"]
    assert len(requests) == 1
    requests[0].fulfill(
        json={
            "items": [
                {
                    "track_id": 1,
                    "title": "Discovery",
                    "artist": "Producer",
                    "facts": {},
                    "links": [],
                }
            ]
        }
    )
    expect(page.locator("#playing strong")).to_have_text("Discovery")
    assert abs(page.locator(".player").bounding_box()["height"] - player_height) < 1
    after = page.locator("main").bounding_box()
    assert abs(after["height"] - pending["height"]) < 1
    assert after["y"] == pending["y"]


@pytest.mark.parametrize(("width", "reduced"), [(390, False), (1440, True)])
def test_browser_history_uses_shared_navigation_motion(
    browser_page,
    width,
    reduced,
):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    open_app(page)
    page.evaluate("""() => {
        window.originalAudio = document.querySelector('audio');
        document.documentElement.style.setProperty('--motion-content', '500ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
    }""")
    page.get_by_role("button", name="Settings", exact=True).click()
    expect(page.locator(".discovery-settings")).to_be_visible()
    page.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )
    page.wait_for_function("!document.activeViewTransition")
    for navigate, heading in [(page.go_back, "Listen"), (page.go_forward, "General")]:
        navigate()
        expect(page.locator("#heading")).to_have_text(heading)
        if reduced:
            assert not page.evaluate(
                "document.getAnimations().some(a => a.animationName === 'screen-in')"
            )
        else:
            page.wait_for_function(
                "document.getAnimations().some(a => a.animationName === 'screen-in')"
            )
            timings = page.evaluate("""() => document.getAnimations().filter(a =>
                ['screen-in', 'screen-out'].includes(a.animationName)
            ).map(a => a.effect.getTiming())""")
            assert len(timings) == 2
            assert all(
                timing["duration"] == 500 and timing["easing"] == "linear" for timing in timings
            )
            page.evaluate("document.activeViewTransition.finished")
        assert page.evaluate("document.querySelector('audio') === window.originalAudio")
