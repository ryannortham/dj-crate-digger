"""Review-control acceptance with fixture tracks and every browser request intercepted."""

import json
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect
from web_helpers import (
    PreparedDigDouble,
    fulfil_disabled_download_stream,
    fulfil_owner_auth,
    fulfil_web_asset,
)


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
            "model_fit": {1: 0.876, 2: 0.0, 3: 1.0}.get(index),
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
    authenticated = True

    def route(request):
        nonlocal authenticated
        if not authenticated and urlsplit(request.request.url).path == "/api/auth/state":
            request.fulfill(
                json={"configured": True, "authenticated": False, "csrf": "fixture-csrf"}
            )
            return
        if fulfil_owner_auth(request):
            return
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
        if path == "/api/downloads/events":
            fulfil_disabled_download_stream(request)
        elif path == "/api/queue":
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
        elif path == "/api/assessments":
            request.fulfill(json={})
        elif path == "/api/status":
            request.fulfill(json={"next_steps": []})
        elif path == "/api/genres" and request.request.method == "GET":
            request.fulfill(json={"buckets": []})
        elif path == "/api/artwork":
            request.fulfill(json={"items": [], "people": []})
        elif path == "/api/runs" and request.request.method == "POST":
            request.fulfill(json={"id": 0, "kind": "artwork-enrich", "status": "done"})
        elif path in {"/api/settings", "/api/integrations", "/api/runs"}:
            request.fulfill(json={} if path == "/api/settings" else [])
        elif path == "/api/collection-hosts":
            request.fulfill(json={"hosts": [], "local_collections": [], "installers": []})
        elif path == "/api/prefs":
            request.fulfill(json=[])
        elif path == "/api/people/7":
            request.fulfill(
                json={
                    "person_id": 7,
                    "name": "Selector",
                    "role": "dj",
                    "affinities": {
                        "person_id": 7,
                        "name": "Selector",
                        "roles": {
                            role: {"value": 0.0, "automatic": 0.0, "adjustment": 0.0}
                            for role in ("producer", "selector")
                        },
                    },
                    "collection": {"items": [], "total": 0},
                    "recommendations": {"items": [], "total": 0},
                    "tracklists": {"items": [], "total": 0},
                }
            )
        elif path.startswith("/api/tracks/"):
            track_id = int(path.split("/")[3])
            if path.endswith("/review"):
                body = json.loads(request.request.post_data)
                reviews.append((track_id, body["verdict"]))
                verdicts[track_id] = None if body["verdict"] == "clear" else body["verdict"]
                request.fulfill(json={"track_id": track_id, "verdict": body["verdict"]})
            elif track_id == auth_on_track:
                authenticated = False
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
                                    "curator_people": [{"person_id": 7, "name": "Selector"}],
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
            fulfil_web_asset(request)

    context.route("**/*", route)
    page = context.new_page()
    PreparedDigDouble(page)
    page.set_default_timeout(5000)
    page.emulate_media(reduced_motion="reduce")
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto("http://crate.test/?view=queue#token=fixture-only")
    expect(page.locator("#playing strong")).to_have_text("Track 1")
    return page, verdicts, reviews, provider_requests, errors


