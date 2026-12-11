"""Recommendation artwork arrives independently of list loading and review writes."""

from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app
from web_helpers import PreparedDigDouble


@pytest.mark.parametrize("width", [1440, 390])
def test_history_looks_up_only_selected_songs_and_updates_rows_as_results_arrive(
    browser_page, width
):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    open_app(page, queue={"items": []})
    photo = "https://resources.tidal.com/images/prepared/320x320.jpg"
    PreparedDigDouble(
        page,
        [{"person_id": 95, "name": "Prepared", "artwork": [{"provider": "tidal", "url": photo}]}],
    )
    rows = [
        {
            "name": name,
            "sets": [],
            "recommendations": [
                {
                    "track_id": tid,
                    "title": f"Song {tid}",
                    "artist": "Producer",
                    "links": [],
                    "verdict": "up",
                }
                for tid in ids
            ],
        }
        for name, ids in [("First DJ", [501, 502]), ("Other DJ", [503])]
    ]
    page.route("**/api/people/history?*", lambda r: r.fulfill(json={"items": rows, "total": 2}))
    ready, batches = set(), []

    def run(route):
        if route.request.method != "POST":
            return route.fallback()
        body = route.request.post_data_json
        assert body["kind"] == "artwork-enrich"
        batches.append(body["params"]["track_ids"])
        route.fulfill(json={"id": 10, "kind": "artwork-enrich", "status": "running"})

    def snapshot(route):
        ids = [int(tid) for tid in parse_qs(urlsplit(route.request.url).query)["track_ids"]]
        route.fulfill(
            json={
                "items": [
                    {
                        "track_id": tid,
                        "links": [
                            {
                                "provider": "tidal",
                                "label": "Tidal",
                                "url": f"https://tidal.com/browse/track/{tid}",
                                "artwork_url": f"https://resources.tidal.com/images/{tid}/320x320.jpg",
                            }
                        ]
                        if tid in ready
                        else [],
                    }
                    for tid in ids
                ],
                "people": [],
                "pending": {"tracks": [tid for tid in ids if tid not in ready], "people": []},
            }
        )

    page.route("**/api/runs", run)
    page.route("**/api/artwork?*", snapshot)
    page.route(
        "**/api/runs/10",
        lambda r: r.fulfill(
            json={
                "id": 10,
                "kind": "artwork-enrich",
                "status": "done" if {501, 502} <= ready else "running",
            }
        ),
    )
    page.route(
        "https://resources.tidal.com/**",
        lambda r: r.fulfill(
            content_type="image/svg+xml",
            body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="320"><rect width="320" height="320" fill="purple"/></svg>',
        ),
    )
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.get_by_role("tab", name="History", exact=True).click()
    cards = page.locator(".dig-history-person")
    expect(cards).to_have_count(2)
    if width < 850:
        assert batches == []
    first = cards.first
    toggle = first.locator(".dig-history-select")
    toggle.click()
    details = page.locator(".dig-history-detail")
    covers = details.locator(".dig-track .row-cover")
    expect(details.locator(".dig-track .artwork-spinner")).to_have_count(2)
    assert batches == [[501, 502]]
    expect(details.get_by_role("button", name="Play Song 501", exact=True)).to_have_count(0)
    ready.add(501)
    expect(covers.nth(0)).to_have_attribute("data-artwork", "ready")
    expect(covers.nth(1)).to_have_attribute("data-artwork", "loading")
    expect(details.get_by_role("button", name="Play Song 501", exact=True)).to_be_visible()
    expect(details.locator(".dig-track .artwork-spinner")).to_have_count(1)
    ready.add(502)
    expect(covers.nth(1)).to_have_attribute("data-artwork", "ready")
    expect(details.get_by_role("button", name="Play Song 502", exact=True)).to_be_visible()
    expect(details.locator(".dig-track .track-title strong")).to_have_text(["Song 501", "Song 502"])
    expect(details.get_by_role("img", name="Liked", exact=True)).to_have_count(2)
    if width < 850:
        page.get_by_role("button", name="Back to history").click()
    toggle.click()
    expect(details.locator(".dig-track")).to_have_count(2)
    assert batches == [[501, 502]]
    expect(cards.nth(1).locator(".dig-track")).to_have_count(0)


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("first_ready", ["photo", "sets"])
def test_new_dig_loads_photos_and_sets_independently(browser_page, width, first_ready):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page, queue={"items": []})
    draft = PreparedDigDouble(
        page,
        [{"person_id": 95, "name": "New selector", "status": "preparing", "sets": []}],
    )
    state = {"photo": False}
    photo = "https://resources.tidal.com/images/new-selector/320x320.jpg"
    page.route(
        "**/api/runs",
        lambda r: (
            r.fulfill(json={"id": 10, "kind": "artwork-enrich", "status": "running"})
            if r.request.method == "POST"
            else r.fallback()
        ),
    )
    page.route(
        "**/api/runs/10",
        lambda r: r.fulfill(
            json={
                "id": 10,
                "kind": "artwork-enrich",
                "status": "done" if state["photo"] else "running",
            }
        ),
    )
    page.route(
        "**/api/artwork?*",
        lambda r: r.fulfill(
            json={
                "items": [],
                "people": [
                    {
                        "person_id": 95,
                        "name": "New selector",
                        "artwork": [{"provider": "tidal", "url": photo}] if state["photo"] else [],
                    }
                ],
                "pending": {"tracks": [], "people": [] if state["photo"] else [95]},
            }
        ),
    )
    page.route(
        "https://resources.tidal.com/**",
        lambda r: r.fulfill(
            content_type="image/svg+xml",
            body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="320"><rect width="320" height="320" fill="purple"/></svg>',
        ),
    )
    page.get_by_role("button", name="New Dig", exact=True).click()
    card = page.locator(".dig-selector")
    photo_spinner = card.locator(".dig-hero-image .artwork-spinner")
    sets_spinner = card.locator(".dig-selector-sets .dig-set-spinner")
    expect(photo_spinner).to_be_visible()
    expect(sets_spinner).to_be_visible()
    expect(card.get_by_role("status")).to_have_text("Loading sets…")
    styles = card.locator(".artwork-spinner svg, .dig-set-spinner svg").evaluate_all(
        "icons => icons.map(icon => { const s = getComputedStyle(icon); "
        "return [s.width, s.height, s.color, s.opacity, s.animationDuration]; })"
    )
    assert styles[0] == styles[1]
    photo_box, sets_box = photo_spinner.bounding_box(), sets_spinner.bounding_box()
    assert (
        photo_box["x"] + photo_box["width"] <= sets_box["x"]
        if width == 1440
        else photo_box["y"] + photo_box["height"] <= sets_box["y"]
    )

    def finish(kind):
        if kind == "photo":
            state["photo"] = True
            expect(card.locator(".dig-hero-image")).to_have_attribute("data-artwork", "ready")
            expect(photo_spinner).to_have_count(0)
        else:
            draft.rows[0].update(
                status="ready",
                sets=[{"title": "New selector @ Club", "url": "https://example.test/set"}],
            )
            expect(card.get_by_role("link", name="New selector @ Club")).to_be_visible()
            expect(sets_spinner).to_have_count(0)

    finish(first_ready)
    expect(sets_spinner if first_ready == "photo" else photo_spinner).to_be_visible()
    finish("sets" if first_ready == "photo" else "photo")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [1440, 390])
