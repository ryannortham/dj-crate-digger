"""Phone portraits and album thumbnails stay clear of text across all lists."""

from playwright.sync_api import expect
from test_web_people_tuning import mock_app
from web_helpers import resize_and_settle


def _check_phone_row(page, row):
    """History and track details share the same artwork, title and disclosure edges."""
    for width in (320, 430, 390):
        resize_and_settle(page, width, 1000)
        button = row.locator("button.mobile-list-row")
        bounds = button.bounding_box()
        image = button.locator(".portrait, .row-cover").bounding_box()
        title = button.locator("strong").bounding_box()
        arrow = button.locator(".mobile-row-chevron").bounding_box()
        assert bounds["height"] >= 44
        assert image["x"] == bounds["x"]
        assert title["x"] - image["x"] - image["width"] == 12
        assert title["x"] + title["width"] <= arrow["x"]
        assert abs(arrow["x"] + arrow["width"] - bounds["x"] - bounds["width"]) <= 1
        assert button.evaluate("button => button.scrollWidth <= button.clientWidth")
        if button.get_attribute("data-leading") == "cover":
            play = row.get_by_role("button", name="Play Shared album").bounding_box()
            assert all(abs(play[key] - image[key]) < 1 for key in image), (play, image)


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
        "title": "Shared album (Extended Warehouse Mix)",
        "links": [
            {
                "provider": "tidal",
                "url": "https://tidal.com/track/2",
                "artwork_url": "https://resources.tidal.com/album.jpg",
            }
        ],
    }
    data["dig"].rows[0].update(person, genre_tags=["Dance", "Tech House", "House", "Bass House"])
    page.route("**/api/tracks/2", lambda route: route.fulfill(json={**song, "appearances": []}))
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
        row = page.locator(f".profile-section-{section} .phone-song").first
        check_thumbnail(row.locator(".row-cover"))
        _check_phone_row(page, row)
    page.get_by_role("button", name="New Dig", exact=True).click()
    portrait = page.locator(".dig-selector .person-card-image").first
    expect(portrait).to_have_attribute("data-artwork", "ready")
    expect(portrait).to_have_attribute("data-face-aware", "true")
    expect(portrait).not_to_have_css("mask-image", "none")
    bounds = portrait.bounding_box()
    assert bounds["width"] >= 100 and 84 <= bounds["height"] <= 115
    # Expanding from phone to a desktop with a wide sidebar leaves a narrow deck.
    # The sets must stay beside the photo, clear of the face and artist name.
    card = page.locator(".dig-selector").first
    prepared = data["dig"].rows[0]["sets"][0]
    link = card.get_by_role("link", name=prepared["title"], exact=True)
    expect(link).to_have_count(0)
    for desktop_width in (1036, 860):
        page.set_viewport_size({"width": desktop_width, "height": 898})
        sets = card.locator(".dig-selector-sets")
        expect(sets).to_be_visible()
        expect(link).to_be_visible()
        expect(link).to_have_attribute("href", prepared["url"])
        expect(portrait).to_have_attribute("data-face-aware", "true")
        photo = portrait.bounding_box()
        name = card.locator(".dig-person-name").bounding_box()
        metadata = sets.bounding_box()
        assert name["x"] + name["width"] < metadata["x"]
        assert metadata["x"] >= photo["x"] + photo["width"] * 0.7
        assert name["y"] > photo["y"] + photo["height"] / 2
        if desktop_width == 860:
            tags = card.locator(".dig-selector-genres").bounding_box()
            controls = card.locator(".review-actions").bounding_box()
            assert tags["y"] >= controls["y"] + controls["height"]
            assert abs(tags["x"] + tags["width"] - controls["x"] - controls["width"]) < 1
    page.set_viewport_size({"width": width, "height": 1000})
    expect(card.locator(".portrait-card-identity")).to_be_visible()
    expect(link).to_have_count(0)
    page.get_by_role("tab", name="History", exact=True).click()
    check_thumbnail(page.locator(".dig-history-person .portrait").first)
    _check_phone_row(page, page.locator(".dig-history-person").first)
    page.get_by_role("button", name="View last dig for Both", exact=True).click()
    check_thumbnail(page.locator(".dig-track .row-cover").first)
    _check_phone_row(page, page.locator(".dig-track .phone-song").first)
    page.get_by_role("button", name="Track details: Shared album").click()
    expect(page.locator('[role="dialog"]')).to_have_count(1)
    page.go_back()
    expect(page.get_by_role("region", name="Last dig")).to_be_visible()
    expect(page.get_by_role("button", name="Track details: Shared album")).to_be_focused()
    page.go_back()
    expect(page.get_by_role("button", name="View last dig for Both")).to_be_focused()