def test_reviews_keep_rows_selection_and_player_until_browser_refresh(web_browser):
    page, verdicts, reviews, provider_requests, errors = open_review_page(web_browser)
    page.evaluate("""() => {
        window.originalRows = [...document.querySelectorAll('.track-row')];
        window.originalPlayer = document.querySelector('.audio-player');
        window.originalDetails = document.querySelector('#detail-content').firstChild;
    }""")
    for track_id, key, verdict in [(1, "l", "up"), (2, "s", "dismiss"), (3, "d", "down")]:
        page.locator(f'[data-track-id="{track_id}"]').click()
        page.keyboard.press(key)
        expect(page.locator("#detail-heading h2")).to_have_text(f"Track {track_id}")
        expect(page.locator(".track-row")).to_have_count(12)
        expect(
            page.locator(f'.track-row:has([data-track-id="{track_id}"]) button[aria-pressed=true]')
        ).to_have_count(1)
        assert verdicts[track_id] == verdict
    assert page.evaluate(
        "window.originalRows.every((row, i) => row === document.querySelectorAll('.track-row')[i])"
    )
    assert len(reviews) == 3
    expect(page.locator("#undo, #refresh, #refresh-activity")).to_have_count(0)
    page.get_by_role("tab", name="Reviewed", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(3)
    page.get_by_role("tab", name="Current", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(9)
    expect(page.locator("#playing strong")).to_have_text("Track 1")
    expect(page.locator(".player .review-up")).to_have_attribute("aria-pressed", "true")
    page.reload()
    expect(page.locator(".track-row")).to_have_count(9)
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


def test_phone_swipes_review_and_scroll_does_not(web_browser):
    page, verdicts, reviews, _, errors = open_review_page(web_browser, phone=True)
    page.locator(".track-select").first.click()
    expect(page.locator("#inspector")).to_be_visible()
    # Predominantly vertical gestures must remain ordinary scrolling.
    swipe(page, [80, 220], [110, 390])
    assert reviews == []
    swipe(page, [80, 220], [260, 230])
    expect(page.locator("#detail-heading h2")).to_have_text("Track 1")
    assert verdicts[1] == "up"
    page.keyboard.press("ArrowDown")
    swipe(page, [280, 220], [90, 230])
    expect(page.locator("#detail-heading h2")).to_have_text("Track 2")
    assert verdicts[2] == "dismiss"
    expect(page.locator("#detail-actions .review-dismiss")).to_be_enabled()
    page.keyboard.press("s")
    expect(page.locator("#detail-actions .review-up")).to_have_attribute("aria-pressed", "true")
    expect(
        page.locator('.track-row:has([data-track-id="2"]) button[aria-pressed=true]')
    ).to_have_count(0)
    assert verdicts[2] is None
    page.locator("#close-detail").click()
    expect(page.locator("#inspector")).to_be_hidden()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert errors == []


def test_external_tidal_fallback_opens_link_only_when_requested(web_browser):
    page, _, _, provider_requests, errors = open_review_page(web_browser, phone=True)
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
    expect(page.locator("#detail-heading h2")).to_have_text("Track 2")
    expect(page.locator("#playing strong")).to_have_text("Track 1")
    expect(page.get_by_role("link", name="Open in Tidal", exact=True)).to_have_attribute(
        "href", "https://tidal.com/browse/track/123"
    )
    assert errors == []


def test_phone_inspector_contains_focus_and_restores_row_after_escape(web_browser):
    page, _, _, _, errors = open_review_page(web_browser, phone=True)
    first = page.locator('[data-track-id="1"]')
    first.click()
    expect(page.get_by_role("dialog", name="Now playing", exact=True)).to_be_visible()
    expect(page.locator("#close-detail")).to_be_focused()
    for _ in range(15):
        page.keyboard.press("Tab")
        assert page.evaluate(
            "document.querySelector('#inspector').contains(document.activeElement)"
        )
    page.locator("#detail-actions").get_by_role("button", name="Like Track 1", exact=True).click()
    expect(page.locator("#detail-heading h2")).to_have_text("Track 1")
    page.wait_for_function("document.querySelector('#inspector').contains(document.activeElement)")
    page.locator("#detail-actions .review-up").click()
    expect(page.locator("#detail-actions button[aria-pressed=true]")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator("#inspector")).to_be_hidden()
    expect(first).to_be_focused()
    assert page.locator("[inert]").count() == 0
    assert errors == []


def test_phone_inspector_resize_releases_background_in_connections(web_browser):
    page, _, _, _, errors = open_review_page(web_browser, phone=True)
    page.locator('[data-track-id="1"]').click()
    expect(page.locator("#inspector")).to_have_attribute("aria-modal", "true")
    assert page.locator("[data-aria-hidden=true]").count() > 0
    page.set_viewport_size({"width": 1440, "height": 1000})
    expect(page.locator("#inspector")).not_to_have_attribute("aria-modal", "true")
    assert page.locator("[inert]").count() == 0
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Connections", exact=True).click()
    expect(page.get_by_role("button", name="Connection", exact=True)).to_have_count(0)
    expect(page.get_by_role("dialog", name="Connect your library", exact=True)).to_have_count(0)
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator("#inspector")).to_be_hidden()
    assert page.locator("[inert]").count() == 0
    assert errors == []


@pytest.mark.parametrize("phone", [False, True])
def test_inspector_profile_back_returns_to_recommendations(web_browser, phone):
    page, _, _, _, errors = open_review_page(web_browser, phone=phone, people=True)
    page.locator('[data-track-id="1"]').click()
    page.get_by_role("link", name="Selector", exact=True).click()
    expect(page).to_have_url("http://crate.test/?view=people&person=7")
    expect(page.locator(".person-profile h1")).to_have_text("Selector")
    expect(page.locator("#sheet-detail")).to_have_count(0)
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.locator("#playing strong")).to_have_text("Track 1")
    page.get_by_role("button", name="Back", exact=True).click()
    expect(page).to_have_url("http://crate.test/?view=queue")
    page.go_forward()
    expect(page.locator(".person-profile h1")).to_have_text("Selector")
    page.reload()
    expect(page.locator(".person-profile h1")).to_have_text("Selector")
    page.get_by_role("button", name="Back", exact=True).click()
    expect(page).to_have_url("http://crate.test/?view=queue")
    page.locator('[data-track-id="1"]').click()
    expect(page.locator("#detail-heading h2")).to_have_text("Track 1")
    expect(page.get_by_role("link", name="Selector", exact=True)).to_be_visible()
    assert errors == []


