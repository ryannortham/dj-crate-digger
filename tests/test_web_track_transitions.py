"""Track changes and delayed details crossfade without replacing audio controls."""

import base64

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app


def test_refresh_keeps_one_sidebar_skeleton_until_details_arrive(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 1400})
    page.emulate_media(reduced_motion="no-preference")
    open_app(page)
    queue, details = [], []
    page.route("**/api/queue?*", lambda route: queue.append(route))
    page.route("**/api/tracks/1", lambda route: details.append(route))
    page.reload()
    expect(page.locator("#detail .detail-skeleton")).to_be_visible()
    expect(page.locator("#detail .hero-cover[data-slot=skeleton]")).to_be_visible()
    expect(page.locator("#detail")).to_have_attribute("aria-busy", "true")
    expect(page.get_by_text("Select a track", exact=False)).to_have_count(0)
    page.evaluate("window.initialSidebarSkeleton = document.querySelector('.detail-skeleton')")
    track = {"track_id": 1, "title": "Discovery", "artist": "Producer", "facts": {}}
    queue[0].fulfill(json={"items": [track]})
    expect(page.locator(".track-select")).to_be_visible()
    expect(page.locator("#detail .detail-skeleton")).to_be_visible()
    assert page.evaluate(
        "window.initialSidebarSkeleton === document.querySelector('.detail-skeleton')"
    )
    assert not page.evaluate(
        "document.querySelector('#detail').getAnimations({subtree:true}).some(a => a.id === 'track-crossfade')"
    )
    page.wait_for_function("!document.activeViewTransition")
    assert len(details) == 1
    details[0].fulfill(json={**track, "appearances": []})
    expect(page.locator("#detail .detail-ready")).to_be_visible()
    expect(page.locator("#detail-heading h2")).to_have_text("Discovery")