def test_people_load_automatically_and_share_portrait_cooldowns(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 844})
    open_app(page, queue={"items": []})
    photo = "https://resources.tidal.com/images/person/320x320.jpg"
    state = {"ready": False, "priority": None, "selector": 0.0}
    batches, reads = [], []

    def affinity(pid):
        return {
            "person_id": pid,
            "name": f"DJ {pid}",
            "roles": {
                role: {
                    "value": state["selector"] if role == "selector" and pid == 2001 else 0.0,
                    "automatic": 0.0,
                    "adjustment": state["selector"] if role == "selector" and pid == 2001 else 0.0,
                }
                for role in ("producer", "selector")
            },
        }

    def step(route):
        state["selector"] += 0.1 * route.request.post_data_json["direction"]
        route.fulfill(json=affinity(2001))

    page.route("**/api/affinities/2001/step", step)

    def person(pid):
        return {
            "person_id": pid,
            "name": f"DJ {pid}",
            "affinities": affinity(pid),
            "collection_tracks": 3,
            "tracklists": 2,
            "liked_tracks": 1,
            "preference": state["priority"] if pid == 2001 else None,
            "artwork": [{"provider": "tidal", "url": photo}]
            if pid == 2002 or (pid == 2001 and state["ready"])
            else [],
        }

    def people(route):
        offset = int(parse_qs(urlsplit(route.request.url).query)["offset"][0])
        reads.append(offset)
        route.fulfill(
            json={
                "items": [person(pid) for pid in range(2001, 2032)][offset : offset + 30],
                "total": 31,
            }
        )

    def run(route):
        body = route.request.post_data_json
        assert body["kind"] == "artwork-enrich"
        assert body["params"]["track_ids"] == []
        batches.append(body["params"]["person_ids"])
        route.fulfill(json={"id": 50, "status": "done" if state["ready"] else "running"})

    def snapshot(route):
        ids = [int(pid) for pid in parse_qs(urlsplit(route.request.url).query)["person_ids"]]
        route.fulfill(
            json={
                "items": [],
                "people": [person(pid) for pid in ids],
                "pending": {"tracks": [], "people": [] if state["ready"] else [2001]},
            }
        )

    def priority(route):
        if route.request.method == "PUT":
            state["priority"] = route.request.post_data_json["preference"]
        elif route.request.method == "DELETE":
            state["priority"] = None
        route.fulfill(
            json=[{"name": "DJ 2001", "role": "dj", "preference": state["priority"]}]
            if state["priority"]
            else []
        )

    page.route("**/api/people?*", people)
    page.route("**/api/runs", run)
    page.route("**/api/artwork?*", snapshot)
    page.route("**/api/prefs**", priority)
    page.route(
        "**/api/runs/50",
        lambda r: r.fulfill(json={"id": 50, "status": "done" if state["ready"] else "running"}),
    )
    page.route(
        "https://resources.tidal.com/**",
        lambda r: r.fulfill(
            content_type="image/svg+xml",
            body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="320"><rect width="320" height="320" fill="purple"/></svg>',
        ),
    )
    page.route(
        "**/api/people/20*?*",
        lambda r: r.fulfill(
            json={
                **person(int(urlsplit(r.request.url).path.rsplit("/", 1)[1])),
                "role": "dj",
                **{
                    key: {"items": [], "total": 0}
                    for key in ("recommendations", "collection", "tracklists")
                },
            }
        ),
    )
    page.get_by_role("button", name="Artists", exact=True).click()
    cards = page.locator(".person-row")
    expect(cards).to_have_count(30)
    expect(cards.first.locator(".artwork-spinner")).to_have_count(1)
    expect(cards.nth(1).locator("img")).to_have_attribute("src", photo)
    expect(cards.nth(2).locator(".artwork-spinner")).to_have_count(0)
    expect(
        cards.first.get_by_role("meter", name="Selector affinity for DJ 2001")
    ).to_have_attribute("aria-valuenow", "0")
    cards.first.get_by_role("button", name="Increase Selector affinity for DJ 2001").click()
    expect(
        cards.first.get_by_role("button", name="Increase Selector affinity for DJ 2001")
    ).to_be_enabled()
    state["ready"] = True
    expect(cards.first.locator("img")).to_have_attribute("src", photo)
    expect(cards.first.locator(".artwork-spinner")).to_have_count(0)
    expect(
        cards.first.get_by_role("meter", name="Selector affinity for DJ 2001")
    ).to_have_attribute("aria-valuenow", "0.1")
    assert batches == [[pid for pid in range(2001, 2031) if pid != 2002]]
    assert 30 not in reads
    expect(page.get_by_role("button", name="Next", exact=True)).to_have_count(0)

    page.locator("main").evaluate("el => el.scrollTop = el.scrollHeight")
    expect(cards).to_have_count(31)
    expect(cards.last.locator(".person-portrait")).to_have_attribute("data-artwork", "missing")
    assert batches[-1] == [2031]
    assert reads[-1] == 30
    page.get_by_role("button", name="DJ 2031", exact=True).click()
    expect(page.locator(".person-profile h1")).to_have_text("DJ 2031")
    page.get_by_role("button", name="Back", exact=True).click()
    expect(cards).to_have_count(31)
    expect(
        cards.first.get_by_role("meter", name="Selector affinity for DJ 2001")
    ).to_have_attribute("aria-valuenow", "0.1")
    assert page.locator("main").evaluate("el => el.scrollTop") > 0
    assert len(batches) == 2
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [1440, 390])
def test_background_artwork_arrives_during_review_and_after_pagination(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page, queue={"items": []})
    items = [
        {
            "track_id": tid,
            "title": f"Song {tid}",
            "artist": "Artist",
            "links": [],
            "facts": {"dj_people": [{"person_id": 7, "name": "Selector", "artwork": []}]},
        }
        for tid in range(1, 52)
    ]
    state = {"photos": False}
    batches, reads = [], []

    def queue(route):
        offset = int(parse_qs(urlsplit(route.request.url).query)["offset"][0])
        reads.append(offset)
        route.fulfill(json={"items": items[offset : offset + 50], "total": len(items)})

    def run(route):
        body = route.request.post_data_json
        assert body["kind"] == "artwork-enrich"
        batches.append(body["params"]["track_ids"])
        route.fulfill(json={"id": 10, "kind": "artwork-enrich", "status": "running"})

    def snapshot(route):
        ids = [int(tid) for tid in parse_qs(urlsplit(route.request.url).query)["track_ids"]]
        route.fulfill(
            json={
                "items": [
                    {
                        "track_id": tid,
                        "links": [
                            {
                                "provider": "tidal",
                                "url": f"https://tidal.com/track/{tid}",
                                "artwork_url": f"https://resources.tidal.com/images/cover-{tid}/320x320.jpg",
                            }
                        ],
                    }
                    for tid in ids
                ],
                "pending": {"tracks": [], "people": [] if state["photos"] else [7]},
                "people": [
                    {
                        "person_id": 7,
                        "name": "Selector",
                        "artwork": [
                            {
                                "provider": "tidal",
                                "url": "https://resources.tidal.com/images/photo/320x320.jpg",
                            }
                        ]
                        if state["photos"]
                        else [],
                    }
                ],
            }
        )

    page.route("**/api/queue?*", queue)
    page.route("**/api/runs", run)
    page.route(
        "**/api/runs/10",
        lambda r: r.fulfill(
            json={
                "id": 10,
                "kind": "artwork-enrich",
                "status": "done" if state["photos"] else "running",
            }
        ),
    )
    page.route("**/api/artwork?*", snapshot)
    page.route(
        "https://resources.tidal.com/**",
        lambda r: r.fulfill(
            content_type="image/svg+xml",
            body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="320"><rect width="320" height="320" fill="purple"/></svg>',
        ),
    )
    page.reload()
    expect(page.locator(".track-row")).to_have_count(50)
    expect(page.locator(".row-cover img")).to_have_count(50)
    expect(page.locator(".row-cover").first.locator(".artwork-spinner")).to_have_count(0)
    expect(page.locator(".dj-profile .artwork-spinner")).to_have_count(50)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    expect(page.locator(".dj-profile img")).to_have_count(0)
    if width <= 850:
        page.locator(".mini-identity").click()
    page.locator("#detail-actions").get_by_role("button", name="Like Song 1", exact=True).click()
    if width <= 850:
        page.locator("#close-detail").click()
    expect(page.locator(".track-row .review-up").first).to_have_attribute("aria-pressed", "true")
    state["photos"] = True
    expect(page.locator(".dj-profile img")).to_have_count(50)
    if width > 850:
        expect(page.locator(".dj-profile").first.locator(".artwork-spinner")).to_have_count(0)
    else:
        expect(page.locator(".track-facts").first).to_be_hidden()
    expect(page.locator(".track-row .review-up").first).to_have_attribute("aria-pressed", "true")
    assert reads == [0]
    assert batches == [list(range(1, 51))]

    page.locator("main").evaluate("element => element.scrollTop = element.scrollHeight")
    expect(page.locator(".track-row")).to_have_count(51)
    expect(page.locator(".row-cover img")).to_have_count(51)
    expect(page.locator(".dj-profile img")).to_have_count(51)
    assert batches == [list(range(1, 51)), [51]]
    assert page.locator("main").evaluate("element => element.scrollTop") > 0
    assert page.locator(".track-select").evaluate_all(
        "nodes => nodes.map(node => Number(node.dataset.trackId))"
    ) == list(range(1, 52))
    expect(page.locator(".track-row .review-up").first).to_have_attribute("aria-pressed", "true")


