"""Review-control acceptance with fixture tracks and every browser request intercepted."""

import json
import time
from urllib.parse import urlsplit

from playwright.sync_api import expect
from web_helpers import (
    PreparedDigDouble,
    fulfil_disabled_download_stream,
    fulfil_owner_auth,
    fulfil_web_asset,
)


def open_review_page(browser, *, phone=False, people=False, auth_on_track=None, second_links=None):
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
    if second_links:
        items[1]["links"] = second_links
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
    if phone:
        from test_web_playback import local_audio

        local_audio(page)
        expect(page.locator(".mini-identity")).to_have_count(0)
        page.get_by_role("button", name="Play Track 1", exact=True).click()
        player = page.get_by_role("dialog", name="Now playing", exact=True)
        player.get_by_role("button", name="Pause", exact=True).click()
        page.go_back()
        expect(player).to_be_hidden()
    expect(page.locator("#playing strong")).to_have_text("Track 1")
    return page, verdicts, reviews, provider_requests, errors


def test_reviews_keep_rows_selection_and_player_until_browser_refresh(web_browser):
    page, verdicts, reviews, provider_requests, errors = open_review_page(web_browser)
    width = 1440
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
    expect(buttons).to_be_visible()
    expect(player_buttons).to_be_visible()
    assert before["x"] + before["width"] <= buttons.bounding_box()["x"]
    expect(buttons.locator(".review-dismiss .lucide-hand")).to_have_css("rotate", "24deg")
    expect(page.locator(".column-model-fit, .track-row .model-fit")).to_have_count(0)
    assert row.evaluate("node => node.scrollWidth <= node.clientWidth")
    assert date.evaluate("node => node.scrollWidth <= node.clientWidth")
    for group in [buttons, page.locator("#detail-actions .review-actions")]:
        for button, label in zip(
            group.locator("button").all(), ["Dislike", "Pass", "Like"], strict=True
        ):
            assert button.get_attribute("aria-label").startswith(label + " ")
            if button.is_visible():
                button.hover()
                expect(page.get_by_role("tooltip")).to_have_text(label)
                button.press("Escape")
    page.evaluate("""() => {
        window.originalRows = [...document.querySelectorAll('.track-row')];
        window.originalPlayer = document.querySelector('.audio-player');
        window.originalDetails = document.querySelector('#detail-content').firstChild;
    }""")
    page.set_viewport_size({"width": width, "height": 600})
    main = page.locator("main.library-view")
    for track_id, key, verdict in [(1, "l", "up"), (2, "s", "dismiss"), (3, "d", "down")]:
        target = page.locator(f'[data-track-id="{track_id}"]')
        if track_id == 1:
            target.click()
            # A visible inspector still identifies the review target.
            main.evaluate("el => el.scrollTop = el.scrollHeight")
            expect(target).not_to_be_in_viewport()
        else:
            page.keyboard.press("ArrowDown")
            expect(target).to_be_focused()
            page.keyboard.press("Enter")
        page.keyboard.press(key)
        expect(page.locator("#detail-heading h2")).to_have_text(f"Track {track_id}")
        expect(page.locator(".track-row")).to_have_count(12)
        expect(
            page.locator(f'.track-row:has([data-track-id="{track_id}"]) button[aria-pressed=true]')
        ).to_have_count(1)
        assert verdicts[track_id] == verdict
    expect(player_buttons).to_have_accessible_name("Now playing · Track 1")
    selected = page.locator(".track-row.selected .review-actions")
    expect(selected).to_have_accessible_name("Selected · Track 3")
    expect(selected.locator(".review-dismiss")).to_have_attribute("aria-keyshortcuts", "S")
    assert page.evaluate(
        "window.originalRows.every((row, i) => row === document.querySelectorAll('.track-row')[i])"
    )
    expect(page.locator("#undo, #refresh, #refresh-activity")).to_have_count(0)
    # With the queue pinned, a shortcut must first reveal a hidden selection.
    page.get_by_role("button", name="Play queue", exact=True).click()
    page.get_by_role("button", name="Pin play queue", exact=True).click()
    expect(page.get_by_role("complementary", name="Play queue")).to_be_visible()
    main.evaluate("el => el.scrollTop = el.scrollHeight")
    page.keyboard.down("s")
    page.keyboard.down("s")  # held key must not confirm the review
    page.keyboard.up("s")
    expect(page.get_by_text("Selected track shown. Press again to review.")).to_be_visible()
    expect(page.locator('[data-track-id="3"]')).to_be_focused()
    page.keyboard.press("ArrowUp")
    expect(page.locator('[data-track-id="2"]')).to_be_focused()
    assert page.locator(".track-row.selected").evaluate(
        """row => row.getBoundingClientRect().top >=
            document.querySelector('.list-heading').getBoundingClientRect().bottom - 1"""
    )
    page.get_by_role("tab", name="Reviewed", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(3)
    assert len(reviews) == 3
    assert page.locator(".track-row .review-actions [aria-pressed=true]").evaluate_all(
        "buttons => buttons.length === 3 && buttons.every(b => getComputedStyle(b).opacity === '1')"
    )
    page.get_by_role("tab", name="New", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(9)
    expect(page.locator("#playing strong")).to_have_text("Track 1")
    expect(page.locator(".player .review-up")).to_have_attribute("aria-pressed", "true")
    page.reload()
    expect(page.locator(".track-row")).to_have_count(9)
    assert provider_requests == []
    assert errors == []


def swipe(page, start, end, *, on_move=None, cancel=False, via=None, flick=False):
    """Dispatch real touch input, including the moves used to distinguish scrolling."""
    session = page.context.new_cdp_session(page)
    try:
        # Keep flick speed independent of CDP latency and any layout checks.
        start_time = time.time() - 0.06

        def timestamp(step):
            return {"timestamp": start_time + step * 0.02} if flick else {}

        midpoint = via or tuple((a + b) / 2 for a, b in zip(start, end, strict=True))
        for step, (x, y) in enumerate((start, midpoint, end)):
            session.send(
                "Input.dispatchTouchEvent",
                {
                    "type": "touchStart" if step == 0 else "touchMove",
                    "touchPoints": [{"x": x, "y": y}],
                    **timestamp(step),
                },
            )
            if step and on_move:
                on_move()
        session.send(
            "Input.dispatchTouchEvent",
            {"type": "touchCancel" if cancel else "touchEnd", "touchPoints": [], **timestamp(3)},
        )
    finally:
        session.detach()


def test_phone_reviews_are_explicit_and_can_be_cleared(web_browser):
    page, verdicts, reviews, _, errors = open_review_page(web_browser, phone=True)
    expect(page.locator("#inspector")).to_be_hidden()
    page.locator(".mini-identity").click()
    swipe(page, [80, 220], [260, 230])
    swipe(page, [280, 220], [90, 230])
    assert reviews == []
    action = page.get_by_role("button", name="Pass Track 1", exact=True)
    expect(action.locator(".lucide-hand")).to_be_visible()
    action.click()
    expect(action).to_have_attribute("aria-pressed", "true")
    expect(action).to_have_text("Pass")
    assert verdicts[1] == "dismiss"
    action.click()
    expect(action).to_have_attribute("aria-pressed", "false")
    assert verdicts[1] is None
    page.go_back()
    expect(page.locator("#inspector")).to_be_hidden()
    page.set_viewport_size({"width": 320, "height": 640})
    page.locator(".row-details").nth(1).click()
    sheet = page.get_by_role("main", name="Track details", exact=True)
    expect(sheet.get_by_text("No playback", exact=True)).to_have_count(0)
    expect(sheet.get_by_role("button", name="Play this track", exact=True)).to_have_count(0)
    expect(page.locator(".mini-identity")).to_have_accessible_name("Now playing: Track 1")
    actions = sheet.locator("#sheet-embed .review-actions button")
    labels = ["Dislike", "Pass", "Like"]
    expect(actions).to_have_text(labels)
    page.evaluate("document.fonts.ready")
    measure = "buttons => buttons.map(b => b.getBoundingClientRect().toJSON())"
    before = actions.evaluate_all(measure)
    assert all(b["width"] >= 44 and b["height"] >= 44 for b in before)
    assert max(b["width"] for b in before) - min(b["width"] for b in before) < 1
    assert len({b["top"] for b in before}) == 1
    for label, verdict in [
        ("Dislike", "down"),
        ("Dislike", None),
        ("Pass", "dismiss"),
        ("Pass", None),
        ("Like", "up"),
    ]:
        action = sheet.get_by_role("button", name=f"{label} Track 2", exact=True)
        with page.expect_response("**/api/tracks/2/review"):
            action.tap()
        expect(action).to_have_attribute("aria-pressed", "true" if verdict else "false")
        expect(actions).to_have_text(labels)
        assert verdicts[2] == verdict
        assert actions.evaluate_all(measure) == before
    assert verdicts[1] is None
    expect(page.locator(".mini-identity")).to_have_accessible_name("Now playing: Track 1")
    page.locator("#close-detail").click()
    liked = page.locator('.track-select[data-track-id="2"]')
    expect(liked.get_by_role("img", name="Liked")).to_be_visible()

    # A short pull snaps back. Only releasing past the threshold reloads New.
    pending = []
    page.route("**/api/queue?*", lambda route: pending.append(route))
    indicator = page.locator(".queue-refresh")
    audio = page.locator("audio").element_handle()
    swipe(page, (160, 220), (160, 270))
    expect(indicator).to_be_hidden()
    assert not pending
    page.emulate_media(reduced_motion="no-preference")
    swipe(page, (160, 220), (160, 350))
    expect(indicator).to_have_attribute("data-refreshing", "true")
    expect(indicator.locator("svg")).to_have_css("animation-name", "spin")
    expect(liked).to_be_visible()
    assert len(pending) == 1
    pending.pop().fallback()
    expect(liked).to_have_count(0)
    expect(indicator).to_be_hidden()
    expect(page.locator(".track-select")).to_have_count(11)
    assert verdicts[2] == "up"
    assert audio.evaluate("node => node === document.querySelector('audio')")
    expect(page.locator(".mini-identity")).to_have_accessible_name("Now playing: Track 1")
    assert errors == []


def test_phone_inspector_contains_focus_and_restores_row_after_escape(web_browser):
    preview = {
        "provider": "beatport",
        "label": "Beatport",
        "url": "https://www.beatport.com/track/track/7",
        "playback_mode": "preview",
    }
    page, _, _, provider_requests, errors = open_review_page(
        web_browser, phone=True, second_links=[preview]
    )
    audio = page.locator("audio").element_handle()
    original = audio.evaluate("node => node.src")
    first = page.locator(".mini-identity")
    first.click()
    expect(page.get_by_role("dialog", name="Now playing", exact=True)).to_be_visible()
    expect(page.get_by_role("dialog", name="Now playing", exact=True)).to_be_focused()
    for _ in range(15):
        page.keyboard.press("Tab")
        assert page.evaluate(
            "document.querySelector('#inspector').contains(document.activeElement)"
        )
    # The provider must only see a request when the owner explicitly opens a new tab.
    assert provider_requests == []
    with page.expect_popup() as opened:
        page.get_by_role("link", name="Open in Tidal", exact=True).click()
    popup = opened.value
    expect(popup).to_have_title("Fixture provider")
    assert provider_requests == ["https://tidal.com/browse/track/123"]
    popup.close()
    page.locator("#detail-actions").get_by_role("button", name="Like Track 1", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text("Track 1")
    page.wait_for_function("document.querySelector('#inspector').contains(document.activeElement)")
    page.locator("#detail-actions .review-up").click()
    expect(page.locator("#detail-actions button[aria-pressed=true]")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator("#inspector")).to_be_hidden()
    expect(first).to_be_focused()

    # The chevron opens independent details without interrupting playback.
    row = page.locator(".track-row").nth(1)
    selected = page.locator(".track-row.selected").first
    cover = selected.locator(".row-cover").bounding_box()
    highlight = selected.bounding_box()
    assert cover["x"] - highlight["x"] >= 8
    assert cover["y"] - highlight["y"] >= 8
    assert highlight["y"] - page.locator("main").bounding_box()["y"] >= 8
    assert cover["x"] == row.locator(".row-cover").bounding_box()["x"]
    listen = row.get_by_role("button", name="Play Track 2", exact=True)
    expect(listen).to_have_accessible_description("Preview")
    expect(row).not_to_contain_text("Preview")
    expect(row.locator(".track-play")).to_have_count(0)
    assert row.evaluate("node => node.scrollWidth <= node.clientWidth")
    inspect = row.get_by_role("button", name="Track details: Track 2", exact=True)
    assert min(inspect.bounding_box()[k] for k in ("width", "height")) >= 44
    inspect.click()
    sheet = page.get_by_role("main", name="Track details", exact=True)
    expect(sheet).to_be_visible()
    expect(page.locator("#detail-heading h2")).to_have_text("Track 2")
    expect(page.locator(".mini-identity")).to_have_accessible_name("Now playing: Track 1")
    play = sheet.get_by_role("button", name="Play this track", exact=True)
    expect(play).to_be_enabled()
    expect(play).to_have_accessible_description("Preview")
    expect(sheet.get_by_text("Preview", exact=True)).to_have_count(0)
    bounds = play.bounding_box()
    assert bounds["width"] == bounds["height"] >= 44
    cover = sheet.locator("#detail-heading .playing-art").bounding_box()
    assert bounds["x"] >= cover["x"] + cover["width"]
    assert audio.evaluate("node => node.paused && node.src") == original
    page.emulate_media(reduced_motion="no-preference")
    sheet.evaluate("node => window.detailsPage = node")
    page.locator("#close-detail").click()
    expect(inspect).to_be_focused()
    assert page.evaluate("""() => !window.detailsPage.isConnected &&
        window.detailsPage.querySelector('#detail-heading h2').textContent === 'Track 2'""")
    page.emulate_media(reduced_motion="reduce")
    inspect.tap()
    player = page.get_by_role("dialog", name="Now playing", exact=True)
    viewport = sheet.locator("#sheet-detail [data-slot=scroll-area-viewport]").first
    sheet.locator("#detail-content").evaluate("el => el.style.minHeight = '1400px'")
    expect(sheet.locator(".dock-row .player-backdrop")).to_have_count(0)
    assert viewport.evaluate("""el => {
        el.scrollTop = el.scrollHeight;
        const last = el.querySelector('#detail-content').getBoundingClientRect();
        return last.bottom < document.querySelector('.mobile-mini').getBoundingClientRect().top;
    }""")
    viewport.evaluate("el => el.scrollTop=180")
    content = sheet.locator("#detail-content")
    reading_position = content.bounding_box()["y"]
    top = play.bounding_box()["y"]
    play.tap()
    expect(sheet).to_be_visible()
    expect(player).to_be_hidden()
    expect(page.locator(".mobile-mini")).to_have_count(0)
    pause = sheet.get_by_role("button", name="Pause", exact=True)
    expect(pause).to_be_visible()
    # The new seek bar changes the header height. Preserve the visible content.
    assert abs(content.bounding_box()["y"] - reading_position) <= 1
    assert abs(pause.bounding_box()["y"] - top) <= 8
    pause.tap()
    page.wait_for_function("document.querySelector('audio').paused")
    sheet.get_by_role("button", name="Play", exact=True).tap()
    # A tap in the card padding, outside the artwork, expands the same player.
    sheet.locator(".dock-row").tap(position={"x": 4, "y": 24})
    expect(player.locator("#playing strong")).to_have_text("Track 2")
    page.wait_for_function("!document.querySelector('audio').paused")
    expect(page.locator("audio")).to_have_count(1)
    assert audio.evaluate("node => node === document.querySelector('audio')")
    assert audio.evaluate("node => node.src") != original
    page.go_back()
    expect(sheet).to_be_visible()
    sheet.get_by_role("button", name="Previous track").tap()
    expect(page.locator(".mini-identity")).to_have_accessible_name("Now playing: Track 1")
    expect(sheet.locator("#detail-heading h2")).to_have_text("Track 2")
    expect(play).to_be_visible()
    page.locator("#close-detail").click()

    page.locator(".row-details").first.click()
    expect(sheet).to_be_visible()
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.get_by_role("main")).to_have_count(1)
    expect(page.get_by_role("navigation", name="Library")).to_be_visible()
    for width, height in [(932, 430), (1024, 768), (1440, 1000)]:
        page.set_viewport_size({"width": width, "height": height})
        expect(page.locator("#detail-heading h2")).to_have_text("Track 1")
        assert audio.evaluate("node => node === document.querySelector('audio')")
    page.locator('.track-select[data-track-id="2"]').click()
    expect(page.locator("#detail-heading h2")).to_have_text("Track 2")
    page.set_viewport_size({"width": 390, "height": 844})
    expect(sheet.locator("#detail-heading h2")).to_have_text("Track 2")
    assert audio.evaluate("node => node === document.querySelector('audio')")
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


def test_inspector_profile_back_returns_to_recommendations(web_browser):
    page, _, _, _, errors = open_review_page(web_browser, phone=True, people=True, auth_on_track=2)
    page.locator(".row-details").first.click()
    page.get_by_role("link", name="Selector", exact=True).click()
    expect(page).to_have_url("http://crate.test/?view=people&person=7")
    expect(page.locator(".person-profile h1")).to_have_text("Selector")
    expect(page.locator("#sheet-detail")).to_have_count(0)
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.locator("#playing strong")).to_have_text("Track 1")
    page.get_by_role("button", name="Back", exact=True).click()
    expect(page).to_have_url("http://crate.test/?view=queue")
    expect(page.get_by_role("link", name="Selector", exact=True)).to_be_visible()
    page.go_forward()
    expect(page.locator(".person-profile h1")).to_have_text("Selector")
    page.reload()
    expect(page.locator(".person-profile h1")).to_have_text("Selector")
    page.get_by_role("button", name="Back", exact=True).click()
    expect(page).to_have_url("http://crate.test/?view=queue")
    expect(page.locator("#detail-heading h2")).to_have_text("Track 1")
    expect(page.get_by_role("link", name="Selector", exact=True)).to_be_visible()
    # The next track request expires the owner session, including the phone inspector.
    page.locator("#close-detail").click()
    # Arrow keys navigate the list only once the details page has closed.
    expect(page.locator('[data-track-id="1"]')).to_be_focused()
    page.keyboard.press("ArrowDown")
    expect(page.get_by_role("heading", name="Sign in", exact=True)).to_be_visible()
    expect(page.locator("#inspector")).to_have_count(0)
    expect(page.locator(".track-row")).to_have_count(0)
    assert page.locator("[inert]").count() == 0
    page.get_by_label("Username", exact=True).focus()
    expect(page.get_by_label("Username", exact=True)).to_be_focused()
    assert errors == []
