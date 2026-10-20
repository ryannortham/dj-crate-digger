"""Review-control acceptance with fixture tracks and every browser request intercepted."""

import json
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error, expect, sync_playwright

from crate_digger.interfaces.api.app import STATIC


@pytest.fixture
def review_browser():
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Error as error:
            pytest.skip(f"Chromium unavailable: {error}")
        yield browser
        browser.close()


def open_review_page(browser, *, phone=False, people=False, auth_on_track=None):
    context = browser.new_context(
        viewport={"width": 390 if phone else 1440, "height": 844 if phone else 1000},
        is_mobile=phone,
        has_touch=phone,
    )
    items = [
        {
            "track_id": index,
            "artist": f"Producer {index}",
            "title": f"Track {index}",
            "facts": {"sets": 1, "djs": ["Selector"], "last_seen": "2026-10-15"},
            "links": (
                [
                    {
                        "provider": "tidal",
                        "label": "Tidal",
                        "url": "https://tidal.com/browse/track/123",
                    }
                ]
                if index == 1
                else []
            ),
        }
        for index in range(1, 13)
    ]
    verdicts = {}
    reviews = []
    provider_requests = []
    errors = []

    def route(request):
        url = urlsplit(request.request.url)
        if url.netloc == "tidal.com":
            # This proves the link opens its intended target without contacting Tidal.
            provider_requests.append(request.request.url)
            request.fulfill(
                body="<!doctype html><title>Fixture provider</title>", content_type="text/html"
            )
            return
        assert url.netloc == "crate.test", f"Unexpected network request: {request.request.url}"
        path = url.path
        if path == "/api/queue":
            request.fulfill(
                json={"items": [i for i in items if not verdicts.get(i["track_id"])], "notes": []}
            )
        elif path == "/api/tracks/reviewed":
            reviewed = [
                {**i, "verdict": verdicts[i["track_id"]]}
                for i in items
                if verdicts.get(i["track_id"])
            ]
            request.fulfill(json={"items": reviewed, "total": len(reviewed)})
        elif path == "/api/crates":
            request.fulfill(json={"items": [], "total": 0})
        elif path == "/api/status":
            request.fulfill(json={"next_steps": []})
        elif path in {"/api/settings", "/api/traits", "/api/integrations", "/api/runs"}:
            request.fulfill(json={} if path == "/api/settings" else [])
        elif path == "/api/prefs":
            request.fulfill(json=[])
        elif path.startswith("/api/tracks/"):
            track_id = int(path.split("/")[3])
            if path.endswith("/review"):
                body = json.loads(request.request.post_data)
                reviews.append((track_id, body["verdict"]))
                verdicts[track_id] = None if body["verdict"] == "clear" else body["verdict"]
                request.fulfill(json={"track_id": track_id, "verdict": body["verdict"]})
            elif track_id == auth_on_track:
                request.fulfill(status=401, json={"detail": "unauthorised"})
            else:
                request.fulfill(
                    json={
                        **items[track_id - 1],
                        "review": verdicts.get(track_id),
                        "appearances": (
                            [
                                {
                                    "kind": "set",
                                    "curators": ["Selector"],
                                    "title": "Fixture set",
                                    "recorded_at": "2026-10-15",
                                }
                            ]
                            if people
                            else []
                        ),
                    }
                )
        else:
            filename = STATIC / ("index.html" if path == "/" else path.lstrip("/"))
            assert filename.is_file(), path
            mime = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}[
                filename.suffix
            ]
            request.fulfill(body=filename.read_bytes(), content_type=mime)

    context.route("**/*", route)
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto("http://crate.test/?view=queue#token=fixture-only")
    expect(page.locator("#detail-heading h2")).to_have_text("Track 1")
    return page, verdicts, reviews, provider_requests, errors


def test_ten_tracks_reviewed_with_keyboard_and_last_review_undone(review_browser):
    page, verdicts, reviews, provider_requests, errors = open_review_page(review_browser)
    choices = [("l", "up"), ("s", "dismiss"), ("d", "down")]
    for track_id in range(1, 11):
        key, verdict = choices[(track_id - 1) % len(choices)]
        page.keyboard.press(key)
        expect(page.locator("#detail-heading h2")).to_have_text(f"Track {track_id + 1}")
        expect(page.locator("#undo")).to_be_visible()
        expect(page.locator("#undo")).to_be_enabled()
        expect(
            page.locator(".track-row .review-actions button[aria-pressed='true']")
        ).to_have_count(0)
        expect(page.locator(".track-row")).to_have_count(12 - track_id)
        expect(page.locator("#toast")).to_be_hidden()
        assert verdicts[track_id] == verdict
    assert len(reviews) == 10
    page.keyboard.press("u")
    expect(page.locator("#undo")).to_be_hidden()
    expect(page.locator(".track-row .review-actions button[aria-pressed='true']")).to_have_count(0)
    expect(page.locator(".track-row")).to_have_count(3)
    assert verdicts[10] is None
    assert reviews[-1] == (10, "clear")
    assert provider_requests == []
    assert errors == []


