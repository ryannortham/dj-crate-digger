"""Browser regressions with every request fulfilled locally; no live API or sync."""

import json

import pytest
from playwright.sync_api import Error, expect, sync_playwright

from crate_digger.interfaces.api.app import STATIC


@pytest.fixture
def browser_page():
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Error as error:
            pytest.skip(f"Chromium is unavailable: {error}")
        page = browser.new_page()
        yield page
        browser.close()


def open_app(
    page,
    *,
    queue=None,
    run_status="done",
    review_error=False,
    unauthorised=False,
    run_error=None,
    run_events=None,
):
    item = {"track_id": 1, "artist": "Producer", "title": "Discovery", "facts": {}, "links": []}
    saved = {"verdict": None}
    calls = []
    run_state = {"kind": "sync"}
    crate = {
        "id": 7,
        "name": "Sunset selection",
        "kind": "requested",
        "created_at": "2026-10-16T12:00:00Z",
        "request": {"intent": "rolling sunset"},
        "items": [{**item, "crate_id": 7, "verdict": None}],
    }

    def route(request):
        if request.request.url.startswith("https://embed.tidal.com/"):
            request.fulfill(body="<button>Play</button>", content_type="text/html")
            return
        if request.request.url.startswith("https://resources.tidal.com/"):
            request.abort()
            return
        path = request.request.url.split("crate.test", 1)[-1].split("?", 1)[0]
        calls.append((request.request.method, path))
        status = 200
        if path.startswith("/api/"):
            if unauthorised:
                status, body = 401, {"detail": "unauthorised"}
            elif path == "/api/queue":
                body = {
                    "items": [] if saved["verdict"] not in (None, "clear") else [item],
                    "notes": [],
                    **(queue or {}),
                }
            elif path == "/api/status":
                body = {"next_steps": []}
            elif path == "/api/tracks/1/review":
                saved["verdict"] = json.loads(request.request.post_data)["verdict"]
                status = 500 if review_error else 200
                body = {}
            elif path == "/api/tracks/1":
                body = {**item, "review": saved["verdict"], "appearances": []}
            elif path == "/api/crates":
                body = {"items": [{**crate, "track_count": 1}], "total": 1}
            elif path == "/api/crates/7":
                body = crate
            elif path == "/api/integrations":
                body = []
            elif path == "/api/runs" and request.request.method == "GET":
                body = [{"id": 1, "kind": run_state["kind"], "status": run_status}]
            elif path == "/api/runs":
                run_state["kind"] = json.loads(request.request.post_data)["kind"]
                status = 409 if run_status == "busy" else 200
                body = {"id": 1, "kind": run_state["kind"], "status": "running"}
            elif path == "/api/tracklists/fetch":
                body = {
                    "sources": {
                        "test": {
                            "stop_after": 1,
                            "selection": {"method": "judged", "population": 1},
                            "plan": [{"name": "Selector", "tracklists": 1}],
                        }
                    }
                }
            elif path == "/api/runs/1":
                body = {
                    "id": 1,
                    "kind": run_state["kind"],
                    "status": run_status,
                    "events": run_events or [],
                    "result": crate
                    if run_state["kind"] == "crates-create" and run_status == "done"
                    else {"queue": {"total": 1, "items": [item]}}
                    if run_status == "done"
                    else {},
                    "error": run_error,
                }
            else:
                raise AssertionError(f"Unexpected API request: {path}")
            request.fulfill(status=status, json=body)
            return
        filename = STATIC / (
            "index.html" if path == "/" or path.startswith("/crates/") else path.lstrip("/")
        )
        assert filename.is_file(), path
        content_type = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}[
            filename.suffix
        ]
        request.fulfill(body=filename.read_bytes(), content_type=content_type)

    page.route("**/*", route)
    page.goto("http://crate.test/?view=queue#token=fixture-only")
    if not unauthorised and (queue or {}).get("items", [item]):
        expect(page.locator("#detail h2")).to_have_text(
            (queue or {}).get("items", [item])[0]["title"]
        )
    return calls


@pytest.mark.parametrize(
    "status,message",
    [
        ("done", "Dig complete"),
        ("blocked", "Dig needs attention"),
        ("failed", "Dig failed"),
        ("busy", "Another task is running"),
    ],
)
def test_sync_terminal_states(browser_page, status, message):
    calls = open_app(browser_page, run_status=status)
    browser_page.locator("#sync").click()
    browser_page.get_by_role("button", name="Start dig", exact=True).click()
    expect(browser_page.locator("#run")).to_contain_text(message)
    expect(browser_page.locator("#sync")).to_be_enabled()
    assert ("POST", "/api/runs") in calls


def test_failed_reconnection_shows_cookie_help(browser_page):
    open_app(browser_page, unauthorised=True)
    expect(browser_page.locator("#auth")).to_have_count(0)
    expect(browser_page.locator("#error")).to_contain_text("Allow cookies")