@pytest.mark.parametrize("width", [1440, 390])
def test_each_placeholder_stops_for_misses_and_failed_downloads(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page, queue={"items": []})
    items = [
        {
            "track_id": tid,
            "title": f"Song {tid}",
            "artist": "Artist",
            "links": [],
            "facts": {"dj_people": [{"person_id": 7 if tid == 3 else 8, "name": f"DJ {tid}"}]},
        }
        for tid in (1, 2, 3)
    ]
    page.route("**/api/queue?*", lambda r: r.fulfill(json={"items": items, "total": 3}))
    state = {"running": True}
    page.route("**/api/runs", lambda r: r.fulfill(json={"id": 11, "status": "running"}))
    page.route(
        "**/api/runs/11",
        lambda r: r.fulfill(json={"id": 11, "status": "running" if state["running"] else "done"}),
    )
    page.route(
        "**/api/artwork?*",
        lambda r: r.fulfill(
            json={
                "items": [
                    {"track_id": 1, "links": []},
                    {
                        "track_id": 2,
                        "links": [
                            {
                                "provider": "tidal",
                                "artwork_url": "https://resources.tidal.com/images/broken/320x320.jpg",
                            }
                        ],
                    },
                    {"track_id": 3, "links": []},
                ],
                "people": [{"person_id": pid, "name": "DJ", "artwork": []} for pid in (7, 8)],
                "pending": {
                    "tracks": [3] if state["running"] else [],
                    "people": [7] if state["running"] else [],
                },
            }
        ),
    )
    page.route("https://resources.tidal.com/**", lambda r: r.abort())
    page.reload()
    rows = page.locator(".track-row")
    expect(rows).to_have_count(3)
    expect(rows.nth(2).locator(".row-cover .artwork-spinner")).to_have_count(1)
    expect(rows.nth(2).locator(".dj-profile .artwork-spinner")).to_have_count(1)
    for index in (0, 1):
        expect(rows.nth(index).locator(".artwork-spinner")).to_have_count(0)
        expect(rows.nth(index).locator(".row-cover")).to_have_attribute("data-artwork", "missing")
    state["running"] = False
    expect(page.locator(".artwork-spinner")).to_have_count(0)


