"""Phone portraits and album thumbnails stay clear of text across all lists."""

from playwright.sync_api import expect
from test_web_people_tuning import mock_app
from web_helpers import check_phone_brand, resize_and_settle, settle


def _check_phone_row(page, row, *, section=None):
    """Profile tracks and Last dig results share artwork, title and disclosure edges."""
    inset = 8
    for width in (320, 430, 390):
        resize_and_settle(page, width, 1000)
        check_phone_brand(page)
        assert page.locator("#heading").evaluate("el => el.scrollWidth <= el.clientWidth")
        card = row.locator(".cover-card")
        bounds = card.bounding_box()
        image = card.locator(".row-cover").bounding_box()
        title = card.locator("strong").bounding_box()
        arrow = card.locator(".row-details").bounding_box()
        assert bounds["height"] >= 44
        assert image["x"] == bounds["x"] + inset
        assert title["x"] - image["x"] - image["width"] == 12
        assert title["x"] + title["width"] <= arrow["x"]
        assert arrow["width"] >= 44 and arrow["height"] >= 44
        assert abs(arrow["x"] + arrow["width"] + inset - bounds["x"] - bounds["width"]) <= 1
        assert card.evaluate("el => el.scrollWidth <= el.clientWidth")
        assert image["y"] == arrow["y"] == bounds["y"] + inset
        assert card.evaluate(
            """(card, inset) => {
                const panel = card.closest('.track-list-panel').getBoundingClientRect();
                const row = card.getBoundingClientRect();
                return row.left - panel.left === inset && panel.right - row.right === inset &&
                    Math.abs(panel.bottom - row.bottom - inset) < 1;
            }""",
            inset,
        )
        if section:
            assert card.locator(".profile-track-activity").evaluate("""facts => {
                const boxes = [...facts.querySelectorAll('dd')].map(el => el.getBoundingClientRect());
                const line = parseFloat(getComputedStyle(facts).lineHeight);
                const axis = innerWidth === 320 ? 'left' : 'top';
                return boxes.every(box => box[axis] === boxes[0][axis] && box.height <= line + 1);
            }""")
        if section == "collection":
            assert card.evaluate("""card => {
                const tag = card.querySelector('[data-genre-tag]');
                const label = tag.querySelector('[data-slot="badge-label"]');
                const [tempo, key] = card.querySelectorAll('.profile-mix > div');
                const title = card.querySelector('.track-title').getBoundingClientRect();
                const badge = tag.getBoundingClientRect();
                const activity = card.querySelector('.profile-track-activity').getBoundingClientRect();
                return tempo.querySelector('dt').textContent === 'BPM:' &&
                    key.querySelector('dt').textContent === 'Key:' &&
                    label.scrollWidth <= label.clientWidth && badge.left === title.left &&
                    badge.top >= title.bottom + 8 && activity.top >= badge.bottom + 8 &&
                    tempo.getBoundingClientRect().top === key.getBoundingClientRect().top;
            }""")
        assert card.locator(".row-cover").evaluate("""el => {
            const {x, y} = el.getBoundingClientRect()
            return !!document.elementFromPoint(x+10, y+10)?.closest('.track-select')
        }""")