def swipe(page, start, end):
    page.locator("#detail-heading h2").evaluate(
        """(element, points) => {
            for (const [type, point] of [['touchstart', points[0]], ['touchend', points[1]]]) {
                const event = new Event(type, {bubbles: true});
                Object.defineProperty(event, 'changedTouches', {
                    value: [{clientX: point[0], clientY: point[1]}]
                });
                element.dispatchEvent(event);
            }
        }""",
        [start, end],
    )


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_phone_swipes_review_and_scroll_does_not(review_browser, theme):
    page, verdicts, reviews, _, errors = open_review_page(review_browser, phone=True)
    if theme == "light":
        page.locator("#theme").click()
    expect(page.locator("html")).to_have_attribute("data-theme", theme)
    page.locator(".track-select").first.click()
    expect(page.locator("#inspector")).to_be_visible()
    # Predominantly vertical gestures must remain ordinary scrolling.
    swipe(page, [80, 220], [110, 390])
    assert reviews == []
    swipe(page, [80, 220], [260, 230])
    expect(page.locator("#detail-heading h2")).to_have_text("Track 2")
    expect(page.locator("#undo")).to_be_visible()
    assert verdicts[1] == "up"
    swipe(page, [280, 220], [90, 230])
    expect(page.locator("#detail-heading h2")).to_have_text("Track 3")
    expect(page.locator("#undo")).to_be_visible()
    assert verdicts[2] == "dismiss"
    page.locator("#undo").click()
    expect(page.locator("#undo")).to_be_hidden()
    assert verdicts[2] is None
    page.locator("#close-detail").click()
    expect(page.locator("#inspector")).to_be_hidden()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert errors == []


def test_external_tidal_fallback_opens_link_only_when_requested(review_browser):
    page, _, _, provider_requests, errors = open_review_page(review_browser, phone=True)
    link = page.get_by_role("link", name="Open in Tidal", exact=True)
    expect(link).to_have_attribute("href", "https://tidal.com/browse/track/123")
    expect(link).to_have_attribute("rel", "noopener noreferrer")
    assert provider_requests == []
    assert page.locator("iframe").count() == 0
    with page.expect_popup() as opened:
        link.click()
    popup = opened.value
    expect(popup).to_have_title("Fixture provider")
    assert provider_requests == ["https://tidal.com/browse/track/123"]
    popup.close()
    page.locator(".track-select").nth(1).click()
    expect(page.locator("#player-link")).to_have_text("No listening link yet")
    expect(page.get_by_role("link", name="Open in Tidal", exact=True)).to_have_count(0)
    assert errors == []


def test_phone_inspector_contains_focus_and_restores_row_after_escape(review_browser):
    page, _, _, _, errors = open_review_page(review_browser, phone=True)
    first = page.locator('[data-track-id="1"]')
    first.click()
    expect(page.get_by_role("dialog", name="Selected track", exact=True)).to_be_visible()
    expect(page.locator("#close-detail")).to_be_focused()
    for _ in range(15):
        page.keyboard.press("Tab")
        assert page.evaluate(
            "document.querySelector('#inspector').contains(document.activeElement)"
        )
    page.locator("#detail").get_by_role("button", name="Like Track 1", exact=True).click()
    expect(page.locator("#detail-heading h2")).to_have_text("Track 2")
    expect(page.locator("#undo")).to_be_visible()
    assert page.evaluate("document.querySelector('#inspector').contains(document.activeElement)")
    # Undo stays inside the modal focus boundary after optimistic auto-advance.
    page.locator("#undo").focus()
    page.keyboard.press("Enter")
    expect(page.locator("#undo")).to_be_hidden()
    page.keyboard.press("Tab")
    assert page.evaluate("document.querySelector('#inspector').contains(document.activeElement)")
    page.keyboard.press("Escape")
    expect(page.locator("#inspector")).to_be_hidden()
    expect(first).to_be_focused()
    assert page.locator("[inert]").count() == 0
    assert errors == []


