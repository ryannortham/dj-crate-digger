"""Phone portraits and album thumbnails stay clear of text across all lists."""

from playwright.sync_api import expect
from test_web_people_tuning import mock_app


def test_phone_artist_and_dig_thumbnails_and_album_art(browser_page):
    width = 390
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    data = mock_app(page)
    artwork = [
        {
            "url": "https://resources.tidal.com/person.jpg",
            "crop": {
                "aspect": 1,
                "region": [0.2, 0.1, 0.8, 0.5],
                "faces": 1,
            },
        }
    ]
    person = {"person_id": 1, "name": "Both", "artwork": artwork}
    song = {
        "track_id": 2,
        "artist": "Both",
        "title": "Shared album",
        "links": [
            {
                "provider": "tidal",
                "url": "https://tidal.com/track/2",
                "artwork_url": "https://resources.tidal.com/album.jpg",
            }
        ],
    }
    data["dig"].rows[0].update(person)
    page.route(
        "**/resources.tidal.com/**",
        lambda route: route.fulfill(
            content_type="image/svg+xml",
            body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="320"><rect width="320" height="320" fill="#486090"/></svg>',
        ),
    )
    page.route(
        "**/api/people?**", lambda route: route.fulfill(json={"items": [person], "total": 1})
    )
    page.route(
        "**/api/people/1?*",
        lambda route: route.fulfill(
            json={
                **person,
                "recommendations": {"items": [song], "total": 1},
                "collection": {"items": [{**song, "owned": True}], "total": 1},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )
    page.route(
        "**/api/people/history?*",
        lambda route: route.fulfill(
            json={
                "items": [
                    {
                        **person,
                        "checked_at": "2026-10-22",
                        "sets": [],
                        "set_count": 0,
                        "recommendations": [song],
                    }
                ],
                "total": 1,
            }
        ),
    )

    def check_thumbnail(image):
        expect(image).to_have_attribute("data-artwork", "ready")
        expect(image).to_be_visible()
        result = image.evaluate("""image => ({
            width: image.getBoundingClientRect().width,
            mask: getComputedStyle(image).maskImage,
            filter: getComputedStyle(image).filter,
        })""")
        assert result == {"width": 44, "mask": "none", "filter": "none"}

    page.get_by_role("button", name="Artists", exact=True).click()
    check_thumbnail(page.locator(".person-row .artwork.person-card-image").first)
    page.get_by_role("button", name="Both", exact=True).click()
    for section in ("recommendations", "collection"):
        check_thumbnail(page.locator(f".profile-section-{section} .phone-song .row-cover").first)
    page.get_by_role("button", name="New Dig", exact=True).click()
    check_thumbnail(page.locator(".dig-selector .person-card-image").first)
    page.get_by_role("tab", name="History", exact=True).click()
    check_thumbnail(page.locator(".dig-history-person .portrait").first)
    page.get_by_role("button", name="View last dig for Both", exact=True).click()
    check_thumbnail(page.locator(".dig-track .row-cover").first)
