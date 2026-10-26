"""Dig traces use local snapshots and streams, never live sources or paid assessments."""

import json
from pathlib import Path

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app
from web_helpers import PreparedDigDouble


def trace_run():
    return {
        "id": 1,
        "kind": "digs-start",
        "status": "running",
        "started_at": "2026-10-26T00:00:00Z",
        "progress": {
            "version": 1,
            "sequence": 8,
            "state": "running",
            "stages": [
                {
                    "id": "collection",
                    "name": "Update your collection",
                    "status": "done",
                    "tracks": 12480,
                    "started_elapsed": 0,
                    "finished_elapsed": 4,
                },
                {
                    "id": "import",
                    "name": "Import selected sets",
                    "status": "done",
                    "sets": 8,
                    "tracks": 143,
                    "started_elapsed": 4,
                    "finished_elapsed": 5,
                },
                {
                    "id": "recommendations",
                    "name": "Update recommendations",
                    "status": "running",
                    "done": 200,
                    "total": 620,
                    "unit": "tracks",
                    "scope": "candidates",
                    "detail": "Checking candidate tracks",
                },
                {
                    "id": "enrichment",
                    "name": "Find listening links and artwork",
                    "status": "pending",
                },
            ],
        },
        "events": [],
    }


def bind_trace(page, run):
    started = False
    draft = PreparedDigDouble(page)
    snapshot = draft.snapshot

    def current_draft():
        locked = started and run["status"] == "running"
        return snapshot() | {"locked": locked, "busy": locked}

    draft.snapshot = current_draft

    def runs(route):
        nonlocal started
        if route.request.method == "POST":
            if json.loads(route.request.post_data)["kind"] == "artwork-enrich":
                route.fallback()
            else:
                started = True
                route.fulfill(json=run)
        else:
            route.fulfill(json=[run])

    page.route("**/api/runs", runs)
    page.route("**/api/runs/1", lambda route: route.fulfill(json=run))
    page.route(
        "**/api/runs/1/events?*",
        lambda route: route.fulfill(
            body=f"id: {run['progress']['sequence']}\nevent: snapshot\ndata: {json.dumps({'run': run, 'reset': True})}\n\n",
            content_type="text/event-stream",
        ),
    )


@pytest.mark.parametrize(("width", "motion"), [(1440, "reduce"), (390, "no-preference")])
def test_trace_survives_updates_navigation_and_reload(browser_page, width, motion):
    page = browser_page
    page.clock.install()
    page.emulate_media(reduced_motion=motion)
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    run = trace_run()
    bind_trace(page, run)
    page.locator("#sync").click()
    page.get_by_role("button", name="Start dig", exact=True).click()
    banner = page.locator("#run")
    expect(banner).to_contain_text("12,480 owned tracks")
    expect(banner).to_contain_text("8 sets · 143 track entries")
    expect(banner).to_contain_text("200 of 620 tracks checked")
    trigger = banner.get_by_role("button", name="Updating recommendations", exact=True)
    trigger.click()
    trigger.focus()
    run["progress"]["stages"][2]["done"] = 400
    run["progress"]["sequence"] = 9
    page.clock.fast_forward(1300)
    expect(banner).to_contain_text("400 of 620 tracks checked")
    expect(trigger).to_be_focused()
    expect(trigger).to_have_attribute("aria-expanded", "false")
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '0ms')")
    page.get_by_role("button", name="Recommendations", exact=True).click()
    expect(page.locator("main #run")).to_have_count(0)
    page.locator("#sync").click()
    expect(banner).to_contain_text("400 of 620 tracks checked")
    page.reload()
    expect(page.locator("#run")).to_contain_text("400 of 620 tracks checked")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    row = page.locator('[data-stage="enrichment"] [data-slot="trace-title"]')
    expect(row).to_be_visible()
    assert row.evaluate("e => e.scrollWidth <= e.clientWidth + 1")
    if motion == "reduce":
        spinner = page.locator('[data-stage="recommendations"] svg').first
        assert spinner.evaluate("e => getComputedStyle(e).animationName") == "none"
    page.screenshot(path=str(Path("/tmp") / f"crate-dig-trace-{width}.png"))


@pytest.mark.parametrize("width", [1440, 390])
def test_completed_trace_keeps_warnings_and_returns_to_recommendations(browser_page, width):
    page = browser_page
    page.clock.install()
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    run = trace_run()
    bind_trace(page, run)
    page.locator("#sync").click()
    page.get_by_role("button", name="Start dig", exact=True).click()
    expect(page.locator("#run")).to_contain_text("200 of 620 tracks checked")
    run.update(status="done", finished_at="2026-10-26T00:02:14Z", result={"queue": {"total": 150}})
    run["progress"].update(state="done", sequence=20)
    run["progress"]["stages"][2].update(status="done", tracks=150, withheld=2)
    run["progress"]["stages"][3].update(status="done", warning="1 lookup failed; 3 deferred.")
    page.clock.fast_forward(1300)
    expect(page.locator("#heading")).to_have_text("Recommendations")
    expect(page.locator("main #run")).to_have_count(0)
    expect(page.locator(".track-row")).to_have_count(1)
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Activity", exact=True).click()
    expect(page.locator("main #run")).to_contain_text("Dig complete")
    expect(page.locator("main #run")).to_contain_text("150 current recommendations")
    expect(page.locator("main #run")).to_contain_text("2 tracks await complete assessments.")
    expect(page.locator("main #run")).to_contain_text("1 lookup failed; 3 deferred.")
