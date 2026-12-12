"""Phone portraits stay clear of text while albums retain their artwork fade."""

from playwright.sync_api import expect
from test_web_people_tuning import mock_app


def test_phone_artist_and_dig_thumbnails_and_album_fade(browser_page):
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

    def shape(image, *, thumbnail=False):
        expect(image).to_have_attribute("data-artwork", "ready")
        expect(image).to_be_visible()
        result = image.evaluate("""image => ({
            width: image.getBoundingClientRect().width,
            mask: getComputedStyle(image).maskImage,
            filter: getComputedStyle(image).filter,
        })""")
        assert 0 < result["width"] <= 220
        if thumbnail:
            assert result["width"] == 44
            assert result["mask"] == "none"
        else:
            assert "140px" in result["mask"]
            assert result["mask"].count("linear-gradient") == 2
        assert result["filter"] == "none"
        return result

    page.get_by_role("button", name="Artists", exact=True).click()
    shape(page.locator(".person-row .artwork.person-card-image").first, thumbnail=True)
    page.get_by_role("button", name="Both", exact=True).click()
    reference = shape(page.locator(".profile-recommendation .row-cover").first)
    assert shape(page.locator(".profile-collection .row-cover").first)["mask"] == reference["mask"]
    page.get_by_role("button", name="New Dig", exact=True).click()
    shape(page.locator(".dig-selector .person-card-image").first, thumbnail=True)
    page.get_by_role("tab", name="History", exact=True).click()
    shape(page.locator(".dig-history-person .person-card-image").first, thumbnail=True)
    page.get_by_role("button", name="View last dig for Both", exact=True).click()
    assert shape(page.locator(".dig-track .row-cover").first)["mask"] == reference["mask"]
