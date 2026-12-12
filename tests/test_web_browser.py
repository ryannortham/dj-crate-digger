"""Browser regressions with every request fulfilled locally; no live API or sync."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect
from web_helpers import (
    PreparedDigDouble,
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
    unauthorised=False,
    run_error=None,
    run_events=None,
    integrations=None,
):
    item = {"track_id": 1, "artist": "Producer", "title": "Discovery", "facts": {}, "links": []}
    saved = {"verdict": None}
    calls = []
    run_state = {"kind": "sync"}

    def route(request):
        if unauthorised and urlsplit(request.request.url).path == "/api/auth/state":
            request.fulfill(json={"configured": True, "authenticated": False, "csrf": "fixture"})
            return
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
            if unauthorised:
                status, body = 401, {"detail": "unauthorised"}
            elif path == "/api/downloads/events":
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
                status = 409 if run_status == "busy" else 200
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
                    "error": run_error,
                }
            else:
                raise AssertionError(f"Unexpected API request: {path}")
            request.fulfill(status=status, json=body)
            return
        fulfil_web_asset(request)

    page.route("**/*", route)
    PreparedDigDouble(page, record=lambda method, path, body: calls.append((method, path)))
    return calls


def open_app(page, *, queue=None, unauthorised=False, **options):
    calls = mock_routes(page, queue=queue, unauthorised=unauthorised, **options)
    url = "http://crate.test/?view=queue#token=fixture-only"
    if unauthorised:
        page.goto(url)
    else:
        with page.expect_response(lambda response: urlsplit(response.url).path == "/api/queue"):
            page.goto(url)
    items = (queue or {}).get("items", [{"title": "Discovery"}])
    if not unauthorised and items:
        expect(page.locator("#playing strong")).to_have_text(items[0]["title"])
    return calls


@pytest.mark.parametrize("width", [1440, 390])
def test_related_tracks_use_song_cards_and_the_shared_player(browser_page, width):
    from test_web_playback import local_audio

    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    open_app(page)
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
    following = {**related, "track_id": 3, "title": "Another comparison"}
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
    page.reload()
    if width <= 850:
        page.locator(".row-details").click()
    card = page.locator(".related-track").first
    expect(card.locator(".track-title strong")).to_have_text(related["title"])
    expect(card.locator(".track-title > span")).to_have_text(related["artist"])
    expect(card.locator("img")).to_have_attribute("src", related["links"][0]["artwork_url"])
    expect(card.locator(".review-actions")).to_have_count(0)
    assert card.evaluate("node => node.scrollWidth <= node.clientWidth")
    assert card.bounding_box()["height"] <= 60
    card.evaluate("node => window.relatedCard = node")
    card.get_by_role("button", name=f"Play {related['title']}", exact=True).click()
    expect(page.locator("#detail-heading h2")).to_have_text("Discovery")
    expect(page.locator("#playing strong")).to_have_text(related["title"])
    page.wait_for_function("""() => {
        const audio = document.querySelector('audio');
        return audio.getAttribute('src') === '/api/tracks/2/playback'
            && !audio.paused && audio.currentTime > 0.2;
    }""")
    expect(page.locator(".audio-player")).not_to_contain_text("No listening link yet")
    card.get_by_role("button", name=f"Pause {related['title']}", exact=True).click()
    page.wait_for_function("document.querySelector('audio').paused")
    card.get_by_role("button", name=f"Play {related['title']}", exact=True).click()
    page.wait_for_function("!document.querySelector('audio').paused")
    expect(page.locator('.track-row.selected [data-track-id="1"]')).to_have_count(1)
    assert page.evaluate("window.relatedCard === document.querySelector('.related-track')")
    if width <= 850:
        page.locator("#inspector .mini-identity").click()
    page.locator("#compact-playback").get_by_role("button", name="Next track", exact=True).click()
    expect(page.locator("#playing strong")).to_have_text(following["title"])
    page.wait_for_function("""() => {
        const audio = document.querySelector('audio');
        return (audio.getAttribute('src') === '/api/tracks/3/playback' ||
            audio.src.startsWith('blob:')) && !audio.paused && audio.currentTime > 0.2;
    }""")
    if width > 850:
        expect(page.locator("#detail-heading h2")).to_have_text("Discovery")
    expect(page.locator('.track-row.selected [data-track-id="1"]')).to_have_count(1)
    expect(page.locator("audio")).to_have_count(1)
    assert audio_calls.count("POST") == 2
    if width <= 850:
        page.locator("#close-detail").click()
    page.locator(".row-details" if width <= 850 else '[data-track-id="1"]').click()
    expect(page.locator("#playing strong")).to_have_text(following["title"])
    expect(page.locator("#detail-heading h2")).to_have_text("Discovery")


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
    browser_page.clock.install()
    calls = open_app(browser_page, run_status=status)
    browser_page.locator("#sync").click()
    browser_page.get_by_role("button", name="Start dig", exact=True).click()
    if status != "busy":
        expect(browser_page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
        browser_page.clock.fast_forward(1300)
    if status == "done":
        expect(browser_page.locator("#heading")).to_have_text("On Deck")
        expect(browser_page.locator("#run")).to_have_count(0)
    elif status == "busy":
        expect(browser_page.locator('[data-slot="toast"][data-type="error"]')).to_contain_text(
            message
        )
    else:
        expect(browser_page.locator("#run")).to_contain_text(message)
    expect(browser_page.locator("#sync")).to_be_enabled()
    assert ("POST", "/api/runs") in calls
    browser_page.get_by_role("button", name="Listen", exact=True).click()
    expect(browser_page.locator("main #run")).to_have_count(0)
    expect(browser_page.locator("#inspector #detail-heading")).to_be_visible()
    expect(browser_page.locator("#inspector #run")).to_have_count(0)


def test_expired_session_returns_to_login(browser_page):
    open_app(browser_page, unauthorised=True)
    expect(browser_page.get_by_role("heading", name="Sign in", exact=True)).to_be_visible()
    expect(browser_page.locator("#workspace")).to_have_count(0)


def test_review_saved_before_server_error_is_reconciled(browser_page):
    calls = open_app(browser_page, review_error=True)
    browser_page.locator("#detail-actions").get_by_role(
        "button", name="Like Discovery", exact=True
    ).click()
    expect(browser_page.locator("#detail-actions .review-up")).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(browser_page.locator(".track-row")).to_have_count(1)
    expect(browser_page.locator("#toast")).to_be_hidden()
    assert calls.count(("POST", "/api/tracks/1/review")) == 1


@pytest.mark.parametrize("width", [1440, 390])
def test_completed_sync_returns_without_feedback_banner(browser_page, width):
    page = browser_page
    page.clock.install()
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page, run_events=[{"line": "Old progress that belongs in Activity"}])
    page.locator("#sync").click()
    page.get_by_role("button", name="Start dig", exact=True).click()
    expect(page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    page.clock.fast_forward(1300)
    expect(page.locator("#heading")).to_have_text("On Deck")
    expect(page.locator("#toast")).to_be_hidden()
    expect(page.locator("#run")).to_have_count(0)


def test_success_stays_in_activity_without_recommendation_feedback(browser_page):
    page = browser_page
    page.clock.install()
    open_app(page)
    page.locator("#sync").click()
    page.get_by_role("button", name="Start dig", exact=True).click()
    expect(page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    page.clock.fast_forward(1300)
    expect(page.locator("#heading")).to_have_text("On Deck")
    page.clock.fast_forward(8100)
    expect(page.locator("main #run")).to_have_count(0)
    expect(page.locator("#inspector #run")).to_have_count(0)
    page.get_by_role("button", name="Next Dig", exact=True).click()
    page.locator("#sync").click()
    page.get_by_role("button", name="Start dig", exact=True).click()
    expect(page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    page.clock.fast_forward(1300)
    expect(page.locator("#heading")).to_have_text("On Deck")
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Activity", exact=True).click()
    expect(page.get_by_role("tab", name="Activity", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    expect(page.get_by_role("button", name="Details for Dig", exact=True)).to_contain_text(
        "Complete"
    )


def test_failed_sync_keeps_progress_and_announces_one_error_toast(browser_page):
    page = browser_page
    page.clock.install()
    open_app(page, run_status="failed", run_error="RuntimeError: Library folder missing")
    page.locator("#sync").click()
    page.get_by_role("button", name="Start dig", exact=True).click()
    expect(page.get_by_role("button", name="Digging…", exact=True)).to_be_disabled()
    page.clock.fast_forward(1300)
    expect(page.locator("#run")).to_contain_text("Dig failed")
    notification = page.locator('[data-slot="toast"][data-type="error"]')
    expect(notification).to_have_count(1)
    expect(notification).to_contain_text("Library folder missing")
    page.clock.fast_forward(15000)
    expect(page.locator("#run")).to_be_visible()
    expect(page.get_by_role("button", name="Dismiss", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator("#run")).to_have_count(0)
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.locator("#run")).to_contain_text("Dig failed")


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


def test_missing_assessments_show_actionable_empty_state(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1280, "height": 844})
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
    expect(page.locator("#notice")).to_contain_text("120 tracks are hidden")
    expect(page.locator("#tracks")).to_contain_text(
        "Complete the assessments to see your recommendations."
    )
    expect(page.locator("#tracks")).to_contain_text("No new tracks")
    assert not any(method == "POST" for method, _ in calls)


def test_assessed_but_rejected_tracks_explain_empty_queue(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1280, "height": 844})
    calls = open_app(
        page,
        queue={
            "items": [],
            "total": 0,
            "assessment": {
                "status": "ready",
                "ready": 12,
                "withheld": 0,
                "recommended": 0,
                "not_recommended": 12,
                "judge_enabled": True,
            },
        },
    )
    expect(page.locator(".track-row")).to_have_count(0)
    expect(page.locator("#tracks")).to_contain_text("None of the assessed tracks are expected")
    expect(page.locator("#tracks")).not_to_contain_text(
        "Complete the assessments to see your recommendations."
    )
    assert not any(method == "POST" for method, _ in calls)


def test_partial_assessments_and_background_errors_do_not_interrupt_listening(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1280, "height": 844})
    open_app(
        page,
        queue={
            "assessment": {"ready": 1504, "withheld": 1, "judge_enabled": True},
            "notes": ["assessment unavailable", "artwork lookup failed"],
            "spend": {"errors": 1, "unavailable": True},
        },
    )
    expect(page.locator(".track-row")).to_have_count(1)
    expect(page.locator("#notice")).to_be_hidden()
    expect(page.locator("#error")).to_be_hidden()
    page.reload()
    expect(page.locator(".track-row")).to_have_count(1)
    expect(page.locator("#notice")).to_be_hidden()


@pytest.mark.parametrize(
    ("facts", "names", "overflow"),
    [
        ({"latest_set": "Head Trip", "sets": 2}, ["Head Trip"], None),
        (
            {"latest_sets": ["Head Trip", "Club Night", "Radio Show"], "sets": 5},
            ["Head Trip", "Club Night", "Radio Show"],
            "+2",
        ),
        ({"sets": 1}, [], None),
    ],
)
def test_latest_sets_handles_existing_and_updated_api_responses(
    browser_page, facts, names, overflow
):
    page = browser_page
    page.set_viewport_size({"width": 1900, "height": 1000})
    open_app(
        page,
        queue={
            "items": [{"track_id": 1, "title": "Discovery", "artist": "Producer", "facts": facts}]
        },
    )
    cell = page.locator(".latest-set")
    expect(cell).to_be_visible()
    expect(cell.locator(".set-name")).to_have_text(names)
    assert page.locator(".track-row").bounding_box()["height"] == 68
    if overflow:
        expect(cell.locator(".set-count")).to_have_text(overflow)
        assert (
            cell.locator(".set-count").bounding_box()["y"]
            == cell.locator(".set-name").last.bounding_box()["y"]
        )
    else:
        expect(cell.locator(".set-count")).to_have_count(0)
    if not names:
        expect(cell).to_have_text("—")


@pytest.mark.parametrize("role", ["producer", "remixer", "dj"])
def test_direct_artist_profile_resolves_role_before_pagination(browser_page, role):
    page = browser_page
    open_app(page)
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
                "name": "Example artist",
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
    page.goto("http://crate.test/?view=people&person=7")
    expect(page.locator(".person-profile h1")).to_have_text("Example artist")
    assert "role" not in requests[0]
    rows = page.locator(".profile-section-tracklists .profile-rows")
    rows.evaluate("e => e.scrollTop = e.scrollHeight")
    expect(rows.get_by_role("link", name="Set 20", exact=True)).to_be_visible()
    assert any(query.get("role") == [role] and query.get("offset") == ["20"] for query in requests)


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
    page.route(
        "**/api/people/7?*",
        lambda route: route.fulfill(
            json={
                "person_id": 7,
                "name": "Example DJ",
                "role": "dj",
                "artwork": [],
                "collection": {"items": [], "total": 0},
                "recommendations": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )
    link.click()
    expect(page).to_have_url("http://crate.test/?view=people&person=7")
    expect(page.locator(".person-profile h1")).to_have_text("Example DJ")


@pytest.mark.parametrize(("width", "fail_once"), [(1440, False), (390, True)])
def test_recommendations_load_on_scroll_and_retry_without_losing_tracks(
    browser_page, width, fail_once
):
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
        if fail_once and offset == 50 and not failures:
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
    if fail_once:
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
    expect(page.locator("#playing strong")).to_have_text("Track 1")
    page.locator("main").evaluate("element => element.scrollTop = element.scrollHeight")
    expect(page.locator(".track-row")).to_have_count(120)
    assert page.locator(".track-select").evaluate_all(
        "nodes => nodes.map(node => Number(node.dataset.trackId))"
    ) == list(range(1, 121))
    finished_requests = requests.copy()
    page.locator("main").evaluate("element => element.scrollTop = element.scrollHeight")
    page.wait_for_timeout(250)
    assert requests == finished_requests


def test_short_recommendation_page_fills_viewport_and_stops_at_empty_page(browser_page):
    page = browser_page
    open_app(page)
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
        page.reload()
    expect(page.locator(".track-row")).to_have_count(1)
    expect(page.get_by_role("status").filter(has_text="Loading more tracks…")).to_have_count(0)
    page.wait_for_timeout(250)
    assert requests == [0, 0, 1]


@pytest.mark.parametrize("view", ["queue", "reviewed"])
@pytest.mark.parametrize("width", [1440, 390])
def test_recommendation_location_survives_refresh(browser_page, view, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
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
    if width < 850:
        selected.click()
        page.reload()
        expect(page.get_by_role("button", name="Close", exact=True)).to_be_visible()
        page.get_by_role("button", name="Close", exact=True).click()
    else:
        expect(page.locator("#inspector h2")).to_have_text("Track 65")
    page.get_by_role("combobox", name="Search tracks", exact=True).fill("Track")
    page.get_by_role("option", name="Contains “Track”", exact=True).click()
    page.wait_for_function(
        "view => JSON.parse(sessionStorage.getItem(`crate-digger-library-${view}`)).search === 'contains=Track'",
        arg=view,
    )
    page.reload()
    expect(page.get_by_role("combobox", name="Search tracks", exact=True)).to_have_value("")


@pytest.mark.parametrize("width", [1440, 390])
def test_failed_screen_keeps_navigation_player_and_expandable_details(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    page.route("**/assets/grouping-*.js", lambda route: route.abort())
    page.get_by_role("button", name="Settings", exact=True).click()
    page.get_by_role("tab", name="Grouping", exact=True).click()
    recovery = page.get_by_role("region", name="Error recovery")
    expect(recovery.get_by_role("heading")).to_have_text("Something went wrong")
    expect(page.get_by_role("button", name="Listen", exact=True)).to_be_visible()
    expect(page.locator(".player")).to_be_visible()
    expect(recovery.locator("pre")).not_to_be_visible()
    recovery.get_by_text("Technical details", exact=True).click()
    expect(recovery.locator("pre")).to_be_visible()
    expect(recovery.locator("pre")).to_contain_text("Component trace")
    assert recovery.locator("pre").bounding_box()["width"] <= width
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_have_count(0)
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator(".track-row")).to_have_count(1)
    expect(recovery).to_have_count(0)


@pytest.mark.parametrize("width", [1440, 390])
def test_app_crash_has_branded_recovery_and_bounded_diagnostics(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    # A malformed library item fails in the workspace hook, outside section boundaries.
    page.route("**/api/queue?*", lambda route: route.fulfill(json={"items": [None]}))
    page.reload()
    recovery = page.get_by_role("region", name="Error recovery")
    expect(recovery.get_by_role("heading", level=1)).to_have_text("Crate Digger")
    expect(recovery.get_by_role("link", name="Crate Digger")).to_be_visible()
    expect(recovery.get_by_role("button", name="Reload")).to_be_visible()
    expect(recovery.locator("pre")).not_to_be_visible()
    bounds = recovery.bounding_box()
    assert bounds["x"] >= 24
    assert bounds["x"] + bounds["width"] <= width - 24
    recovery.get_by_text("Technical details", exact=True).click()
    expect(recovery.locator("pre")).to_contain_text("Component trace")
    assert page.locator("body").evaluate("el => el.scrollWidth") <= width
    expect(page.locator('[data-slot="toast"][data-type="error"]')).to_have_count(0)
    page.unroute("**/api/queue?*")
    recovery.get_by_role("button", name="Reload").click()
    expect(page.locator(".track-row")).to_have_count(1)
    expect(recovery).to_have_count(0)
