"""Completion stays on deck; only an explicit next step or navigation advances it."""

from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_playback import item, local_audio
from test_web_run_trace import bind_trace, trace_run


def test_completed_dig_results_next_batch_and_motion(browser_page):
    page = browser_page
    page.clock.install()
    open_app(page)
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '400ms')")
    page.evaluate("""() => {
        window.digAnimations = [];
        const animate = Element.prototype.animate;
        Element.prototype.animate = function(...args) {
            const animation = animate.apply(this, args);
            window.digAnimations.push(animation);
            return animation;
        };
    }""")
    scenarios = [
        (1440, False, "button"),
        (390, True, "navigation"),
    ]
    for run_id, (width, reduced, advance) in enumerate(scenarios, start=1):
        _check_completed_dig(page, run_id, width, reduced, advance)


def _check_completed_dig(page, run_id, width, reduced, advance):
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    page.set_viewport_size({"width": width, "height": 1000})
    run = trace_run() | {"id": run_id}
    run["events"] = [{"line": "Old progress that belongs in Activity"}]
    draft = bind_trace(page, run)
    snapshot = draft.snapshot
    state = {"prepared": 0}

    def current():
        result = snapshot()
        if run["status"] == "done" and not state["prepared"]:
            result.update(selectors=[], exists=False, can_start=False)
        return result

    draft.snapshot = current
    next_artists = [f"Next selector {i}" for i in range(1, 16)]

    def prepare(route):
        state["prepared"] += 1
        draft.rows.clear()
        for name in next_artists:
            draft.add({"name": name})
        route.fulfill(status=202, json=draft.snapshot())

    page.route("**/api/digs/prepare", prepare)
    page.locator("#sync").click()
    expect(page.locator(".dig-selector .dig-person-name")).to_have_text(["Selector"])
    page.get_by_role("button", name="Start dig", exact=True).click()
    if width == 390:
        expect(page.locator("main #run")).to_be_in_viewport()
        expect(page.get_by_role("button", name="Start dig", exact=True)).to_have_count(0)
    else:
        expect(page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    page.evaluate("window.digAnimations = []")
    tracks = [{**item(i), "title": f"New track {i}", "model_fit": 0.9} for i in range(1, 13)]
    run.update(
        status="done",
        finished_at="2026-10-26T00:02:14Z",
        result={"queue": {"total": 150}, "recommendations": tracks},
    )
    run["progress"].update(state="done", sequence=20)
    for stage in run["progress"]["stages"]:
        stage["status"] = "done"
    page.clock.fast_forward(1300)
    expect(page.get_by_role("button", name="Next Dig", exact=True)).to_be_visible()
    expect(page.locator("#heading")).to_have_text("New Dig" if width == 390 else "On Deck")
    expect(page.locator('[data-slot="toast"]')).to_have_count(0)
    expect(page.get_by_text("Old progress that belongs in Activity")).to_be_hidden()
    expect(page.locator(".dig-selector .dig-person-name")).to_have_text(["Selector"])
    expect(page.get_by_role("button", name="Dig progress", exact=True)).to_have_attribute(
        "aria-expanded", "false"
    )
    recommendations = page.get_by_role("button", name="Recommended tracks · 10", exact=True)
    expect(recommendations).to_have_attribute("aria-expanded", "true")
    if width == 1440:
        expect(page.locator(".dig-track .dig-model-fit")).to_have_count(10)
        expect(
            page.get_by_role("progressbar", name="Assessment for New track 1", exact=True)
        ).to_have_attribute("aria-valuenow", "90")
    expect(page.locator(".dig-completion-sections .dig-track")).to_have_count(10)
    if width == 390 and advance == "navigation":
        check_playback_through_history(page, tracks)
        for w, h in [(320, 568), (844, 390), (390, 844)]:
            page.set_viewport_size({"width": w, "height": h})
            next_dig = page.get_by_role("button", name="Next Dig", exact=True)
            expect(next_dig).to_be_in_viewport(ratio=1)
            assert next_dig.bounding_box()["height"] >= 44
            expect(page.locator(".dig-track").first).to_be_in_viewport(ratio=1)
            assert page.locator(".dig-completion-sections").evaluate(
                "e=>e.scrollHeight <= e.clientHeight + 1"
            )
    assert state["prepared"] == 0
    durations = page.evaluate(
        "window.digAnimations.filter(a => a.id === 'track-crossfade').map(a => a.effect.getTiming().duration)"
    )
    assert not durations if reduced else 400 in durations
    recommendations.click()
    expect(recommendations).to_have_attribute("aria-expanded", "false")
    recommendations.click()
    page.get_by_role("button", name="Dig progress", exact=True).click()
    expect(page.locator("#run")).to_be_visible()
    page.get_by_role("button", name="Dig progress", exact=True).click()
    if advance == "button":
        # Reuse the completed desktop dig for the short-phone scroll reset.
        page.set_viewport_size({"width": 390, "height": 568})
        expect(page.get_by_role("heading", name="Artists in this dig")).to_be_visible()
        page.locator("main").evaluate("el => el.scrollTop = 400")
        assert page.locator("main").evaluate("el => el.scrollTop") > 100
        page.get_by_role("button", name="Next Dig", exact=True).evaluate(
            "e => { e.click(); e.click(); }"
        )
    else:
        page.get_by_role("button", name="Listen", exact=True).click()
        page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.locator(".dig-selector .dig-person-name")).to_have_text(next_artists)
    expect(page.locator("main")).to_have_js_property("scrollTop", 0)
    expect(page.get_by_role("heading", name="Artists in this dig")).to_have_count(0)
    expect(page.get_by_role("button", name="Next Dig", exact=True)).to_have_count(0)
    expect(page.locator(".dig-completion-sections")).to_have_count(0)
    expect(page.locator("#run")).to_have_count(0)
    expect(page.get_by_role("button", name="Start dig", exact=True)).to_be_enabled()
    assert state["prepared"] == 1
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if advance == "button":
        page.get_by_role("button", name="Listen", exact=True).click()
        expect(page.locator(".track-row").first).to_be_visible()


