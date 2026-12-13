"""Prepared dig interactions use durable server-shaped doubles, never live sources."""

import re
from urllib.parse import parse_qs, urlsplit

from auth_helpers import OwnerClient as TestClient
from auth_helpers import create_owner_app as create_app
from playwright.sync_api import expect
from test_prepared_digs import prepared as prepared
from test_web_browser import open_app
from web_helpers import PreparedDigDouble, fulfil_web_response


def test_history_paginates_on_scroll_and_keeps_rows_when_the_next_page_fails(browser_page):
    width = 390
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page, queue={"items": []})
    PreparedDigDouble(page)
    rows = [
        {
            "person_id": i,
            "name": f"DJ {i:03}",
            "checked_at": "2026-10-26",
            "sets": [{"title": f"Set {i}", "url": f"https://example.test/set/{i}"}],
            "recommendations": [],
        }
        for i in range(1, 71)
    ]
    reads = []
    failure = {"pending": True}

    def history(route):
        params = parse_qs(urlsplit(route.request.url).query)
        search = params.get("contains", [""])[0]
        offset, limit = int(params["offset"][0]), int(params["limit"][0])
        reads.append((search, offset))
        if not search and offset == 30 and failure["pending"]:
            failure["pending"] = False
            return route.fulfill(status=503, json={"detail": "History temporarily unavailable"})
        matches = [row for row in rows if search.casefold() in row["name"].casefold()]
        route.fulfill(json={"items": matches[offset : offset + limit], "total": len(matches)})

    page.route("**/api/people/history?*", history)
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.get_by_role("tab", name="History", exact=True).click()
    cards = page.locator(".dig-history-person")
    expect(cards).to_have_count(30)
    expect(page.get_by_role("button", name="Show more", exact=True)).to_have_count(0)
    toggle = cards.first.locator(".dig-history-select")
    expect(toggle).to_have_attribute("aria-pressed", "false")
    toggle.click()
    expect(page.get_by_role("button", name="Sets checked", exact=True)).to_have_attribute(
        "aria-expanded", "false"
    )
    page.get_by_role("button", name="Sets checked", exact=True).click()
    expect(page.get_by_role("link", name="Set 1", exact=True)).to_be_visible()
    assert reads == [("", 0)]
    page.get_by_role("button", name="Back to history").click()
    expect(toggle).to_be_focused()
    cards.last.scroll_into_view_if_needed()
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "Request failed."
    )
    expect(cards).to_have_count(30)
    expect(toggle).to_have_attribute("aria-pressed", "true")
    page.locator('[data-slot="toast"][data-type="error"] [data-slot="toast-action"]').click()
    expect(cards).to_have_count(60)
    cards.last.scroll_into_view_if_needed()
    expect(cards).to_have_count(70)
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_role("status", name="Loading more history")).to_have_count(0)
    assert reads == [("", 0), ("", 30), ("", 30), ("", 60)]
    selected = page.get_by_role("button", name="View last dig for DJ 065", exact=True)
    selected.click()
    panel = page.locator(".dig-history-sheet")
    panel.get_by_role("button", name="Sets checked", exact=True).click()
    expect(panel.get_by_role("link", name="Set 65", exact=True)).to_be_visible()
    panel.get_by_role("button", name="Sets checked", exact=True).click()
    page.get_by_role("button", name="Back to history").click()
    page.wait_for_function("history.state?.digHistory?.selected === 65")
    scroll = page.locator("main").evaluate("e => e.scrollTop")
    page.wait_for_function(
        "value => Math.abs(history.state.digHistory.scrollTop - value) < 2", arg=scroll
    )
    page.reload()
    expect(cards).to_have_count(70)
    expect(selected).to_have_attribute("aria-pressed", "true")
    page.wait_for_function(
        "value => Math.abs(document.querySelector('main').scrollTop - value) < 2", arg=scroll
    )
    expect(page.locator(".dig-history-sheet")).to_have_count(0)
    selected.click()
    expect(panel.get_by_role("heading", name="DJ 065", exact=True)).to_be_visible()
    expect(panel.get_by_role("button", name="Sets checked", exact=True)).to_have_attribute(
        "aria-expanded", "false"
    )
    page.get_by_role("button", name="Back to history").click()
    page.get_by_role("combobox", name="Search history").fill("DJ 06")
    page.get_by_role("combobox", name="Search history").press("Enter")
    expect(cards).to_have_count(10)
    assert all("DJ 06" in name for name in cards.locator("strong").all_text_contents())
    assert reads[-1] == ("DJ 06", 0)
    expect(page.get_by_role("status", name="Loading more history")).to_have_count(0)
    page.wait_for_function(
        "JSON.parse(history.state?.digHistory?.search || '[]')[0]?.value === 'DJ 06'"
    )
    page.reload()
    expect(page.get_by_role("combobox", name="Search history")).to_have_value("DJ 06")
    expect(cards).to_have_count(10)