def test_review_saved_before_server_error_is_reconciled(browser_page):
    calls = open_app(browser_page, review_error=True)
    browser_page.locator("#detail").get_by_role("button", name="Like Discovery", exact=True).click()
    expect(browser_page.locator("#toast span")).to_contain_text("Review saved")
    expect(browser_page.locator("#undo")).to_be_visible()
    expect(browser_page.locator(".track-row")).to_have_count(0)
    assert calls.count(("POST", "/api/tracks/1/review")) == 1


def test_current_list_has_no_crate_creation_and_old_links_remain_accessible(browser_page):
    calls = open_app(browser_page)
    expect(browser_page.locator("#ask-form")).to_have_count(0)
    expect(browser_page.locator("#heading")).to_have_text("Recommendations")
    browser_page.get_by_role("button", name="Saved history", exact=True).click()
    browser_page.get_by_role("button", name="Sunset selection", exact=True).click()
    expect(browser_page).to_have_url("http://crate.test/crates/7")
    expect(browser_page.locator("#heading")).to_have_text("Sunset selection")
    assert not any(method == "POST" and path == "/api/runs" for method, path in calls)


@pytest.mark.parametrize("width", [1440, 390])
def test_completed_sync_is_one_dismissible_receipt(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page, run_events=[{"line": "Old progress that belongs in Activity"}])
    page.locator("#sync").click()
    page.get_by_role("button", name="Start dig", exact=True).click()
    expect(page.locator("#run")).to_contain_text("Dig complete")
    expect(page.locator("#toast")).to_be_hidden()
    expect(page.locator("#run")).not_to_contain_text("Old progress")
    page.locator("#run").get_by_role("button", name="Dismiss", exact=True).click()
    expect(page.locator("#run")).to_be_hidden()
    expect(page.locator("#sync")).to_be_focused()


def test_success_receipt_auto_hides_and_activity_keeps_history(browser_page):
    page = browser_page
    page.clock.install()
    open_app(page)
    page.locator("#sync").click()
    page.get_by_role("button", name="Start dig", exact=True).click()
    page.clock.fast_forward(1300)
    expect(page.locator("#run")).to_contain_text("Dig complete")
    page.clock.fast_forward(8100)
    expect(page.locator("#run")).to_be_hidden()
    page.locator("#sync").click()
    page.get_by_role("button", name="Start dig", exact=True).click()
    page.clock.fast_forward(1300)
    page.locator("#run").get_by_role("button", name="View activity").click()
    expect(page.get_by_role("dialog", name="Dig activity", exact=True)).to_be_visible()
    expect(page.locator("#run")).to_be_hidden()
    expect(page.locator("#activity-content")).to_contain_text("Dig complete")


def test_failed_sync_can_be_dismissed_without_hiding_the_error_early(browser_page):
    page = browser_page
    page.clock.install()
    open_app(page, run_status="failed", run_error="RuntimeError: Library folder missing")
    page.locator("#sync").click()
    page.get_by_role("button", name="Start dig", exact=True).click()
    page.clock.fast_forward(1300)
    expect(page.locator("#run")).to_contain_text("Library folder missing")
    page.clock.fast_forward(15000)
    expect(page.locator("#run")).to_be_visible()
    page.locator("#run").get_by_role("button", name="Dismiss", exact=True).click()
    expect(page.locator("#run")).to_be_hidden()


def test_running_progress_keeps_keyboard_focus_across_polling(browser_page):
    page = browser_page
    page.clock.install()
    open_app(
        page,
        run_status="running",
        run_events=[
            {"line": "Read collection"},
            {"line": "Finding tracklists"},
        ],
    )
    page.locator("#sync").click()
    page.get_by_role("button", name="Start dig", exact=True).click()
    page.clock.fast_forward(1300)
    summary = page.locator("#run summary")
    expect(summary).to_have_text("Recent progress")
    summary.click()
    expect(page.locator("#run details")).to_have_attribute("open", "")
    summary.focus()
    page.clock.fast_forward(1300)
    expect(summary).to_be_focused()
    expect(page.locator("#run details")).to_have_attribute("open", "")
    expect(page.locator("#run").get_by_role("button", name="Dismiss", exact=True)).to_have_count(0)


@pytest.mark.parametrize("width", [1280, 390])
def test_missing_assessments_show_actionable_empty_state(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 844})
    calls = open_app(
        page,
        queue={
            "items": [],
            "total": 0,
            "assessment": {"status": "blocked", "ready": 0, "withheld": 120, "judge_enabled": True},
        },
    )
    expect(page.locator(".track-row")).to_have_count(0)
    expect(page.locator("#notice")).to_be_visible()
    expect(page.locator("#notice")).to_contain_text("120 tracks are waiting")
    expect(page.locator("#tracks")).to_contain_text("Waiting for taste assessments")
    expect(page.locator("#tracks")).to_contain_text("Your tracks are still here")
    assert not any(method == "POST" for method, _ in calls)