def check_playback_through_history(page, tracks):
    local_audio(page)
    page.route("**/api/tracks/2", lambda route: route.fulfill(json=tracks[1]))
    page.route("**/api/tracks/4", lambda route: route.fulfill(json=tracks[3]))
    past = {"name": "Selector", "person_id": 1, "sets": [], "recommendations": tracks[:4]}
    page.route(
        "**/api/people/history?*",
        lambda route: route.fulfill(json={"items": [past], "total": 1}),
    )
    page.get_by_role("button", name="Play New track 2", exact=True).click()
    player = page.get_by_role("dialog", name="Now playing", exact=True)
    expect(player.locator("#playing strong")).to_have_text("New track 2")
    audio = page.locator("audio").element_handle()
    page.wait_for_function("audio => audio.currentTime > 0", arg=audio)
    page.go_back()
    page.get_by_role("tab", name="History", exact=True).click()
    expect(page.locator(".dig-completion-sections")).to_have_count(0)
    entry = page.get_by_role("button", name="View last dig for Selector")
    entry.click()
    history = page.get_by_role("region", name="Last dig")
    expect(history.get_by_role("button", name="Recommended tracks · 4")).to_be_visible()
    expect(history.locator(".dig-track")).to_have_count(3)
    # Only the available panel width changes here. The phone shell stays mounted.
    page.set_viewport_size({"width": 700, "height": 1000})
    expect(history.locator(".dig-track")).to_have_count(4)
    page.set_viewport_size({"width": 390, "height": 1000})
    history.get_by_role("button", name="Show all 4").click()
    expect(history.locator(".dig-track")).to_have_count(4)
    fourth = history.get_by_role("button", name="Track details: New track 4", exact=True)
    fourth.click()
    expect(page.get_by_role("main", name="Track details")).to_be_visible()
    page.go_back()
    expect(fourth).to_be_focused()
    page.go_back()
    expect(entry).to_be_focused()
    page.get_by_role("tab", name="On Deck", exact=True).click()
    expect(page.locator(".dig-completion-sections .dig-track")).to_have_count(10)
    expect(page.locator(".mini-identity")).to_have_accessible_name("Now playing: New track 2")
    # The active results must outlive both shell remounts. The API is already
    # serving a fresh draft, so reconstructing from /api/digs loses this batch.
    page.set_viewport_size({"width": 1440, "height": 900})
    expect(page.locator("#inspector .dig-completion-sections .dig-track")).to_have_count(10)
    expect(page.locator(".workspace-header").get_by_role("button", name="Next Dig")).to_be_visible()
    expect(page.locator(".dig-selector .dig-person-name")).to_have_text(["Selector"])
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator("main .dig-completion-sections .dig-track")).to_have_count(10)
    expect(page.locator(".mini-identity")).to_have_accessible_name("Now playing: New track 2")
    assert audio.evaluate("el => el === document.querySelector('audio') && !el.paused")