def test_removing_cards_collapses_the_gap_and_preserves_feedback(browser_page):
    width = 390
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    page.emulate_media(reduced_motion="no-preference")
    open_app(page)
    draft = PreparedDigDouble(page, [{"person_id": i, "name": f"Selector {i}"} for i in (1, 2, 3)])
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.evaluate("""() => {
        document.documentElement.style.setProperty('--motion-panel', '600ms');
        document.documentElement.style.setProperty('--ease-standard', 'linear');
    }""")
    cards = page.locator(".dig-selector")
    expect(cards).to_have_count(3)
    first = cards.first.bounding_box()
    next_y = cards.nth(1).bounding_box()["y"]
    toggle = page.get_by_role("button", name="Dislike Selector 1", exact=True)
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(toggle).to_have_class(re.compile("dig-membership-toggle"))
    expect(toggle).to_have_text("Dislike")
    toggle.evaluate("e => e.click()")
    page.wait_for_function("document.getAnimations().some(a => a.id === 'dig-card-remove')")
    state = page.evaluate("""() => {
        const animation = document.getAnimations().find(a => a.id === 'dig-card-remove');
        animation.pause();
        animation.currentTime = 300;
        const cards = document.querySelectorAll('.dig-selector');
        return {
            duration: animation.effect.getTiming().duration,
            height: cards[0].getBoundingClientRect().height,
            opacity: Number(getComputedStyle(cards[0]).opacity),
            nextY: cards[1].getBoundingClientRect().y,
        };
    }""")
    expect(toggle).to_have_attribute("aria-pressed", "false")
    assert state["duration"] == 600
    assert 0 < state["height"] < first["height"]
    assert 0 < state["opacity"] < 1
    assert first["y"] < state["nextY"] < next_y
    expect(page.get_by_role("button", name="Start dig", exact=True)).to_be_disabled()
    page.evaluate("document.getAnimations().find(a => a.id === 'dig-card-remove').play()")
    expect(cards).to_have_count(2)
    assert abs(cards.first.bounding_box()["y"] - first["y"]) < 1
    assert draft.rows[0]["verdict"] == "down"
    assert not draft.rows[0]["removed"]
    expect(page.get_by_role("button", name="Undo", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Dislike Selector 2", exact=True).click()
    expect(cards).to_have_count(1)
    assert draft.rows[1]["verdict"] == "down"


def test_dig_panel_hosts_controls_progress_and_results(browser_page):
    width = 390
    page = browser_page
    page.set_viewport_size({"width": width, "height": 745})
    page.clock.install()
    open_app(page)
    PreparedDigDouble(page, [{"person_id": i, "name": f"Selector {i}"} for i in range(1, 13)])
    page.get_by_role("button", name="New Dig", exact=True).click()
    cards = page.locator(".dig-selector")
    expect(cards).to_have_count(12)
    page.wait_for_function("!document.activeViewTransition")
    first, second = cards.nth(0).bounding_box(), cards.nth(1).bounding_box()
    assert second["y"] > first["y"]
    panel = page.locator(".dig-page-header")
    start = panel.get_by_role("button", name="Start dig", exact=True)
    expect(start).to_be_visible()
    expect(start).to_have_attribute("data-variant", "primary")

    expect(start).to_have_accessible_description("12 sets")
    assert start.bounding_box()["height"] >= 44
    page.set_viewport_size({"width": 320, "height": 568})
    expect(panel.get_by_role("heading", level=1)).to_have_text("New Dig")
    assert panel.evaluate("""el => [el, ...el.querySelectorAll('h1, button, [role=tablist]')]
        .every(node => node.scrollWidth <= node.clientWidth)""")
    page.set_viewport_size({"width": width, "height": 745})
    expect(start).to_be_in_viewport()
    bounds, main = panel.bounding_box(), page.locator("main").bounding_box()
    assert abs(bounds["y"] + bounds["height"] - main["y"]) < 2
    page.locator("main").evaluate("e => e.scrollTop = e.scrollHeight")
    last = page.get_by_role("link", name="Selector 12 @ Test Venue")
    expect(last).to_be_in_viewport()
    expect(start).to_be_in_viewport()
    assert last.bounding_box()["y"] + last.bounding_box()["height"] <= main["y"] + main["height"]
    start.click()
    expect(panel.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    expect(page.locator("main > .screen-content > #run")).to_have_count(0)
    page.clock.fast_forward(1300)
    expect(page.locator("#heading")).to_have_text("New Dig")
    result = page.locator("main #run")
    expect(page.locator("#inspector #run")).to_have_count(0)
    expect(result).to_have_count(0)
    page.clock.fast_forward(8100)
    expect(result).to_have_count(0)


def test_two_column_removal_moves_cards_across_columns(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 2135, "height": 1000})
    page.emulate_media(reduced_motion="no-preference")
    open_app(page)
    PreparedDigDouble(page, [{"person_id": i, "name": f"Selector {i}"} for i in range(1, 5)])
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.wait_for_function("!document.activeViewTransition")
    page.evaluate("document.documentElement.style.setProperty('--motion-panel', '600ms')")
    cards = page.locator(".dig-selector")
    expect(cards).to_have_count(4)
    old_first = cards.first.bounding_box()
    old_second = cards.nth(1).bounding_box()
    page.get_by_role("button", name="Remove Selector 1", exact=True).click()
    expect(cards).to_have_count(3)
    page.wait_for_function("document.getAnimations().some(a => a.id === 'dig-card-move')")
    for animation in page.evaluate(
        "document.getAnimations().filter(a => a.id === 'dig-card-move').map(a => a.effect.getTiming().duration)"
    ):
        assert animation == 600
    page.wait_for_function("!document.getAnimations().some(a => a.id === 'dig-card-move')")
    new_first = cards.first.bounding_box()
    assert abs(new_first["x"] - old_first["x"]) < 1
    assert abs(new_first["y"] - old_first["y"]) < 1
    assert new_first["x"] < old_second["x"]


def test_active_dig_restores_progress_after_navigation_and_reload(browser_page):
    width = 390
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    page.clock.install()
    calls = open_app(page, run_status="running")
    draft = PreparedDigDouble(
        page,
        [{"person_id": 1, "name": "Odd Mob"}],
        record=lambda method, path, body: calls.append((method, path)),
    )
    state = {"started": False, "status": "running", "submissions": 0}
    snapshot = draft.snapshot
    draft.snapshot = lambda: (
        snapshot()
        | {
            "locked": state["started"] and state["status"] == "running",
            "busy": state["started"] and state["status"] == "running",
            "imported": state["started"] and state["status"] == "done",
        }
    )

    def runs(route):
        if route.request.method == "POST":
            if route.request.post_data_json["kind"] == "digs-start":
                state["started"] = True
                state["submissions"] += 1
            route.fallback()
        else:
            route.fulfill(
                json=[{"id": 1, "kind": "digs-start", "status": state["status"]}]
                if state["started"]
                else []
            )

    def progress(route):
        route.fulfill(
            json={
                "id": 1,
                "kind": "digs-start",
                "status": state["status"],
                "events": [{"event": "ranking", "line": "Assessing new tracks"}],
                "result": {"queue": {"items": [], "total": 0}} if state["status"] == "done" else {},
            }
        )

    page.route("**/api/runs", runs)
    page.route("**/api/runs/1", progress)
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.get_by_role("button", name="Start dig", exact=True)).to_be_enabled()
    preparations = calls.count(("POST", "/api/digs/prepare"))
    toggle = page.locator(".dig-selector .dig-membership-toggle")
    expect(toggle).to_have_text("Dislike")
    page.get_by_role("button", name="Start dig", exact=True).click()
    expect(page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    expect(toggle).to_have_accessible_name("Digging for Odd Mob")
    expect(toggle).to_have_attribute("aria-busy", "true")
    expect(toggle.locator(".lucide-loader-circle")).to_be_visible()
    expect(toggle.locator(".lucide-pickaxe")).to_have_count(0)
    page.clock.fast_forward(1300)
    expect(page.locator("#run")).to_contain_text("Assessing new tracks")
    for _ in range(2):
        page.get_by_role("button", name="Listen", exact=True).click()
        toast = page.locator('[data-slot="toast"]')
        expect(toast).to_have_attribute("data-type", "loading")
        expect(toast).to_contain_text("Assessing new tracks")
        expect(toast.get_by_role("button", name="View dig", exact=True)).to_have_count(0)
        page.get_by_role("button", name="New Dig", exact=True).click()
        expect(page.locator("#run")).to_be_visible()
        expect(page.locator("#run")).to_contain_text("Assessing new tracks")
        expect(page.get_by_text("Another task is running.", exact=False)).to_have_count(0)
        expect(page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    expect(page.get_by_role("button", name="View activity", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("button", name="Activity", exact=True).click()
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.locator("#run")).to_be_visible()
    expect(page.locator("#run")).to_contain_text("Assessing new tracks")
    assert calls.count(("POST", "/api/digs/prepare")) == preparations
    assert state["submissions"] == 1
    page.reload()
    expect(page.locator("#run")).to_be_visible()
    expect(page.locator("#run")).to_contain_text("Assessing new tracks")
    expect(page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    expect(toggle.locator(".lucide-loader-circle")).to_be_visible()
    assert calls.count(("POST", "/api/digs/prepare")) == preparations
    assert state["submissions"] == 1
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator('[data-slot="toast"]')).to_have_attribute("data-type", "loading")
    state["status"] = "done"
    page.clock.fast_forward(1300)
    toast = page.locator('[data-slot="toast"]')
    expect(toast).to_contain_text("Dig complete.")
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.locator("#heading")).to_have_text("New Dig")
    expect(toggle).to_have_text("Dislike")
    expect(toggle).to_have_attribute("aria-busy", "false")
    result = page.locator("main #run")
    expect(page.locator("#inspector #run")).to_have_count(0)
    expect(result).to_have_count(0)


def test_completed_dig_moves_artists_to_history_without_assessment_nag_after_reload(
    browser_page, prepared, monkeypatch
):
    services, source = prepared
    services.digs_add("Manual")
    services.digs_prepare(queued_only=True)
    online_calls = []
    model_calls = []
    monkeypatch.setattr(services, "model_train", lambda **kwargs: model_calls.append(True) or {})

    def queue(*args, offline=False, **kwargs):
        if not offline:
            online_calls.append(True)
        missing = len(online_calls) < 2
        return {
            "items": [],
            "total": 0,
            "notes": [],
            "assessment": {
                "ready": 2 if missing else 3,
                "withheld": 1 if missing else 0,
                "judge_enabled": True,
                "status": "partial" if missing else "ready",
            },
        }

    monkeypatch.setattr(services, "queue_list", queue)
    page = browser_page
    with TestClient(create_app(services, token="fixture"), base_url="http://crate.test") as client:

        def route(route):
            url = urlsplit(route.request.url)
            response = client.request(
                route.request.method,
                url.path + (f"?{url.query}" if url.query else ""),
                content=route.request.post_data,
                headers=route.request.headers,
            )
            fulfil_web_response(route, response)

        page.route("**/*", route)
        page.goto("http://crate.test/?view=dig")
        page.get_by_role("button", name="Start dig", exact=True).click()
        expect(page.get_by_role("button", name="Next Dig", exact=True)).to_be_visible()
        expect(page.locator("#heading")).to_have_text("On Deck")
        expect(page.get_by_role("button", name="Retry missing assessments")).to_have_count(0)
        page.get_by_role("button", name="Next Dig", exact=True).click()
        expect(page.locator(".dig-selector")).to_have_count(0)
        page.get_by_role("tab", name="History", exact=True).click()
        expect(page.locator(".dig-history").get_by_text("Manual", exact=True)).to_be_visible()
        page.reload()
        retry = page.get_by_role("button", name="Retry missing assessments")
        expect(retry).to_have_count(0)
        page.get_by_role("button", name="Artists", exact=True).click()
        expect(retry).to_have_count(0)
        page.get_by_role("button", name="New Dig", exact=True).click()
        expect(retry).to_have_count(0)
        assert len(online_calls) == 0  # The final queue read is cache-only.
        assert len(model_calls) == 0  # Ordinary digs reuse fitted coefficients.
        assert source.calls == ["Manual"]
        page.context.close()