def test_phone_inspector_resize_releases_background_in_connections(review_browser):
    page, _, _, _, errors = open_review_page(review_browser, phone=True)
    page.locator('[data-track-id="1"]').click()
    expect(page.locator("#inspector")).to_have_attribute("aria-modal", "true")
    assert page.locator("[inert]").count() == 4
    page.set_viewport_size({"width": 1440, "height": 1000})
    expect(page.locator("#inspector")).not_to_have_attribute("aria-modal", "true")
    assert page.locator("[inert]").count() == 0
    page.get_by_role("button", name="Taste & settings", exact=True).click()
    page.get_by_role("button", name="Connections", exact=True).click()
    expect(page.get_by_role("button", name="Connection", exact=True)).to_have_count(0)
    expect(page.get_by_role("dialog", name="Connect your library", exact=True)).to_have_count(0)
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator("#inspector")).to_be_hidden()
    assert page.locator("[inert]").count() == 0
    assert errors == []


def test_native_preference_dialog_remains_usable_inside_phone_inspector(review_browser):
    page, _, _, _, errors = open_review_page(review_browser, phone=True, people=True)
    page.locator('[data-track-id="1"]').click()
    page.get_by_role("button", name="Adjust Selector: DJ preference", exact=True).click()
    dialog = page.get_by_role("dialog", name="Selector: DJ preference", exact=True)
    expect(dialog).to_be_visible()
    dialog.get_by_role("combobox").select_option("more")
    expect(dialog).to_have_count(0)
    expect(page.locator("#toast")).to_contain_text("preference saved")
    assert page.evaluate("document.querySelector('#inspector').contains(document.activeElement)")
    page.keyboard.press("Escape")
    expect(page.locator('[data-track-id="1"]')).to_be_focused()
    assert errors == []


def test_failed_reconnection_keeps_phone_inspector_usable(review_browser):
    page, _, _, _, errors = open_review_page(review_browser, phone=True, auth_on_track=2)
    page.locator('[data-track-id="1"]').click()
    page.locator("#detail").get_by_role("button", name="Like Track 1", exact=True).click()
    expect(page.locator("#auth")).to_have_count(0)
    expect(page.locator("#detail-content")).to_contain_text("Allow cookies")
    page.keyboard.press("Tab")
    assert page.evaluate("document.querySelector('#inspector').contains(document.activeElement)")
    page.keyboard.press("Escape")
    expect(page.locator('[data-track-id="2"]')).to_be_focused()
    assert errors == []


@pytest.mark.parametrize("width", [1200, 1440, 1800])
def test_review_controls_leave_date_visible_and_use_same_order(review_browser, width):
    page, _, _, _, errors = open_review_page(review_browser)
    page.set_viewport_size({"width": width, "height": 1000})
    row = page.locator(".track-row").first
    date = row.locator(".last-seen")
    expect(date).to_be_visible()
    before = date.bounding_box()
    row.hover()
    assert date.bounding_box() == before
    buttons = row.locator(".review-actions")
    assert before["x"] + before["width"] <= buttons.bounding_box()["x"]
    assert date.evaluate("node => node.scrollWidth <= node.clientWidth")
    for group in [buttons, page.locator("#detail-actions .review-actions")]:
        assert group.locator("button").evaluate_all("nodes => nodes.map(node => node.title)") == [
            "Dislike",
            "Skip",
            "Like",
        ]
    assert errors == []


def test_changing_and_clearing_review_keeps_selected_track(review_browser):
    page, verdicts, reviews, _, errors = open_review_page(review_browser)
    page.keyboard.press("l")
    expect(page.locator("#detail-heading h2")).to_have_text("Track 2")
    expect(page.locator('[data-track-id="1"]')).to_have_count(0)
    page.get_by_role("button", name="Reviewed", exact=True).click()
    page.locator('[data-track-id="1"]').click()
    controls = page.locator("#detail-actions")
    expect(controls.get_by_role("button", name="Like Track 1", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    controls.get_by_role("button", name="Dislike Track 1", exact=True).click()
    expect(controls.get_by_role("button", name="Dislike Track 1", exact=True)).to_be_enabled()
    expect(page.locator("#detail-heading h2")).to_have_text("Track 1")
    assert verdicts[1] == "down"
    controls.get_by_role("button", name="Dislike Track 1", exact=True).click()
    expect(controls.locator("button[aria-pressed=true]")).to_have_count(0)
    expect(page.locator("#detail-heading h2")).to_have_text("Track 1")
    assert reviews == [(1, "up"), (1, "down"), (1, "clear")]
    assert errors == []