def test_phone_artist_and_dig_thumbnails_and_album_art(browser_page):
    width = 390
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    page.add_init_script("localStorage.setItem('crate-digger-theme', 'light')")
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
    sets = [
        {
            "kind": "set",
            "title": f"Both @ Warehouse, Portola Music Festival, United States 2026-10-{day}",
            "url": f"https://example.test/set/{day}",
            "recorded_at": f"2026-10-{day}",
        }
        for day in (22, 21, 20, 19)
    ]

    def set_layout(panel):
        page.mouse.move(0, 0)
        expect(panel.get_by_role("button", name="Sets · 4", exact=True)).to_be_visible()
        expect(panel.locator(".set-list a")).to_have_count(3)
        expect(panel.get_by_role("button", name="Show all 4")).to_be_visible()
        page.evaluate("document.fonts.ready")
        # The links can already be visible while the accordion still clips the list.
        settle(panel)
        return panel.evaluate("""panel => {
            const box = panel.getBoundingClientRect();
            const parts = [panel, ...panel.querySelectorAll(
                'button, .set-list, li, a, time'
            )];
            return parts.map(part => {
                const style = getComputedStyle(part);
                const rect = part.getBoundingClientRect();
                return [part.tagName, rect.x - box.x, rect.y - box.y, rect.width, rect.height,
                        style.backgroundColor, style.color, style.borderBottom, style.borderRadius,
                        style.fontSize, style.fontWeight, style.padding, style.textDecorationLine];
            });
        }""")

    person["genre_tags"] = ["Dance", "Tech House", "House", "Bass House"]
    data["dig"].rows[0].update(person)
    page.route("**/api/tracks/2", lambda route: route.fulfill(json={**song, "appearances": sets}))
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
                "recommendations": {
                    "items": [
                        {**song, "recommended_at": "2025-09-30", "reviewed_at": "2026-09-30"}
                    ],
                    "total": 1,
                },
                "collection": {
                    "items": [
                        {
                            **song,
                            "owned": True,
                            "genre": "Atmospheric Drum & Bass and Melodic Breakbeat",
                            "bpm": 175,
                            "musical_key": "9A",
                            "play_count": 0,
                            "last_played": "2026-09-30",
                            "date_added": "2025-11-30",
                        }
                    ],
                    "total": 1,
                },
                "tracklists": {"items": sets, "total": len(sets)},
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
                        "sets": sets,
                        "set_count": len(sets),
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

    def check_portrait(card):
        portrait = card.locator(".person-card-image")
        expect(portrait).to_have_attribute("data-artwork", "ready")
        expect(portrait).to_have_attribute("data-face-aware", "true")
        expect(portrait).not_to_have_css("mask-image", "none")
        bounds = portrait.bounding_box()
        assert bounds["height"] == 92
        identity = card.locator(".portrait-card-identity")
        assert bounds["width"] == identity.bounding_box()["width"] + 16
        expect(identity.locator(".portrait-card-name")).to_have_css("color", "rgb(24, 31, 44)")
        fade = identity.evaluate("el => getComputedStyle(el, '::before').backgroundImage")
        assert "linear-gradient" in fade and "rgba(0, 0, 0, 0.72)" not in fade
        expect(card.get_by_role("list", name="Genres")).to_be_visible()
        return bounds

    page.get_by_role("button", name="Artists", exact=True).click()
    directory = check_portrait(page.locator(".person-row").first)
    check_phone_brand(page)
    page.get_by_role("button", name="Both", exact=True).click()
    for section in ("recommendations", "collection"):
        row = page.locator(f".profile-section-{section} .phone-song").first
        check_thumbnail(row.locator(".row-cover"))
        expect(row.locator(".profile-track-activity").locator("dt, dd")).to_have_text(
            ["Recommended", "30 Sept 2025", "Reviewed", "30 Sept 2026"]
            if section == "recommendations"
            else ["Plays", "0", "Last played", "30 Sept 2026", "Added", "30 Nov 2025"]
        )
        _check_phone_row(page, row, section=section)
    profile_sets = set_layout(page.locator(".profile-section-tracklists"))
    # Hold an uncached portrait so we see the loading state in both places.
    pending = []
    photo = "https://resources.tidal.com/next.jpg"
    data["dig"].rows[0]["artwork"] = [{**artwork[0], "url": photo}]
    page.route(photo, lambda route: pending.append(route))
    page.get_by_role("button", name="New Dig", exact=True).click()
    portrait = page.locator(".dig-selector .person-card-image").first
    identity = page.locator(".dig-selector .portrait-card-identity").first
    for image in (portrait, page.locator(".dig-mural-portrait").first):
        expect(image.locator(".artwork-spinner")).to_be_visible()
        expect(image.locator(".artwork-fallback")).to_be_hidden()
    assert identity.evaluate("el => getComputedStyle(el, '::before').backgroundImage") == "none"
    loading = portrait.bounding_box()
    page.unroute(photo)
    for route in pending:
        route.fallback()
    deck = check_portrait(page.locator(".dig-selector").first)
    assert deck == loading
    assert all(deck[key] == directory[key] for key in ("x", "width", "height"))
    # Expanding from phone to a desktop with a wide sidebar leaves a narrow deck.
    # The sets must stay beside the photo, clear of the face and artist name.
    card = page.locator(".dig-selector").first
    prepared = data["dig"].rows[0]["sets"][0]
    link = card.get_by_role("link", name=prepared["title"], exact=True)
    expect(link).to_be_visible()
    for desktop_width in (1036, 860):
        page.set_viewport_size({"width": desktop_width, "height": 898})
        prepared_sets = card.locator(".dig-selector-sets")
        expect(prepared_sets).to_be_visible()
        expect(link).to_be_visible()
        expect(link).to_have_attribute("href", prepared["url"])
        expect(portrait).to_have_attribute("data-face-aware", "true")
        photo = portrait.bounding_box()
        name = card.locator(".dig-person-name").bounding_box()
        metadata = prepared_sets.bounding_box()
        assert name["x"] + name["width"] < metadata["x"]
        assert metadata["x"] >= photo["x"] + photo["width"] * 0.7
        assert name["y"] > photo["y"] + photo["height"] / 2
        tags = card.locator(".dig-selector-genres").bounding_box()
        controls = card.locator(".review-actions").bounding_box()
        assert tags["x"] + tags["width"] < controls["x"]
        assert tags["y"] == controls["y"]
        assert abs(metadata["x"] + metadata["width"] - controls["x"] - controls["width"]) < 1
        assert link.bounding_box()["width"] == metadata["width"]
    page.set_viewport_size({"width": width, "height": 1000})
    expect(card.locator(".portrait-card-identity")).to_be_visible()
    expect(link).to_be_visible()
    page.get_by_role("tab", name="History", exact=True).click()
    history = page.locator(".dig-history-person").first
    # Only On Deck has a batch summary between search and the first portrait.
    assert check_portrait(history) == directory
    expect(history.locator(".portrait-card-summary")).to_contain_text("1 track")
    history.get_by_role("button", name="Show", exact=False).click()
    expect(page.get_by_role("dialog", name="More genres")).to_contain_text("Bass House")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="View last dig for Both", exact=True).click()
    check_thumbnail(page.locator(".dig-track .row-cover").first)
    _check_phone_row(page, page.locator(".dig-track .phone-song").first)
    page.get_by_role("button", name="Sets · 4").click()
    assert set_layout(page.locator(".checked-sets")) == profile_sets
    page.get_by_role("button", name="Track details: Shared album").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    check_phone_brand(page.get_by_role("main", name="Track details"))
    assert set_layout(page.locator(".fact-section")) == profile_sets
    page.go_back()
    expect(page.get_by_role("region", name="Last dig")).to_be_visible()
    expect(page.get_by_role("button", name="Track details: Shared album")).to_be_focused()
    page.go_back()
    expect(page.get_by_role("button", name="View last dig for Both")).to_be_focused()
