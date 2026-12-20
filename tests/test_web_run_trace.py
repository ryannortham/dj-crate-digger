"""Dig traces use local snapshots and streams, never live sources or paid assessments."""

import json
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect
from test_web_browser import open_app
from web_helpers import PreparedDigDouble


def test_activity_automatically_loads_older_days_and_retries_without_losing_rows(browser_page):
    width = 390
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    history = [
        {
            "id": run_id,
            "kind": "sync",
            "status": "done",
            "started_at": f"2026-10-{24 + (run_id - 1) // 20:02}T00:00:00Z",
        }
        for run_id in range(45, 0, -1)
    ]
    cursors = []
    fail = True

    def runs(route):
        cursor = int(parse_qs(urlsplit(route.request.url).query).get("before", [46])[0])
        cursors.append(cursor)
        if cursor == 26 and fail:
            route.fulfill(status=502, json={"detail": "Older activity unavailable"})
        else:
            route.fulfill(json=[run for run in history if run["id"] < cursor][:20])

    page.route("**/api/runs?*", runs)
    page.route("**/api/runs", runs)
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("button", name="Logs", exact=True).click()
    expect(page.locator(".activity-row")).to_have_count(20)
    page.locator('[data-run-id="26"]').scroll_into_view_if_needed()
    expect(page.locator('[data-slot="toast-description"]')).to_have_text(
        "Older activity unavailable"
    )
    expect(page.locator(".activity-row")).to_have_count(20)
    fail = False
    page.locator('[data-slot="toast"][data-type="error"] [data-slot="toast-action"]').click()
    expect(page.locator(".activity-row")).to_have_count(40)
    page.locator('[data-run-id="6"]').scroll_into_view_if_needed()
    expect(page.locator(".activity-row")).to_have_count(45)
    page.locator('[data-run-id="1"]').scroll_into_view_if_needed()
    expect(page.locator('[data-run-id="1"]')).to_be_visible()
    assert cursors[0] == 46 and cursors[-1] == 6
    assert cursors.count(6) == 1
    assert page.locator(".activity-day").count() == 3
    assert (
        page.locator(".activity-row").evaluate_all(
            "rows => new Set(rows.map(row => row.dataset.runId)).size"
        )
        == 45
    )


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
                    "activity": [
                        {
                            "sequence": 2,
                            "elapsed": 1,
                            "event": "collection_reading",
                            "detail": "Reading your Library collection",
                        },
                        {
                            "sequence": 3,
                            "elapsed": 4,
                            "event": "collection_read",
                            "detail": "Library: 12,480 tracks read",
                        },
                    ],
                },
                {
                    "id": "import",
                    "name": "Import selected sets",
                    "status": "done",
                    "sets": 8,
                    "tracks": 143,
                    "started_elapsed": 4,
                    "finished_elapsed": 5,
                    "activity": [
                        {
                            "sequence": 5,
                            "elapsed": 5,
                            "event": "set_imported",
                            "detail": "Imported Selector @ Warehouse · 24 track entries",
                        },
                    ],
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


def test_activity_filters_reset_pagination_and_keep_diagnostic_event_text(browser_page):
    width = 390
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(
        page,
        integrations=[
            {"kind": "provider", "name": "catalogue", "label": "Music catalogue", "enabled": False},
            {"kind": "provider", "name": "archive", "label": "Archive service", "enabled": False},
        ],
    )
    run = {
        "id": 1,
        "kind": "links-match",
        "status": "failed",
        "params": {"provider": "catalogue"},
        "started_at": "2026-10-26T00:00:00Z",
        "result": {"status": "partial"},
        "events": [{"sequence": 1, "elapsed": 2, "line": "Model scoring retry: HTTP 503"}],
    }
    history = [
        dict(run, id=i, kind="sync", status="done", params={}, result={}) for i in range(26, 1, -1)
    ] + [run]
    history[0] = dict(history[0], kind="digs-start")
    history[-2] = dict(
        run, id=2, kind="integrations-check", status="blocked", params={"name": "archive"}
    )
    queries = []

    def runs(route):
        query = parse_qs(urlsplit(route.request.url).query)
        queries.append(query)
        rows = history
        if "kind" in query:
            rows = [row for row in rows if row["kind"] in query["kind"]]
        if "status" in query:
            rows = [
                row
                for row in rows
                if row["status"] in query["status"]
                or "issues" in query["status"]
                and row["status"] in {"failed", "blocked"}
            ]
        if "integration" in query:
            rows = [
                row
                for row in rows
                if (row["params"].get("provider") or row["params"].get("name"))
                in query["integration"]
            ]
        if "before" in query:
            rows = [row for row in rows if row["id"] < int(query["before"][0])]
        route.fulfill(json=rows[:20])

    page.route("**/api/runs", runs)
    page.route("**/api/runs?*", runs)
    page.route("**/api/runs/1", lambda route: route.fulfill(json=run))
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("button", name="Logs", exact=True).click()
    page.locator('[data-run-id="7"]').scroll_into_view_if_needed()
    rows = page.locator(".activity-row")
    expect(rows).to_have_count(26)
    toggle = page.get_by_role("button", name="Toggle log filters", exact=True)
    expect(toggle).to_have_attribute("aria-expanded", "false")
    toggle.click()
    bar = page.get_by_role("group", name="Log filters", exact=True)
    expect(bar.get_by_role("heading", name="Filters:", exact=True)).to_be_visible()
    page.get_by_role("button", name="Filter statuses", exact=True).click()
    page.get_by_role("option", name="With issues", exact=True).click()
    expect(rows).to_have_count(2)
    expect(page.get_by_role("button", name="Filter statuses", exact=True)).to_be_focused()
    assert queries[-1] == {"status": ["issues"]}
    page.get_by_role("button", name="Filter operations", exact=True).click()
    page.get_by_role("listbox", name="Operations", exact=True).press("Escape")
    expect(page.get_by_role("button", name="Filter operations", exact=True)).to_be_focused()
    page.get_by_role("button", name="Filter operations", exact=True).press("Enter")
    expect(
        page.get_by_role("listbox", name="Operations", exact=True).get_by_role("combobox")
    ).to_have_count(0)
    expect(page.get_by_role("option", name="Find listening links", exact=True)).to_have_text(
        "Find listening links"
    )
    expect(page.get_by_role("option", name="Dig", exact=True)).to_have_count(1)
    page.get_by_role("option", name="Find listening links", exact=True).click()
    expect(rows).to_have_count(1)
    field = page.get_by_role("combobox", name="Search logs", exact=True)
    field.fill("catalogue")
    suggestions = page.get_by_role("listbox", name="Matching log filters", exact=True)
    expect(suggestions.locator("[cmdk-group-heading]")).to_have_count(0)
    expect(suggestions.get_by_role("option")).to_have_count(1)
    page.get_by_role("option", name="Music catalogue", exact=True).click()
    expect(field).to_have_value("")
    expect(rows).to_have_count(1)
    page.get_by_role("button", name="Details for Find listening links · catalogue").click()
    expect(page.get_by_role("list", name="Saved events")).to_contain_text(
        "Model scoring retry: HTTP 503"
    )
    assert queries[-1] == {
        "kind": ["links-match"],
        "status": ["issues"],
        "integration": ["catalogue"],
    }
    field.fill("integrations-check")
    expect(page.get_by_role("option", name="Test connection", exact=True)).to_have_text(
        "Test connection"
    )
    page.get_by_role("option", name="Test connection", exact=True).click()
    expect(rows).to_have_count(1)
    page.get_by_role("button", name="Filter integrations", exact=True).click()
    expect(
        page.get_by_role("listbox", name="Integrations", exact=True).get_by_role("combobox")
    ).to_have_count(0)
    page.get_by_role("option", name="Archive service", exact=True).click()
    expect(rows).to_have_count(2)
    assert queries[-1] == {
        "kind": ["integrations-check", "links-match"],
        "status": ["issues"],
        "integration": ["archive", "catalogue"],
    }
    page.get_by_role("button", name="Filter statuses", exact=True).click()
    expect(page.get_by_role("option", name="Incomplete", exact=True)).to_contain_text(
        "Partial results"
    )
    page.get_by_role("option", name="All failures", exact=True).click()
    expect(bar.get_by_role("button", name="Remove With issues filter", exact=True)).to_be_visible()
    expect(bar.get_by_role("button", name="Remove All failures filter", exact=True)).to_be_visible()
    expect(rows).to_have_count(2)
    toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(toggle).to_have_text("6")
    expect(rows).to_have_count(2)
    toggle.click()
    expect(rows).to_have_count(2)
    page.reload()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(rows).to_have_count(2)
    page.get_by_role("button", name="Remove Music catalogue filter", exact=True).click()
    expect(rows).to_have_count(1)
    page.get_by_role("button", name="Remove Archive service filter", exact=True).click()
    expect(rows).to_have_count(2)
    field.fill("missing")
    page.get_by_role("option", name="missing", exact=True).click()
    expect(page.get_by_text("No logs match your filters.")).to_be_visible()
    page.get_by_role("button", name="Reset", exact=True).click()
    expect(page.locator('[data-run-id="26"]')).to_be_visible()
    field.fill("digs-start")
    expect(page.get_by_role("option", name="Dig", exact=True)).to_have_count(1)
    with page.expect_response(
        lambda response: (
            "/api/runs?" in response.url
            and parse_qs(urlsplit(response.url).query).get("kind") == ["digs-start", "sync"]
        )
    ):
        page.get_by_role("option", name="Dig", exact=True).click()
    expect(page.locator('[data-run-id="26"]')).to_be_visible()
    expect(page.locator('[data-run-id="25"]')).to_be_visible()
    expect(page.locator('[data-run-id="2"]')).to_have_count(0)
    assert queries[-1]["kind"] == ["digs-start", "sync"]
    expect(bar.get_by_role("button", name="Remove Dig filter", exact=True)).to_have_count(1)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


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
    run_path = f"**/api/runs/{run['id']}"
    page.route(run_path, lambda route: route.fulfill(json=run))
    page.route(
        f"{run_path}/events?*",
        lambda route: route.fulfill(
            body=f"id: {run['progress']['sequence']}\nevent: snapshot\ndata: {json.dumps({'run': run, 'reset': True})}\n\n",
            content_type="text/event-stream",
        ),
    )
    return draft


def test_trace_survives_updates_navigation_and_reload(browser_page):
    width = 390
    motion = "reduce"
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
    expect(banner).to_contain_text("12,480 tracks owned")
    expect(banner).to_contain_text("8 sets searched")
    expect(banner).to_contain_text("0 recommendations available")
    banner.get_by_role("button", name="Imported collection 4s", exact=True).click()
    expect(banner).to_contain_text("Library: 12,480 tracks read")
    banner.get_by_role("button", name="Imported sets 1s", exact=True).click()
    expect(banner).to_contain_text("Imported Selector @ Warehouse · 24 track entries")
    trigger = banner.get_by_role("button", name="Updating recommendations", exact=True)
    trigger.click()
    trigger.click()
    trigger.focus()
    run["progress"]["stages"][2]["done"] = 400
    run["progress"]["sequence"] = 9
    page.clock.fast_forward(1300)
    expect(banner).to_contain_text("0 recommendations available")
    expect(trigger).to_be_focused()
    expect(trigger).to_have_attribute("aria-expanded", "false")
    page.evaluate("document.documentElement.style.setProperty('--motion-content', '0ms')")
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator("main #run")).to_have_count(0)
    page.locator("#sync").click()
    expect(banner).to_contain_text("0 recommendations available")
    page.reload()
    expect(page.locator("#run")).to_contain_text("0 recommendations available")
    page.locator("#run").get_by_role("button", name="Imported collection 4s", exact=True).click()
    expect(page.locator("#run")).to_contain_text("Library: 12,480 tracks read")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    row = page.locator('[data-stage="enrichment"] [data-slot="trace-title"]')
    expect(row).to_be_visible()
    assert row.evaluate("e => e.scrollWidth <= e.clientWidth + 1")
    spinner = page.locator('[data-stage="recommendations"] svg').first
    assert spinner.evaluate("e => getComputedStyle(e).animationName") == "none"
