"""Recommendation artwork arrives independently of list loading and review writes."""

from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect
from test_web_browser import browser_page, open_app  # noqa: F401


@pytest.mark.parametrize("width", [1440, 390])
def test_background_artwork_arrives_during_review_and_after_pagination(browser_page, width):  # noqa: F811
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
    page.locator(".track-row").first.get_by_role("button", name="Like Song 1", exact=True).click()
    expect(page.locator(".track-row .review-up").first).to_have_attribute("aria-pressed", "true")
    state["photos"] = True
    expect(page.locator(".dj-profile img")).to_have_count(50)
    if width > 1100:
        expect(page.locator(".dj-profile").first.locator(".artwork-spinner")).to_have_count(0)
    else:
        # Hidden mobile portraits defer their lazy download until they become visible.
        expect(page.locator(".dj-profile").first).not_to_be_visible()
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
def test_each_placeholder_stops_for_misses_and_failed_downloads(browser_page, width):  # noqa: F811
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
