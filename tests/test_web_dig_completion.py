"""Completion stays on deck; only an explicit next step or navigation advances it."""

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_run_trace import bind_trace, trace_run


@pytest.mark.parametrize(
    ("width", "reduced", "advance"),
    [
        (1440, False, "button"),
        (390, True, "button"),
        (390, False, "history"),
        (1440, True, "navigation"),
    ],
)
def test_completed_dig_results_next_batch_and_motion(browser_page, width, reduced, advance):
    page = browser_page
    page.clock.install()
    page.emulate_media(reduced_motion="reduce" if reduced else "no-preference")
    page.set_viewport_size({"width": width, "height": 1000})
    open_app(page)
    run = trace_run()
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

    def prepare(route):
        state["prepared"] += 1
        draft.rows.clear()
        draft.add({"person_id": 99, "name": "Next selector"})
        route.fulfill(status=202, json=draft.snapshot())

    page.route("**/api/digs/prepare", prepare)
    page.locator("#sync").click()
    page.get_by_role("button", name="Start dig", exact=True).click()
    expect(page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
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
    run.update(
        status="done",
        finished_at="2026-10-26T00:02:14Z",
        result={
            "queue": {"total": 150},
            "recommendations": [
                {
                    "track_id": i,
                    "title": f"New track {i}",
                    "artist": "Producer",
                    "model_fit": 0.9,
                    "links": [],
                }
                for i in range(1, 13)
            ],
        },
    )
    run["progress"].update(state="done", sequence=20)
    for stage in run["progress"]["stages"]:
        stage["status"] = "done"
    page.clock.fast_forward(1300)
    expect(page.get_by_role("button", name="Next Dig", exact=True)).to_be_visible()
    expect(page.locator("#heading")).to_have_text("On Deck")
    expect(page.locator('[data-slot="toast"]')).to_have_count(0)
    expect(page.get_by_text("Old progress that belongs in Activity")).to_be_hidden()
    expect(page.locator(".dig-selector .dig-person-name")).to_have_text(["Selector"])
    expect(page.get_by_role("button", name="Dig progress", exact=True)).to_have_attribute(
        "aria-expanded", "false"
    )
    expect(page.get_by_role("button", name="Recommended tracks", exact=True)).to_have_attribute(
        "aria-expanded", "true"
    )
    expect(page.locator(".dig-completion-sections .dig-track")).to_have_count(10)
    assert state["prepared"] == 0
    durations = page.evaluate(
        "window.digAnimations.filter(a => a.id === 'track-crossfade').map(a => a.effect.getTiming().duration)"
    )
    assert not durations if reduced else 400 in durations
    page.get_by_role("button", name="Recommended tracks", exact=True).click()
    expect(page.get_by_role("button", name="Recommended tracks", exact=True)).to_have_attribute(
        "aria-expanded", "false"
    )
    page.get_by_role("button", name="Recommended tracks", exact=True).click()
    page.get_by_role("button", name="Dig progress", exact=True).click()
    expect(page.locator("#run")).to_be_visible()
    page.get_by_role("button", name="Dig progress", exact=True).click()
    if advance == "button":
        page.get_by_role("button", name="Next Dig", exact=True).evaluate(
            "e => { e.click(); e.click(); }"
        )
    elif advance == "history":
        page.get_by_role("tab", name="History", exact=True).click()
        page.get_by_role("tab", name="On Deck", exact=True).click()
    else:
        page.get_by_role("button", name="Listen", exact=True).click()
        page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.locator(".dig-selector .dig-person-name")).to_have_text(["Next selector"])
    expect(page.get_by_role("button", name="Next Dig", exact=True)).to_have_count(0)
    expect(page.locator(".dig-completion-sections")).to_have_count(0)
    expect(page.locator("#run")).to_have_count(0)
    expect(page.get_by_role("button", name="Start dig", exact=True)).to_be_enabled()
    assert state["prepared"] == 1
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
