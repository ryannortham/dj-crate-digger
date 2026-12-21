"""Browser regressions with every request fulfilled locally; no live API or sync."""

import json
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect
from web_helpers import (
    PreparedDigDouble,
    check_phone_brand,
    fulfil_disabled_download_stream,
    fulfil_owner_auth,
    fulfil_web_asset,
)


def mock_routes(
    page,
    *,
    queue=None,
    run_status="done",
    review_error=False,
    run_events=None,
    integrations=None,
):
    item = {"track_id": 1, "artist": "Producer", "title": "Discovery", "facts": {}, "links": []}
    saved = {"verdict": None}
    calls = []
    run_state = {"kind": "sync"}

    def route(request):
        if fulfil_owner_auth(request):
            return
        if request.request.url.startswith("https://embed.tidal.com/"):
            request.fulfill(body="<button>Play</button>", content_type="text/html")
            return
        if request.request.url.startswith(
            (
                "https://resources.tidal.com/",
                "https://geo-media.beatport.com/",
                "https://i1.sndcdn.com/",
                "https://i2.sndcdn.com/",
            )
        ):
            request.abort()
            return
        path = request.request.url.split("crate.test", 1)[-1].split("?", 1)[0]
        calls.append((request.request.method, path))
        status = 200
        if path.startswith("/api/"):
            if path == "/api/downloads/events":
                fulfil_disabled_download_stream(request)
                return
            elif path == "/api/queue":
                body = {
                    "items": [] if saved["verdict"] not in (None, "clear") else [item],
                    "notes": [],
                    **(queue or {}),
                }
            elif path == "/api/assessments":
                body = (queue or {}).get("assessment", {})
            elif path == "/api/status":
                body = {"next_steps": []}
            elif path == "/api/genres":
                body = {"buckets": []}
            elif path in {"/api/people/history", "/api/tracks/reviewed"}:
                body = {"items": [], "total": 0}
            elif path == "/api/people":
                body = {"items": [], "total": 0, "filter_options": {"artists": [], "genres": []}}
            elif path == "/api/people/search":
                body = {"items": [], "errors": []}
            elif path.startswith("/api/affinities/"):
                body = {
                    "person_id": int(path.rsplit("/", 1)[-1]),
                    "name": "Fixture",
                    "roles": {
                        role: {"value": 0.0, "automatic": 0.0, "adjustment": 0.0}
                        for role in ("producer", "selector")
                    },
                }
            elif path == "/api/artwork":
                body = {"items": [], "people": []}
            elif path == "/api/settings" and request.request.method == "GET":
                body = {
                    "freshness_weight": 1,
                    "freshness_half_life_days": 90,
                    "search_target_exploration_share": 0.2,
                }
            elif path == "/api/tracks/1/review":
                saved["verdict"] = json.loads(request.request.post_data)["verdict"]
                status = 500 if review_error else 200
                body = {}
            elif path == "/api/tracks/1":
                body = {**item, "review": saved["verdict"], "appearances": []}
            elif path == "/api/integrations":
                body = integrations or []
            elif path == "/api/collection-hosts":
                body = {"hosts": [], "installers": [], "local_collections": []}
            elif path == "/api/runs" and request.request.method == "GET":
                body = [{"id": 1, "kind": run_state["kind"], "status": run_status}]
            elif path == "/api/runs":
                kind = json.loads(request.request.post_data)["kind"]
                if kind in {"artwork-enrich", "genres-enrich"}:
                    request.fulfill(json={"id": 0, "kind": kind, "status": "done"})
                    return
                run_state["kind"] = json.loads(request.request.post_data)["kind"]
                body = {"id": 1, "kind": run_state["kind"], "status": "running"}
            elif path == "/api/tracklists/fetch":
                body = {
                    "sources": {
                        "test": {
                            "stop_after": 1,
                            "selection": {"method": "deterministic"},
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
                    "result": {"queue": {"total": 1, "items": [item]}}
                    if run_status == "done"
                    else {},
                    "error": None,
                }
            elif path.startswith("/api/runs/") and path.endswith("/events"):
                status, body = 503, {"detail": "SSE unavailable in mock"}
            else:
                raise AssertionError(f"Unexpected API request: {path}")
            request.fulfill(status=status, json=body)
            return
        fulfil_web_asset(request)

    page.route("**/*", route)
    PreparedDigDouble(page, record=lambda method, path, body: calls.append((method, path)))
    return calls


def open_app(page, *, queue=None, **options):
    calls = mock_routes(page, queue=queue, **options)
    url = "http://crate.test/?view=queue#token=fixture-only"
    with page.expect_response(lambda response: urlsplit(response.url).path == "/api/queue"):
        page.goto(url)
    items = (queue or {}).get("items", [{"title": "Discovery"}])
    if items:
        title = (
            ".track-select .track-title strong"
            if page.viewport_size["width"] <= 850
            else "#playing strong"
        )
        expect(page.locator(title).first).to_have_text(items[0]["title"])
    return calls


def test_related_tracks_use_song_cards_and_the_shared_player(web_browser):
    width = 390
    from test_web_playback import local_audio

    page = web_browser.new_page(
        viewport={"width": width, "height": 1000}, has_touch=True, reduced_motion="reduce"
    )
    mock_routes(page)
    # Start with a single history entry, like a fresh Android installation.
    # Drive the real CloseWatcher without sending Escape to Radix first.
    page.add_init_script("""{
        const match = window.matchMedia.bind(window);
        window.matchMedia = query => match(query.replace("(display-mode: standalone)", "all"));
        window.CloseWatcher = class extends CloseWatcher {
            constructor() { super(); window.androidBack = () => this.requestClose(); }
        };
    }""")
    related = {
        "track_id": 2,
        "artist": "AC - DC, Friend",
        "title": "Record - Extended Mix",
        "owned": True,
        "links": [
            {
                "provider": "tidal",
                "url": "https://tidal.com/track/2",
                "artwork_url": "https://resources.tidal.com/images/related/320x320.jpg",
            }
        ],
    }
    following = {
        **related,
        "track_id": 3,
        "title": "Another comparison",
        "artist": "Long artist " + "VeryLongUnbrokenName" * 5,
    }
    page.route(
        "**/api/tracks/1",
        lambda route: route.fulfill(
            json={
                "track_id": 1,
                "artist": "Producer",
                "title": "Discovery",
                "related_tracks": [related, following],
                "facts": {},
                "appearances": [],
            }
        ),
    )
    page.route(
        "**/api/tracks/2",
        lambda route: route.fulfill(
            json={
                **{key: value for key, value in related.items() if key != "links"},
                "facts": {"links": related["links"]},
            }
        ),
    )
    page.route(
        "**/api/tracks/3",
        lambda route: route.fulfill(
            json={
                **{key: value for key, value in following.items() if key != "links"},
                "facts": {"links": following["links"]},
            }
        ),
    )
    audio_calls = local_audio(page)
    page.route(
        "https://resources.tidal.com/**",
        lambda route: route.fulfill(
            body='<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32"><rect width="32" height="32" fill="purple"/></svg>',
            content_type="image/svg+xml",
        ),
    )
    page.evaluate("location.replace('http://crate.test/?view=queue')")
    expect(page.locator(".row-details")).to_be_visible()
    prompt = page.get_by_role("dialog", name="Exit Crate Digger?")
    page.evaluate("androidBack()")
    no = prompt.get_by_role("button", name="No", exact=True)
    expect(prompt.get_by_role("heading")).to_be_focused()
    expect(prompt).to_have_css("border-width", "0px")
    buttons = prompt.get_by_role("button")
    expect(buttons).to_have_text(["No", "Yes"])
    assert buttons.evaluate_all("""([no, yes]) => {
        const a = no.getBoundingClientRect(), b = yes.getBoundingClientRect();
        const left = getComputedStyle(no), right = getComputedStyle(yes);
        return a.top === b.top && a.right < b.left && a.width === b.width &&
            a.height === b.height && a.height >= 44 &&
            left.borderWidth === "0px" && left.boxShadow === "none" &&
            ["backgroundColor", "color", "fontWeight", "borderWidth", "borderRadius", "boxShadow"]
                .every(key => left[key] === right[key]);
    }""")
    no.tap()
    expect(prompt).to_be_hidden()
    page.locator(".row-details").click()
    hint = page.get_by_role("button", name="About related tracks")
    hint.tap()
    explanation = page.get_by_text("Tracks in your collection that also appear in these sets.")
    expect(explanation).to_be_visible()
    page.keyboard.press("Escape")
    expect(explanation).to_be_hidden()
    expect(page.get_by_role("button", name="Related tracks · 2", exact=True)).to_have_attribute(
        "aria-expanded", "true"
    )
    card = page.locator(".related-track").first
    expect(card.locator(".track-title strong")).to_have_text(related["title"])
    expect(card.locator(".track-title > span")).to_have_text(related["artist"])
    expect(card.locator("img")).to_have_attribute("src", related["links"][0]["artwork_url"])
    expect(card.locator(".review-actions")).to_have_count(0)
    assert card.evaluate("node => node.scrollWidth <= node.clientWidth")
    assert card.bounding_box()["height"] <= 60
    long_artist = page.locator(".related-track").nth(1).locator(".track-title > span")
    expect(long_artist).to_have_text(following["artist"])
    assert long_artist.evaluate("""el => el.scrollWidth <= el.clientWidth
        && el.clientHeight > parseFloat(getComputedStyle(el).lineHeight)""")
    card.get_by_role("button", name=f"Play {related['title']}", exact=True).click()
    player = page.get_by_role("dialog", name="Now playing", exact=True)
    expect(player.locator("#playing strong")).to_have_text(related["title"])
    page.wait_for_function("""() => {
        const audio = document.querySelector('audio');
        return audio.getAttribute('src') === '/api/tracks/2/playback'
            && !audio.paused && audio.currentTime > 0.2;
    }""")
    expect(page.locator(".audio-player")).not_to_contain_text("No listening link yet")
    page.evaluate("androidBack()")
    expect(page.locator("#detail-heading h2")).to_have_text("Discovery")
    expect(card.locator(".track-meter")).to_be_visible()
    assert card.locator(".track-meter").bounding_box() == card.locator(".row-cover").bounding_box()
    card.evaluate("node => window.relatedCard = node")
    page.locator(".mobile-mini").get_by_role("button", name="Pause", exact=True).click()
    page.wait_for_function("document.querySelector('audio').paused")
    assert page.evaluate("window.relatedCard === document.querySelector('.related-track')")
    card.get_by_role("button", name=f"Play {related['title']}", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    expect(page.locator('.track-row.selected [data-track-id="1"]')).to_have_count(1)
    expect(player).to_be_visible()
    page.locator("#compact-playback").get_by_role("button", name="Next track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text(following["title"])
    page.wait_for_function("""() => {
        const audio = document.querySelector('audio');
        return (audio.getAttribute('src') === '/api/tracks/3/playback' ||
            audio.src.startsWith('blob:')) && !audio.paused && audio.currentTime > 0.2;
    }""")
    expect(page.locator('.track-row.selected [data-track-id="1"]')).to_have_count(1)
    expect(page.locator("audio")).to_have_count(1)
    assert audio_calls.count("POST") == 2
    page.evaluate("androidBack()")
    expect(page.get_by_role("main", name="Track details", exact=True)).to_be_visible()
    expect(page.locator("#playing strong")).to_have_text(following["title"])
    expect(page.locator("#detail-heading h2")).to_have_text("Discovery")
    page.evaluate("androidBack()")
    expect(page.locator("#tracks")).to_be_visible()
    page.evaluate("androidBack()")
    expect(prompt).to_be_visible()
    assert page.evaluate("history.length === 1 && !document.querySelector('audio').paused")
    # Closing the window can tear down Playwright's connection mid-tap.
    # Schedule the click in the page and wait for the actual close event.
    yes = prompt.get_by_role("button", name="Yes", exact=True)
    expect(yes).to_be_enabled()
    with page.expect_event("close"):
        yes.evaluate("button => requestAnimationFrame(() => button.click())")


def test_review_saved_before_server_error_is_reconciled(browser_page):
    calls = open_app(
        browser_page,
        review_error=True,
        queue={
            "assessment": {"ready": 1504, "withheld": 1, "judge_enabled": True},
            "notes": ["assessment unavailable", "artwork lookup failed"],
            "spend": {"errors": 1, "unavailable": True},
        },
    )
    expect(browser_page.locator("#notice, #error")).not_to_be_visible()
    expect(browser_page.get_by_role("button", name="Retry missing assessments")).to_have_count(0)
    expect(browser_page.get_by_text("awaiting assessment", exact=False)).to_have_count(0)
    browser_page.locator("#detail-actions").get_by_role(
        "button", name="Like Discovery", exact=True
    ).click()
    expect(browser_page.locator("#detail-actions .review-up")).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(browser_page.locator(".track-row")).to_have_count(1)
    expect(browser_page.locator("#toast")).to_be_hidden()
    assert calls.count(("POST", "/api/tracks/1/review")) == 1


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
    expect(page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    page.clock.fast_forward(1300)
    summary = page.get_by_role("button", name="Recent progress", exact=True)
    expect(summary).to_have_text("Recent progress")
    summary.click()
    expect(summary).to_have_attribute("aria-expanded", "true")
    summary.focus()
    expect(page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    page.clock.fast_forward(1300)
    expect(summary).to_be_focused()
    expect(summary).to_have_attribute("aria-expanded", "true")
    expect(page.locator("#run").get_by_role("button", name="Dismiss", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator("main #run")).to_have_count(0)
    expect(page.locator("#inspector #detail-heading")).to_be_visible()
    expect(page.locator("#inspector #run")).to_have_count(0)


def test_set_column_keeps_uniform_row_height_and_aligns_overflow(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1900, "height": 1000})
    names = ["Head Trip", "Club Night", "Radio Show"]
    item = {"title": "Discovery", "artist": "Producer"}
    open_app(
        page,
        queue={
            "items": [
                {**item, "track_id": 1, "facts": {"latest_sets": names, "sets": 5}},
                {**item, "track_id": 2, "facts": {"latest_set": "Head Trip", "sets": 2}},
                {**item, "track_id": 3, "facts": {"sets": 1}},
            ]
        },
    )
    expect(page.locator(".latest-set")).to_have_count(3)
    assert page.locator(".track-row").evaluate_all(
        "rows => rows.map(row => row.getBoundingClientRect().height)"
    ) == [68, 68, 68]
    cell = page.locator(".latest-set").first
    expect(cell).to_be_visible()
    expect(cell.locator(".set-count")).to_have_text("+2")
    assert (
        cell.locator(".set-count").bounding_box()["y"]
        == cell.locator(".set-name").last.bounding_box()["y"]
    )


def test_played_by_portraits_are_readable_named_profile_links(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1900, "height": 1000})
    open_app(
        page,
        queue={
            "items": [
                {
                    "track_id": 1,
                    "title": "Discovery",
                    "artist": "Producer",
                    "links": [],
                    "facts": {
                        "dj_people": [
                            {"person_id": 7, "name": "Example DJ", "artwork": []},
                            {"person_id": 8, "name": "Second DJ", "artwork": []},
                            {"person_id": 9, "name": "Third DJ", "artwork": []},
                            {"person_id": 10, "name": "Fourth DJ", "artwork": []},
                            {"person_id": 11, "name": "Fifth DJ", "artwork": []},
                            {"person_id": 12, "name": "Sixth DJ", "artwork": []},
                            {"person_id": 13, "name": "Seventh DJ", "artwork": []},
                        ]
                    },
                }
            ]
        },
    )
    link = page.get_by_role("link", name="Open Example DJ profile")
    expect(link).to_be_visible()
    link.hover()
    expect(page.get_by_role("tooltip")).to_have_text("Example DJ")
    link.press("Escape")
    expect(page.get_by_role("tooltip")).to_have_count(0)
    expect(link).to_have_attribute("href", "?view=people&person=7")
    assert page.locator(".row-cover").bounding_box()["width"] == 48
    assert link.locator(".portrait").bounding_box()["width"] == 40
    portrait = link.locator(".portrait").bounding_box()
    initials = link.locator(".portrait > span").bounding_box()
    assert initials == portrait
    expect(page.locator(".dj-profile")).to_have_count(5)
    expect(page.locator(".portrait-count")).to_have_text("+2")
    page.locator(".portrait-count").focus()
    expect(page.get_by_role("tooltip")).to_have_text("Sixth DJ, Seventh DJ")
    count = page.locator(".portrait-count").bounding_box()
    facts = page.locator(".track-facts").bounding_box()
    assert count["x"] + count["width"] <= facts["x"] + facts["width"] - 12

    heading = page.locator(".column-djs")
    assert heading.evaluate("(el) => getComputedStyle(el).whiteSpace") == "nowrap"
    assert heading.bounding_box()["width"] >= 140
    assert link.evaluate("(el) => !el.closest('button')")
    page.route("**/api/people?*", lambda route: route.fulfill(json={"items": [], "total": 0}))
    page.route("**/api/prefs", lambda route: route.fulfill(json=[]))
    role = "dj"
    requests = []

    def profile(route):
        query = parse_qs(urlsplit(route.request.url).query)
        requests.append(query)
        offset = int(query.get("offset", ["0"])[0])
        if query.get("role", [role])[0] != role:
            route.fulfill(status=404, json={"detail": "No person in this role"})
            return
        route.fulfill(
            json={
                "person_id": 7,
                "name": "Example DJ",
                "role": role,
                "collection": {"items": [], "total": 0},
                "recommendations": {"items": [], "total": 0},
                "tracklists": {
                    "items": [
                        {"kind": "set", "title": f"Set {i}", "url": f"https://test/{i}"}
                        for i in range(offset, min(offset + 20, 21))
                    ],
                    "total": 21,
                },
            }
        )

    page.route("**/api/people/7?*", profile)
    # Keep the Sets panel in preview mode with the compact navigation rail.
    page.set_viewport_size({"width": 1120, "height": 720})
    link.click()
    expect(page).to_have_url("http://crate.test/?view=people&person=7")
    expect(page.locator(".person-profile h1")).to_have_text("Example DJ")
    assert "role" not in requests[0]
    rows = page.locator(".profile-section-tracklists .sets-scroll")
    expect(rows.locator(".set-list li")).to_have_count(3)
    rows.get_by_role("button", name="Show all 21").click()
    expect(rows.get_by_role("link", name="Set 19", exact=True)).to_be_visible()
    rows.evaluate("e => e.scrollTop = e.scrollHeight")
    expect(rows.get_by_role("link", name="Set 20", exact=True)).to_be_visible()
    assert any(query.get("role") == [role] and query.get("offset") == ["20"] for query in requests)


def test_recommendations_load_on_scroll_and_retry_without_losing_tracks(
    browser_page,
):
    width = 390
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    items = [
        {"track_id": i, "title": f"Track {i}", "artist": "Producer", "facts": {}, "links": []}
        for i in range(1, 121)
    ]
    requests = []
    failures = []

    def queue(route):
        offset = int(parse_qs(urlsplit(route.request.url).query)["offset"][0])
        requests.append(offset)
        if offset == 50 and not failures:
            failures.append(offset)
            route.fulfill(status=503, json={"detail": "Temporarily unavailable"})
        else:
            route.fulfill(json={"items": items[offset : offset + 50], "total": len(items)})

    page.route("**/api/queue?*", queue)
    page.reload()
    expect(page.locator(".track-row")).to_have_count(50)
    expect(page.get_by_role("button", name="Load more", exact=True)).to_have_count(0)
    assert requests == [0]
    page.locator("main").evaluate("element => element.scrollTop = element.scrollHeight")
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
        "Request failed."
    )
    expect(page.locator(".track-row")).to_have_count(50)
    paused_requests = requests.copy()
    page.wait_for_timeout(250)
    assert requests == paused_requests
    page.locator('[data-slot="toast"][data-type="error"] [data-slot="toast-action"]').click()
    expect(page.locator(".track-row")).to_have_count(100)
    assert page.locator("main").evaluate("element => element.scrollTop") > 0
    expect(page.locator(".track-row.selected")).to_contain_text("Track 1")
    expect(page.locator(".mini-identity")).to_have_count(0)
    page.locator("main").evaluate("element => element.scrollTop = element.scrollHeight")
    expect(page.locator(".track-row")).to_have_count(120)
    assert page.locator(".track-select").evaluate_all(
        "nodes => nodes.map(node => Number(node.dataset.trackId))"
    ) == list(range(1, 121))
    finished_requests = requests.copy()
    page.locator("main").evaluate("element => element.scrollTop = element.scrollHeight")
    page.wait_for_timeout(250)
    assert requests == finished_requests


def test_crash_reloads_into_short_queue_and_stops_at_empty_page(browser_page):
    page = browser_page
    mock_routes(page)
    page.set_viewport_size({"width": 390, "height": 900})
    # A malformed item fails in the workspace hook, outside section boundaries.
    page.route("**/api/queue?*", lambda route: route.fulfill(json={"items": [None]}))
    page.goto("http://crate.test/?view=queue")
    recovery = page.get_by_role("region", name="Error recovery")
    check_phone_brand(page, interactive=False)
    expect(recovery.locator("pre")).not_to_be_visible()
    recovery.get_by_text("Technical details", exact=True).click()
    expect(recovery.locator("pre")).to_contain_text("Component trace")
    for width in (390, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        bounds = recovery.bounding_box()
        assert bounds["x"] >= 24 and bounds["x"] + bounds["width"] <= width - 24
        assert page.locator("body").evaluate("el => el.scrollWidth") <= width
    page.unroute("**/api/queue?*")
    first = {"track_id": 1, "title": "Discovery", "artist": "Producer", "facts": {}}
    requests = []

    def queue(route):
        offset = int(parse_qs(urlsplit(route.request.url).query)["offset"][0])
        requests.append(offset)
        # An out-of-date total must not cause an endless request loop.
        route.fulfill(json={"items": [first] if offset == 0 else [], "total": 2})

    page.route("**/api/queue?*", queue)
    with page.expect_response(
        lambda response: (
            "/api/queue?" in response.url
            and parse_qs(urlsplit(response.url).query).get("offset") == ["1"]
        )
    ):
        recovery.get_by_role("button", name="Reload").click()
    expect(recovery).to_have_count(0)
    expect(page.locator(".track-row")).to_have_count(1)
    expect(page.get_by_role("status").filter(has_text="Loading more tracks…")).to_have_count(0)
    page.wait_for_timeout(250)
    assert requests == [0, 0, 1]


def _check_listen_search_after_navigation(page):
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto("http://crate.test/?view=queue")
    nav = page.get_by_role("navigation", name="Library")
    listen = nav.get_by_role("button", name="Listen", exact=True)
    search = page.get_by_role("combobox", name="Search tracks", exact=True)
    main = page.locator("main")
    for label in ("New", "Reviewed"):
        tab = page.get_by_role("tab", name=label, exact=True)
        tab.click()
        expect(page.locator(".track-row").first).to_be_visible()
        # Returning through the bottom bar leaves focus outside the tab header.
        nav.get_by_role("button", name="Artists", exact=True).click()
        expect(tab).to_be_hidden()
        listen.click()
        expect(tab).to_have_attribute("aria-selected", "true")
        expect(page.locator(".track-row").first).to_be_visible()
        expect(search).to_be_in_viewport()
        top = main.bounding_box()["y"]
        main.hover()
        page.mouse.wheel(0, 240)
        page.wait_for_function("document.querySelector('main').scrollTop > 100")
        expect(search).to_be_in_viewport()
        assert main.bounding_box()["y"] == top
        listen.click()
        expect(main).to_have_js_property("scrollTop", 0)


def _check_first_listen_frame(page, label, scroll):
    other = "Reviewed" if label == "New" else "New"
    page.get_by_role("tab", name=other, exact=True).click()
    expect(page.locator("#tracks .track-row").first).to_be_visible()
    page.emulate_media(reduced_motion="no-preference")
    # Observe the first commit with rows. Waiting only for the final offset misses
    # a flash of the first page while New rechecks tracks without links.
    page.evaluate(
        """label => {
            const main = document.querySelector("main");
            window.firstListFrame = null;
            const observer = new MutationObserver(() => {
                const tab = document.querySelector('#listening-tabs [aria-selected=true]');
                const rows = main.querySelectorAll("#tracks .track-row");
                if (tab?.textContent.trim() !== label || !rows.length) return;
                observer.disconnect();
                window.firstListFrame = {
                    count: rows.length,
                    scroll: main.scrollTop,
                    entering: rows[0].getAnimations().some(a => a.id === "card-entrance"),
                };
            });
            observer.observe(main, {childList: true, subtree: true});
        }""",
        label,
    )
    page.get_by_role("tab", name=label, exact=True).click()
    frame = page.wait_for_function("window.firstListFrame").json_value()
    assert frame == {"count": 80, "scroll": scroll, "entering": False}
    page.emulate_media(reduced_motion="reduce")


def test_recommendation_location_survives_refresh(browser_page):
    page = browser_page
    mock_routes(page)
    items = [
        {"track_id": i, "title": f"Track {i}", "artist": "Producer", "facts": {}, "links": []}
        for i in range(1, 81)
    ]

    def listing(route):
        offset = int(parse_qs(urlsplit(route.request.url).query)["offset"][0])
        route.fulfill(json={"items": items[offset : offset + 50], "total": len(items)})

    page.route("**/api/queue?*", listing)
    page.route("**/api/tracks/reviewed?*", listing)
    page.route("**/api/tracks/65", lambda r: r.fulfill(json={**items[64], "appearances": []}))
    _check_listen_search_after_navigation(page)
    for view, width in [("queue", 1440), ("reviewed", 390)]:
        page.set_viewport_size({"width": width, "height": 900})
        page.goto(f"http://crate.test/?view={view}")
        expect(page.locator(".track-row")).to_have_count(50)
        if width >= 850:
            heading_top = page.locator(".list-heading").bounding_box()["y"]
            assert abs(heading_top - page.locator("main").bounding_box()["y"]) < 1
        page.locator("main").evaluate("e => e.scrollTop = e.scrollHeight")
        expect(page.locator(".track-row")).to_have_count(80)
        if width >= 850:
            assert abs(page.locator(".list-heading").bounding_box()["y"] - heading_top) < 1
        selected = page.locator('.track-select[data-track-id="65"]')
        selected.click()
        if width < 850:
            page.get_by_role("button", name="Close", exact=True).click()
        scroll = page.locator("main").evaluate("e => e.scrollTop")
        page.wait_for_function(
            "({view, scroll}) => Math.abs(JSON.parse(sessionStorage.getItem(`crate-digger-library-${view}`)).scrollTop - scroll) < 2",
            arg={"view": view, "scroll": scroll},
        )
        page.reload()
        expect(page.locator(".track-row")).to_have_count(80)
        expect(selected).to_have_attribute("aria-current", "true")
        page.wait_for_function(
            "value => Math.abs(document.querySelector('main').scrollTop - value) < 2", arg=scroll
        )
        _check_first_listen_frame(page, "New" if view == "queue" else "Reviewed", scroll)
        if width < 850:
            selected.click()
            page.reload()
            expect(page.get_by_role("button", name="Close", exact=True)).to_be_visible()
            page.get_by_role("button", name="Close", exact=True).click()
            # Reselecting Listen returns to the top without changing tabs.
            page.get_by_role("button", name="Listen", exact=True).click()
            page.wait_for_function("document.querySelector('main').scrollTop === 0")
            expect(page.get_by_role("tab", name="Reviewed")).to_have_attribute(
                "aria-selected", "true"
            )
        else:
            # Exclude inert, outgoing headings during the tab transition.
            expect(page.locator("#inspector").get_by_role("heading", level=2)).to_have_text(
                "Track 65"
            )
        page.get_by_role("combobox", name="Search tracks", exact=True).fill("Track")
        if width >= 850:
            page.get_by_role("option", name="Contains “Track”", exact=True).click()
        page.wait_for_function(
            "view => JSON.parse(sessionStorage.getItem(`crate-digger-library-${view}`)).search === 'contains=Track'",
            arg=view,
        )
        page.reload()
        expect(page.get_by_role("combobox", name="Search tracks", exact=True)).to_have_value(
            "Track" if width < 850 else ""
        )