def test_expired_owner_session_hides_phone_inspector_and_offers_login(web_browser):
    page, _, _, _, errors = open_review_page(web_browser, phone=True, auth_on_track=2)
    page.locator('[data-track-id="1"]').click()
    page.keyboard.press("ArrowDown")
    expect(page.get_by_role("heading", name="Sign in", exact=True)).to_be_visible()
    expect(page.locator("#inspector")).to_have_count(0)
    expect(page.locator(".track-row")).to_have_count(0)
    assert page.locator("[inert]").count() == 0
    page.get_by_label("Username", exact=True).focus()
    expect(page.get_by_label("Username", exact=True)).to_be_focused()
    assert errors == []


@pytest.mark.parametrize("width", [1200, 1440, 1800])
def test_review_controls_leave_date_visible_and_use_same_order(web_browser, width):
    page, _, _, _, errors = open_review_page(web_browser)
    page.add_style_tag(content="main::-webkit-scrollbar { width: 19px; }")
    page.set_viewport_size({"width": width, "height": 1000})
    # Let ResizeObserver apply the viewport change before measuring hover movement.
    page.evaluate(
        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
    )
    row = page.locator(".track-row").first
    date = row.locator(".last-seen")
    if date.is_visible():
        date.hover(trial=True)
    before = date.bounding_box()
    row.hover()
    assert date.bounding_box() == before
    buttons = row.locator(".review-actions")
    player_buttons = page.locator(".player .review-actions")
    if buttons.is_visible():
        assert abs(buttons.bounding_box()["x"] - player_buttons.bounding_box()["x"]) < 1
        assert before["x"] + before["width"] <= buttons.bounding_box()["x"]
    else:
        expect(player_buttons).to_be_visible()
    expect(page.locator(".column-model-fit, .track-row .model-fit")).to_have_count(0)
    assert row.evaluate("node => node.scrollWidth <= node.clientWidth")
    assert date.evaluate("node => node.scrollWidth <= node.clientWidth")
    for group in [buttons, page.locator("#detail-actions .review-actions")]:
        for button, label in zip(
            group.locator("button").all(), ["Dislike", "Skip", "Like"], strict=True
        ):
            assert button.get_attribute("aria-label").startswith(label + " ")
            if width == 1440 and button.is_visible():
                button.hover()
                expect(page.get_by_role("tooltip")).to_have_text(label)
                button.press("Escape")
    assert errors == []


def test_changing_and_clearing_review_keeps_selected_track(web_browser):
    page, verdicts, reviews, _, errors = open_review_page(web_browser)
    page.keyboard.press("l")
    expect(page.locator("#detail-heading h2")).to_have_text("Track 1")
    expect(page.locator('[data-track-id="1"]')).to_have_count(1)
    page.get_by_role("tab", name="Reviewed", exact=True).click()
    expect(page.locator(".column-model-fit, .track-row .model-fit")).to_have_count(0)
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
    expect(page.locator(".track-row > .verdict, .review-status")).to_have_count(0)
    assert page.locator(".review-actions").all_text_contents() == [""] * 2