def test_interrupted_sidebar_fade_preserves_blend_and_fixed_artwork(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 1000})
    page.emulate_media(reduced_motion="no-preference")
    tracks = [
        {"track_id": index, "title": f"Song {index}", "artist": "Producer", "facts": {}}
        for index in range(1, 4)
    ]
    tracks[1]["title"] = "Song 2 — a much longer extended remix title " * 3
    open_app(page, queue={"items": tracks})
    expect(page.locator(".detail-ready")).to_be_visible()
    artwork = page.locator("#detail-heading .hero-cover").bounding_box()
    panel_height = page.locator("#inspector").bounding_box()["height"]
    page.locator("#detail").evaluate(
        "async el => await Promise.allSettled(el.getAnimations({subtree:true}).map(a=>a.finished))"
    )
    pending = {}
    for index in [2, 3]:
        page.route(
            f"**/api/tracks/{index}",
            lambda route: pending.__setitem__(int(route.request.url.rsplit("/", 1)[-1]), route),
        )
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-content', '600ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
    }""")
    page.locator('[data-track-id="2"]').click()
    pending[2].fulfill(
        json={
            **tracks[1],
            "appearances": [{"title": f"Long set {i}", "kind": "set"} for i in range(20)],
        }
    )
    expect(page.locator("#detail-heading h2")).to_have_text(tracks[1]["title"])
    before = page.locator("#detail").evaluate("""el => {
        const animations = el.getAnimations({subtree:true});
        for (const animation of animations) {
            if (animation.id === 'track-crossfade') {
                animation.pause();
                animation.currentTime = 120;
            }
        }
        const content = el.querySelector(':scope > .track-transition > .track-transition-content');
        return {
            opacity: getComputedStyle(content).opacity,
            height: el.querySelector('.track-transition').getBoundingClientRect().height,
            artworkHeight: el.querySelector('#detail-heading .hero-cover').getBoundingClientRect().height,
        };
    }""")
    assert 0 < float(before["opacity"]) < 1
    page.locator('[data-track-id="3"]').click()
    pending[3].fulfill(json={**tracks[2], "appearances": []})
    expect(page.locator("#detail-heading h2")).to_have_text("Song 3")
    after = page.locator("#detail").evaluate("""el => {
        const snapshot = el.closest('[data-slot=scroll-area]').querySelector(':scope > .track-transition-snapshot');
        const animations = el.getAnimations({subtree:true});
        return {
            opacity: snapshot.lastElementChild.style.opacity,
            retained: !!snapshot.querySelector('.track-transition-snapshot'),
            changesHeight: animations.some(a => a.effect.getKeyframes().some(frame => 'height' in frame)),
            artworkHeight: el.querySelector('#detail-heading .hero-cover').getBoundingClientRect().height,
        };
    }""")
    assert after["opacity"] == before["opacity"]
    assert after["retained"]
    assert not after["changesHeight"]
    assert abs(after["artworkHeight"] - before["artworkHeight"]) < 1
    assert abs(after["artworkHeight"] - artwork["height"]) < 1
    assert page.locator("#inspector").bounding_box()["height"] == panel_height
    page.locator("#detail").evaluate(
        "async el => await Promise.allSettled(el.getAnimations({subtree:true}).map(a=>a.finished))"
    )
    expect(page.locator(".inspector-scroll > .track-transition-snapshot")).to_have_count(0)


@pytest.mark.parametrize("reduced", [False, True])
def test_scrolled_long_track_fades_to_short_track_without_vertical_movement(browser_page, reduced):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    tracks = [
        {"track_id": i, "title": f"Song {i}", "artist": "Producer", "facts": {}} for i in [1, 2]
    ]
    open_app(page, queue={"items": tracks})
    page.route(
        "**/api/tracks/1",
        lambda route: route.fulfill(
            json={
                **tracks[0],
                "appearances": [{"title": f"Set {i}", "kind": "set"} for i in range(30)],
            }
        ),
    )
    requests = []
    page.route("**/api/tracks/2", lambda route: requests.append(route))
    page.reload()
    expect(page.locator(".detail-ready")).to_be_visible()
    page.locator("#detail").evaluate(
        "async el => await Promise.allSettled(el.getAnimations({subtree:true}).map(a=>a.finished))"
    )
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '240ms')")
    viewport = page.locator(".inspector-body")
    viewport.evaluate("el => el.scrollTop = 500")
    page.evaluate("() => new Promise(requestAnimationFrame)")
    page.locator('[data-track-id="2"]').click()
    expect(viewport).to_have_js_property("scrollTop", 500)
    requests[0].fulfill(json={**tracks[1], "appearances": []})
    expect(page.locator("#detail-heading h2")).to_have_text("Song 2")
    frames = page.evaluate("""async () => {
        const frames = [];
        for (let i=0; i<20; i++) {
            await new Promise(requestAnimationFrame);
            const viewport = document.querySelector('.inspector-body');
            const snapshot = document.querySelector('.inspector-scroll > .track-transition-snapshot');
            frames.push({
                scroll: viewport.scrollTop,
                top: document.querySelector('#detail-heading').getBoundingClientRect().top,
                viewportTop: viewport.getBoundingClientRect().top,
                outgoing: snapshot ? parseFloat(snapshot.lastElementChild.style.top) : null,
                heightAnimation: document.getAnimations().some(a => a.id === 'track-resize'),
            });
        }
        return frames;
    }""")
    assert all(f["scroll"] == 0 and f["top"] == f["viewportTop"] for f in frames), frames
    assert not any(f["heightAnimation"] for f in frames)
    if not reduced:
        snapshots = [f["outgoing"] for f in frames if f["outgoing"] is not None]
        assert snapshots and all(top == -500 for top in snapshots), frames
    expect(page.locator('.inspector-scroll [data-slot="scroll-area-scrollbar"]')).to_have_count(0)
    expect(page.locator(".inspector-scroll > .track-transition-snapshot")).to_have_count(0)


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("reduced", [False, True])
def test_initial_details_reserve_geometry_and_crossfade(browser_page, width, reduced):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1400})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    open_app(page)
    requests = []
    page.route("**/api/tracks/1", lambda route: requests.append(route))
    page.reload()
    expect(page.locator("#playing strong")).to_have_text("Discovery")
    if width == 390:
        page.locator(".row-details").first.click()
        page.locator("#inspector").evaluate(
            "async node => await Promise.allSettled(node.getAnimations().map(a => a.finished))"
        )
    expect(page.locator(".detail-skeleton")).to_be_visible()
    expect(page.locator(".detail-loading")).to_have_count(0)
    expect(page.locator(".detail-providers [data-slot=skeleton]")).to_have_count(3)
    expect(page.locator("#detail")).to_have_attribute("aria-busy", "true")
    if width == 1440:
        assert page.locator(".inspector-body").evaluate(
            "node => node.scrollHeight <= node.clientHeight"
        )
        expect(page.locator('.inspector-scroll [data-slot="scroll-area-scrollbar"]')).to_have_count(
            0
        )
        assert (
            page.locator("#detail-heading").bounding_box()["width"]
            == page.locator("#inspector").bounding_box()["width"]
        )
    assert len(requests) == 1
    # Force the loaded body to overflow, so scrollbars cannot resize the cover
    # and title when the skeleton is replaced. Read layout on every frame.
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-content', '240ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
        window.originalAudio = document.querySelector('audio');
        window.detailFrames = [];
        function sample() {
            const heading = document.querySelector('#detail-heading').getBoundingClientRect();
            const section = document.querySelector('#detail-content [data-slot="accordion-trigger"]').getBoundingClientRect();
            window.detailFrames.push({
                heading: [heading.x, heading.y, heading.width, heading.height],
                title: document.querySelector('#detail-heading h2').getBoundingClientRect().y,
                providers: document.querySelector('.detail-providers').getBoundingClientRect().height,
                section: [section.y, section.width],
                loadedHeight: document.querySelector('#detail-content .detail-ready [data-slot="accordion-content"]')?.getBoundingClientRect().height,
                animations: document.getAnimations().filter(a => a.id === 'track-crossfade').map(a => ({
                    duration: a.effect.getTiming().duration,
                    easing: a.effect.getTiming().easing,
                    progress: a.effect.getComputedTiming().progress,
                })),
            });
            window.detailSampling = requestAnimationFrame(sample);
        }
        sample();
    }""")
    requests[0].fulfill(
        json={
            "track_id": 1,
            "title": "Discovery",
            "artist": "Producer",
            "facts": {},
            "links": [
                {"provider": provider, "url": f"https://example.com/{provider}"}
                for provider in ["soundcloud", "beatport", "tidal"]
            ],
            "appearances": [
                {"title": f"Selector at Venue {index}", "kind": "set"} for index in range(40)
            ],
        }
    )
    expect(page.locator(".detail-ready")).to_be_visible()
    expect(page.locator("#detail")).to_have_attribute("aria-busy", "false")
    frames = page.evaluate("""async () => {
        for (let frame = 0; frame < 20; frame++) await new Promise(requestAnimationFrame);
        cancelAnimationFrame(window.detailSampling);
        return window.detailFrames;
    }""")
    if width == 1440:
        assert page.locator(".inspector-body").evaluate(
            "node => node.scrollHeight > node.clientHeight"
        )
        expect(page.locator('.inspector-scroll [data-slot="scroll-area-scrollbar"]')).to_have_count(
            1
        )
    for key in ["heading", "title", "providers", "section"]:
        assert all(frame[key] == frames[0][key] for frame in frames), frames
    loaded_heights = [
        frame["loadedHeight"] for frame in frames if frame.get("loadedHeight") is not None
    ]
    assert loaded_heights and max(loaded_heights) - min(loaded_heights) < 1
    animations = [a for frame in frames for a in frame["animations"]]
    if reduced:
        assert not animations
    else:
        assert animations
        assert all(a["duration"] == 240 and a["easing"] == "linear" for a in animations)
        assert any(0 < a["progress"] < 1 for a in animations if a["progress"] is not None)
    expect(page.locator(".detail-skeleton")).to_have_count(0)
    expect(page.locator(".detail-providers [data-slot=skeleton]")).to_have_count(0)
    expect(page.locator(".detail-providers a")).to_have_count(3)
    expect(page.locator(".track-transition-snapshot")).to_have_count(0)
    assert page.evaluate("document.querySelector('audio') === window.originalAudio")


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("reduced", [False, True])
def test_track_selection_and_loaded_details_crossfade(browser_page, width, reduced):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    tracks = [
        {
            "track_id": index,
            "title": f"Song {index}",
            "artist": "Producer",
            "facts": {},
            "links": [{"provider": "tidal", "url": f"https://tidal.com/track/{index}"}],
        }
        for index in range(1, 4)
    ]
    open_app(page, queue={"items": tracks})
    requests = {}
    for index in [2, 3]:
        page.route(
            f"**/api/tracks/{index}",
            lambda route: requests.__setitem__(int(route.request.url.rsplit("/", 1)[-1]), route),
        )
    if width == 390:
        page.locator(".row-details").first.click()
        expect(page.locator("#inspector .mobile-mini")).to_be_visible()
        page.locator("#inspector").evaluate(
            "async node => await Promise.allSettled(node.getAnimations().map(a => a.finished))"
        )
    expect(page.locator(".detail-ready")).to_be_visible()
    expect(page.locator(".track-transition-snapshot")).to_have_count(0)
    page.wait_for_function("!document.activeViewTransition")
    page.evaluate("""() => {
        window.originalAudio = document.querySelector('audio');
        window.originalControls = document.querySelector('.audio-player');
        document.documentElement.style.setProperty('--motion-content', '240ms');
        window.samples = [];
        function sample() {
            window.samples.push({
                height: document.querySelector('.player').getBoundingClientRect().height,
                complete: !!document.querySelector('.detail-ready'),
                skeleton: !!document.querySelector('.detail-skeleton'),
                globalTransition: !!document.activeViewTransition,
                animations: document.getAnimations().filter(a =>
                    a.id === 'track-crossfade'
                ).map(a => ({
                    target: a.effect.target.firstElementChild.className,
                    duration: a.effect.getTiming().duration,
                    progress: a.effect.getComputedTiming().progress,
                    backdrop: getComputedStyle(a.effect.target.closest('[data-slot=scroll-area]')?.querySelector(':scope > .track-transition-snapshot') || a.effect.target.previousElementSibling).opacity,
                    hidden: (a.effect.target.closest('[data-slot=scroll-area]')?.querySelector(':scope > .track-transition-snapshot') || a.effect.target.previousElementSibling).inert,
                })),
            });
            window.sampling = requestAnimationFrame(sample);
        }
        sample();
    }""")
    page.keyboard.press("ArrowDown")
    expect(page.locator("#playing strong")).to_have_text("Song 1")
    expect(page.locator("#detail-heading h2")).to_have_text("Song 1")
    expect(page.locator("#detail")).to_have_attribute("aria-busy", "true")
    expect(page.locator(".detail-ready")).to_be_visible()
    expect(page.locator(".detail-skeleton")).to_have_count(0)
    page.wait_for_function("!document.activeViewTransition")
    selection_frames = page.evaluate(
        """async () => {
            for (let frame = 0; frame < 20; frame++) await new Promise(requestAnimationFrame);
            return window.samples.splice(0);
        }"""
    )
    requests[2].fulfill(
        json={**tracks[1], "facts": {"signals": [{"label": "Second song context", "value": 2}]}}
    )
    expect(page.locator("#detail-heading h2")).to_have_text("Song 2")
    expect(page.locator("#detail-content")).to_contain_text("Second song context")
    page.wait_for_function("!document.activeViewTransition")
    loaded_frames = page.evaluate(
        """async () => {
            for (let frame = 0; frame < 20; frame++) await new Promise(requestAnimationFrame);
            return window.samples.splice(0);
        }"""
    )
    for index, frames in enumerate([selection_frames, loaded_frames]):
        animations = [a for frame in frames for a in frame["animations"]]
        assert all(frame["complete"] and not frame["skeleton"] for frame in frames)
        assert all(not frame["globalTransition"] for frame in frames)
        assert max(f["height"] for f in frames) - min(f["height"] for f in frames) < 1
        if reduced or index == 0:
            assert not animations
        else:
            assert animations
            assert all(a["duration"] == 240 for a in animations)
            assert all(a["backdrop"] == "1" and a["hidden"] for a in animations)
            assert any(0 < a["progress"] < 1 for a in animations if a["progress"] is not None)
    if not reduced:
        targets = {a["target"] for frame in selection_frames for a in frame["animations"]}
        assert not targets
        targets = {a["target"] for frame in loaded_frames for a in frame["animations"]}
        assert "detail-display" in targets
    # Switch away before the third song's details arrive; its late response must
    # never appear under the cached second song's title.
    page.keyboard.press("ArrowDown")
    expect(page.locator("#playing strong")).to_have_text("Song 1")
    expect(page.locator("#detail")).to_have_attribute("aria-busy", "true")
    expect(page.locator("#detail-heading h2")).to_have_text("Song 2")
    page.keyboard.press("ArrowUp")
    expect(page.locator("#detail-heading h2")).to_have_text("Song 2")
    requests[3].fulfill(
        json={**tracks[2], "facts": {"signals": [{"label": "Third song context", "value": 3}]}}
    )
    expect(page.locator("#detail-content")).to_contain_text("Second song context")
    expect(page.locator("#detail-content")).not_to_contain_text("Third song context")
    expect(page.locator("#playing strong")).to_have_text("Song 1")
    assert page.evaluate("document.querySelector('audio') === window.originalAudio")
    assert page.evaluate("document.querySelector('.audio-player') === window.originalControls")
    page.evaluate("cancelAnimationFrame(window.sampling)")