@pytest.mark.parametrize("width", [1440, 390])
def test_next_on_deck_saves_arrivals_and_settles_misses(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page, queue={"items": []})
    state = {"ready": False}
    batches = []
    photo = "https://resources.tidal.com/images/ootoro/320x320.jpg"
    profile = "https://tidal.com/browse/artist/18308401"

    def people():
        return [
            {
                "person_id": 95,
                "name": "OOTORO",
                "artwork": [
                    {
                        "provider": "tidal",
                        "external_id": "18308401",
                        "url": photo,
                        "profile_url": profile,
                    }
                ]
                if state["ready"]
                else [],
            },
            {"person_id": 96, "name": "Missing", "artwork": []},
        ]

    page.route(
        "**/api/tracklists/fetch?*",
        lambda r: r.fulfill(json={"sources": {"test": {"stop_after": 2, "plan": people()}}}),
    )

    PreparedDigDouble(page, people=people)

    def run(route):
        params = route.request.post_data_json["params"]
        batches.append(params)
        route.fulfill(json={"id": 10, "kind": "artwork-enrich", "status": "running"})

    page.route("**/api/runs", run)
    page.route(
        "**/api/runs/10",
        lambda r: r.fulfill(
            json={
                "id": 10,
                "kind": "artwork-enrich",
                "status": "done" if state["ready"] else "running",
            }
        ),
    )

    def snapshot(route):
        assert set(parse_qs(urlsplit(route.request.url).query)["person_ids"]) <= {"95", "96"}
        route.fulfill(
            json={
                "items": [],
                "people": people(),
                "pending": {"tracks": [], "people": [] if state["ready"] else [95]},
            }
        )

    page.route("**/api/artwork?*", snapshot)
    page.route(
        "https://resources.tidal.com/**",
        lambda r: r.fulfill(
            content_type="image/svg+xml",
            body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="320"><rect width="320" height="320" fill="purple"/></svg>',
        ),
    )
    page.locator("#sync").click()
    cards = page.locator(".dig-person")
    expect(cards).to_have_count(2)
    expect(cards.nth(0).locator(".artwork-spinner")).to_have_count(1)
    expect(cards.nth(1).locator(".artwork-spinner")).to_have_count(0)
    # Edits made during lookup survive arrivals and navigation.
    page.get_by_role("button", name="Remove Missing").click()
    state["ready"] = True
    expect(cards).to_have_count(1)
    expect(cards.locator("img")).to_have_attribute("src", photo)
    expect(cards.get_by_role("link", name="OOTORO", exact=True)).to_have_attribute(
        "href", "?view=people&person=95"
    )
    expect(cards.locator(".artwork-spinner")).to_have_count(0)
    assert batches == [{"track_ids": [], "person_ids": [95, 96]}]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.reload()
    expect(cards).to_have_count(1)
    expect(cards.first.locator("img")).to_have_attribute("src", photo)
    expect(cards.first.get_by_role("link", name="OOTORO", exact=True)).to_have_attribute(
        "href", "?view=people&person=95"
    )
