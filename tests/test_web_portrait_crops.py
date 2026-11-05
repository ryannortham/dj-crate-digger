"""Portraits retain consistent cover dimensions with vertical face alignment."""

import re

import pytest
from playwright.sync_api import expect
from test_web_people_tuning import mock_app


@pytest.mark.parametrize("width", [390, 1800])
def test_portrait_heads_and_soft_edges(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    mock_app(page)
    crop = {"aspect": 1, "region": [0.1, 0.05, 0.9, 0.6], "faces": 2}
    page.route(
        "**/api/people?**",
        lambda route: route.fulfill(
            json={
                "items": [
                    {
                        "person_id": 1,
                        "name": "Duo",
                        "artwork": [
                            {
                                "url": "https://resources.tidal.com/duo.jpg",
                                "crop": crop,
                            }
                        ],
                    }
                ],
                "total": 1,
                "limit": 30,
                "offset": 0,
            }
        ),
    )
    page.route(
        "**/resources.tidal.com/**",
        lambda route: route.fulfill(
            content_type="image/svg+xml",
            body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="320"><rect width="320" height="320" fill="white"/></svg>',
        ),
    )
    page.get_by_role("button", name=re.compile("^(Artists|People)$"), exact=True).click()
    image = page.locator('.person-card-image[data-artwork="ready"] > img').first
    expect(image).to_be_visible()
    page.wait_for_function("""() => {
        const image = document.querySelector('.person-card-image > img');
        return image?.style.objectPosition.startsWith('center ');
    }""")
    result = image.evaluate("""image => {
        const frame = image.parentElement.getBoundingClientRect();
        const box = image.getBoundingClientRect();
        return {width: box.width, height: box.height,
            frameWidth: frame.width, frameHeight: frame.height,
            position: getComputedStyle(image).objectPosition,
            fit: getComputedStyle(image).objectFit,
            mask: getComputedStyle(image.parentElement).maskImage,
            filter: getComputedStyle(image).filter};
    }""")
    assert result["frameWidth"] == pytest.approx(220)
    assert result["width"] == pytest.approx(result["frameWidth"])
    assert result["height"] == pytest.approx(result["frameHeight"])
    assert result["fit"] == "cover"
    assert result["position"].startswith("50% ")
    assert result["mask"].count("linear-gradient") == 2

    assert result["filter"] == "none"
    expect(page.locator(".portrait-backdrop")).to_have_count(0)


@pytest.mark.parametrize("width", [390, 1440])
def test_artist_dig_and_album_cards_share_artwork_fade(browser_page, width):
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

    def shape(image):
        expect(image).to_have_attribute("data-artwork", "ready")
        expect(image).to_be_visible()
        result = image.evaluate("""image => ({
            width: image.getBoundingClientRect().width,
            mask: getComputedStyle(image).maskImage,
            filter: getComputedStyle(image).filter,
        })""")
        assert 0 < result["width"] <= 220
        assert "140px" in result["mask"]
        assert result["mask"].count("linear-gradient") == 2
        assert result["filter"] == "none"
        return result

    page.get_by_role("button", name="Artists", exact=True).click()
    reference = shape(page.locator(".person-row .artwork.person-card-image").first)
    page.get_by_role("button", name="Both", exact=True).click()
    for selector in (".profile-recommendation .row-cover", ".profile-collection .row-cover"):
        assert shape(page.locator(selector).first)["mask"] == reference["mask"]
    page.get_by_role("button", name="New Dig", exact=True).click()
    assert (
        shape(page.locator(".dig-selector .person-card-image").first)["mask"] == reference["mask"]
    )
    page.get_by_role("tab", name="History", exact=True).click()
    assert (
        shape(page.locator(".dig-history-person .person-card-image").first)["mask"]
        == reference["mask"]
    )
    page.get_by_role("button", name="View last dig for Both", exact=True).click()
    assert shape(page.locator(".dig-track .row-cover").first)["mask"] == reference["mask"]