def test_panel_toggles_during_crossfade_do_not_capture_or_fade_the_shell(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    page.emulate_media(reduced_motion="no-preference")
    tracks = [
        {"track_id": index, "title": f"Song {index}", "artist": "Producer", "facts": {}}
        for index in [1, 2]
    ]
    open_app(page, queue={"items": tracks})
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=tracks[1]))
    expect(page.locator(".detail-ready")).to_be_visible()
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '500ms')")
    for button_id, panel_id in [("toggle-nav", "nav"), ("toggle-detail", "inspector-panel")]:
        for index in [1, 0]:
            page.locator(".track-select").nth(index).click()
            frames = page.locator(f"#{button_id}").evaluate(
                """async (button, panelId) => {
                    const frames = [];
                    button.click();
                    for (let frame = 0; frame < 35; frame++) {
                        await new Promise(requestAnimationFrame);
                        frames.push({
                            width: document.getElementById(panelId).getBoundingClientRect().width,
                            globalTransition: !!document.activeViewTransition,
                            playerOpacity: getComputedStyle(document.querySelector('.player')).opacity,
                            local: document.getAnimations().some(a => a.id === 'track-crossfade'),
                        });
                    }
                    return frames;
                }""",
                panel_id,
            )
            assert len({round(frame["width"]) for frame in frames}) > 2
            assert all(not frame["globalTransition"] for frame in frames)
            assert all(frame["playerOpacity"] == "1" for frame in frames)
            assert any(frame["local"] for frame in frames)
            expect(page.locator(".track-transition-snapshot")).to_have_count(0)


