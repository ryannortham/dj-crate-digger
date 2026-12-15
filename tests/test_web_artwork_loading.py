"""Recommendation artwork arrives independently of list loading and review writes."""

from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect
from test_web_browser import open_app


def test_people_load_automatically_and_share_portrait_cooldowns(browser_page):
    width = 1440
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


def test_background_artwork_arrives_during_review_and_after_pagination(browser_page):
    width = 390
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
                        "links": []
                        if tid == 3
                        else [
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
    expect(page.locator(".row-cover img")).to_have_count(49)
    expect(page.locator(".row-cover").first.locator(".artwork-spinner")).to_have_count(0)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    expect(page.locator(".track-row .track-facts")).to_have_count(0)
    page.locator(".row-details").first.click()
    page.locator("#sheet-embed").get_by_role("button", name="Like Song 1", exact=True).click()
    page.locator("#close-detail").click()
    expect(page.locator(".track-row").first.get_by_role("img", name="Liked")).to_be_visible()
    # Switch to the table that actually displays selector portraits while they are pending.
    page.set_viewport_size({"width": 1900, "height": 900})
    expect(page.locator(".dj-profile .artwork-spinner")).to_have_count(50)
    expect(page.locator(".dj-profile img")).to_have_count(0)
    expect(page.locator(".track-row .review-up").first).to_have_attribute("aria-pressed", "true")
    state["photos"] = True
    expect(page.locator(".dj-profile img")).to_have_count(50)
    # The lookup for Song 3 missed. It stays in position with a settled placeholder.
    missing = page.locator(".track-row").nth(2)
    expect(missing).to_contain_text("Song 3")
    expect(missing.locator(".row-cover")).to_have_attribute("data-artwork", "missing")
    expect(missing.locator(".artwork-spinner")).to_have_count(0)
    expect(page.locator(".track-facts").first).to_be_visible()
    expect(page.locator(".track-row .review-up").first).to_have_attribute("aria-pressed", "true")
    assert reads == [0]
    assert batches == [list(range(1, 51))]

    page.locator("main").evaluate("element => element.scrollTop = element.scrollHeight")
    expect(page.locator(".track-row")).to_have_count(51)
    expect(page.locator(".row-cover img")).to_have_count(50)
    expect(page.locator(".dj-profile img")).to_have_count(51)
    assert batches == [list(range(1, 51)), [51]]
    assert page.locator("main").evaluate("element => element.scrollTop") > 0
    assert page.locator(".track-select").evaluate_all(
        "nodes => nodes.map(node => Number(node.dataset.trackId))"
    ) == list(range(1, 52))
    expect(page.locator(".track-row .review-up").first).to_have_attribute("aria-pressed", "true")

    # Reload with Song 3 cooling, linked songs without covers and one fresh song.
    for item in items:
        item["artwork_retry_at"] = "2099-01-01T00:00:00Z"
        item["facts"]["dj_people"][0]["artwork_retry_at"] = "2099-01-01T00:00:00Z"
        if item["track_id"] != 3:
            item["links"] = [
                {"provider": "tidal", "url": f"https://tidal.com/track/{item['track_id']}"}
            ]
    items[1] = {**items[1], "track_id": 52, "title": "Song 52", "links": []}
    del items[1]["artwork_retry_at"]
    page.reload()
    expect(page.locator(".row-cover").nth(1).locator("img")).to_be_visible()
    expect(page.locator(".track-row").nth(2)).to_contain_text("Song 4")
    expect(page.locator('.track-select[data-track-id="3"]')).to_have_count(0)
    assert batches == [list(range(1, 51)), [51], [52]]