@pytest.mark.parametrize("width", [1440, 390])
def test_list_tab_transition_never_paints_over_player(browser_page, width, tmp_path):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="no-preference")
    tracks = [
        {"track_id": index, "title": f"Song {index}", "artist": "Producer", "facts": {}}
        for index in range(1, 25)
    ]
    open_app(page, queue={"items": tracks, "total": len(tracks)})
    reviewed = [
        {**track, "track_id": track["track_id"] + 100, "title": f"Reviewed {track['track_id']}"}
        for track in tracks
    ]
    page.route("**/api/tracks/reviewed**", lambda route: route.fulfill(json={"items": reviewed}))
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '1500ms')")
    before = page.locator(".player").screenshot()
    for tab in ["Reviewed", "New"]:
        page.get_by_role("tab", name=tab, exact=True).click()
        page.wait_for_function(
            "document.getAnimations().some(a => a.animationName === 'screen-in')"
        )
        bounds = page.evaluate("""() => {
            const workspace = document.querySelector('#workspace-layout') ?? document.querySelector('.main-panel');
            const group = getComputedStyle(document.documentElement, '::view-transition-group(workspace)');
            for (const animation of document.getAnimations()) {
                if (!['screen-in', 'screen-out'].includes(animation.animationName)) continue;
                animation.pause();
                animation.currentTime = 750;
            }
            const old = getComputedStyle(document.documentElement, '::view-transition-old(workspace)');
            const incoming = getComputedStyle(document.documentElement, '::view-transition-new(workspace)');
            return {
                clip: group.overflow,
                height: parseFloat(group.height),
                workspace: workspace.clientHeight,
                outgoingOpacity: Number(old.opacity),
                incomingOpacity: Number(incoming.opacity),
                oldTransform: old.transform,
                newTransform: incoming.transform,
            };
        }""")
        assert bounds["clip"] in {"clip", "hidden"}
        assert abs(bounds["height"] - bounds["workspace"]) < 1
        assert bounds["outgoingOpacity"] == 1
        assert 0 < bounds["incomingOpacity"] < 1
        assert bounds["oldTransform"] == bounds["newTransform"] == "none"
        # Compare actual pixels while the transition is paused halfway through.
        during = page.locator(".player").screenshot()
        if during != before:
            (tmp_path / "before.png").write_bytes(before)
            (tmp_path / "during.png").write_bytes(during)
        difference = page.evaluate(
            """async images => {
            const pixels = await Promise.all(images.map(async encoded => {
                const image = new Image();
                image.src = `data:image/png;base64,${encoded}`;
                await image.decode();
                const canvas = document.createElement('canvas');
                canvas.width = image.width;
                canvas.height = image.height;
                const context = canvas.getContext('2d');
                context.drawImage(image, 0, 0);
                return context.getImageData(0, 0, canvas.width, canvas.height).data;
            }));
            return {
                length: pixels[0].length === pixels[1].length,
                max: pixels[0].reduce((max, value, index) => Math.max(max, Math.abs(value - pixels[1][index])), 0),
                changed: pixels[0].reduce((sum, value, index) => sum + (value !== pixels[1][index]), 0),
                beyondRounding: pixels[0].reduce((sum, value, index) =>
                    sum + (Math.abs(value - pixels[1][index]) > 1), 0),
            };
        }""",
            [base64.b64encode(image).decode() for image in [before, during]],
        )
        # Blending an unchanged surface can round each channel by one level;
        # antialiased text edges can differ more in a handful of channels when
        # the workspace's position changes the snapshot's rasterisation origin.
        assert difference["length"] and (
            difference["max"] <= 1
            or (difference["max"] <= 16 and difference["beyondRounding"] <= 48)
        ), (
            difference,
            str(tmp_path),
        )
        page.evaluate("document.activeViewTransition?.skipTransition()")
        page.wait_for_function("!document.activeViewTransition")


@pytest.mark.parametrize("source", ["Settings", "New Dig"])
@pytest.mark.parametrize("width", [1440, 390])
def test_recommendations_entry_crossfades_at_workspace_size(
    browser_page,
    source,
    width,
):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="no-preference")
    open_app(page)
    if width == 1440:
        page.get_by_role("separator", name="Player width").press("ArrowLeft")
    page.get_by_role("button", name=source, exact=True).click()
    expect(page.locator("#heading")).to_have_text("General" if source == "Settings" else "On Deck")
    if source == "Settings":
        expect(page.locator(".discovery-settings")).to_be_visible()
    else:
        expect(page.get_by_role("button", name="Start dig", exact=True)).to_be_visible()
    page.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )
    page.wait_for_function("!document.activeViewTransition")
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '1000ms')")
    workspace = page.locator(".main-panel" if width == 390 else "#workspace-layout")
    before = workspace.bounding_box()
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator("#heading")).to_have_text("Listen")
    page.wait_for_function("document.getAnimations().some(a => a.animationName === 'screen-in')")
    snapshots = page.evaluate("""() => {
        for (const animation of document.getAnimations()) {
            if (!['screen-in', 'screen-out'].includes(animation.animationName)) continue;
            animation.pause();
            animation.currentTime = 500;
        }
        const snapshot = name => {
            const style = getComputedStyle(document.documentElement, `::view-transition-${name}(workspace)`);
            return {width: parseFloat(style.width), height: parseFloat(style.height), transform: style.transform};
        };
        return {old: snapshot('old'), incoming: snapshot('new')};
    }""")
    for snapshot in snapshots.values():
        assert abs(snapshot["width"] - before["width"]) < 1
        assert abs(snapshot["height"] - before["height"]) < 1
        assert snapshot["transform"] == "none"
    page.evaluate("document.activeViewTransition.skipTransition()")
    page.wait_for_function("!document.activeViewTransition")
    after = workspace.bounding_box()
    assert after == before


@pytest.mark.parametrize("engine", ["chromium", "firefox"])
@pytest.mark.parametrize("width", [1440, 2560])
def test_sidebar_fade_snapshot_keeps_the_outgoing_layout(web_playwright, engine, width):
    browser = getattr(web_playwright, engine).launch()
    page = browser.new_page(viewport={"width": width, "height": 1200})
    page.emulate_media(reduced_motion="no-preference")
    tracks = [
        {"track_id": i, "title": f"Song {i}", "artist": "Producer", "facts": {}} for i in [1, 2]
    ]
    open_app(page, queue={"items": tracks})

    def detail(route):
        i = int(route.request.url.rsplit("/", 1)[-1])
        route.fulfill(
            json={
                **tracks[i - 1],
                "appearances": [
                    {
                        "title": f"Related set {j}",
                        "kind": "set",
                        "url": "https://example.com/set",
                    }
                    for j in range(i)
                ],
                "facts": {
                    "credits": [
                        {"person_id": j, "name": f"Producer {j}", "role": "artist"}
                        for j in range(1, i + 2)
                    ]
                },
            }
        )

    page.route("**/api/tracks/1", detail)
    page.route("**/api/tracks/2", detail)
    page.reload()
    expect(page.locator("#detail .track-credits")).to_be_visible()
    page.locator("#detail").evaluate(
        """async el => {
            await document.fonts.ready;
            // Radix measures its opening content after the first layout.
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
            await Promise.allSettled(el.getAnimations({subtree:true}).map(a=>a.finished));
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        }"""
    )
    geometry = """root => Object.fromEntries([
        '.detail-heading', '.detail-identity', '.fact-section', '.appearance-event',
        '.track-credits', '.credit-line'
    ].map(selector => {
        const r = root.querySelector(selector).getBoundingClientRect();
        return [selector, [r.x, r.y, r.width, r.height]];
    }))"""
    before = page.locator("#detail").evaluate(geometry)
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '1000ms')")
    page.locator('[data-track-id="2"]').click()
    expect(page.locator("#detail-heading h2")).to_have_text("Song 2")
    snapshot = page.locator(".inspector-scroll > .track-transition-snapshot")
    expect(snapshot).to_have_count(1)
    during = snapshot.evaluate(geometry)
    for selector in before:
        assert all(
            abs(a - b) < 0.1 for a, b in zip(before[selector], during[selector], strict=True)
        ), (selector, before[selector], during[selector])
    browser.close()
