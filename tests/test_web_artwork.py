"""Artwork bounds and the single player across responsive layouts, without live media."""

import pytest
from playwright.sync_api import expect
from test_web_browser import browser_page, open_app  # noqa: F401


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("theme", ["dark", "light"])
def test_artwork_bounds_player_selection_and_mobile_sheet(browser_page, width, theme):  # noqa: F811
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    page.add_init_script(f'localStorage.setItem("crate-digger-theme", "{theme}")')
    link = {
        "provider": "tidal",
        "label": "Tidal",
        "url": "https://tidal.com/track/7",
        "artwork_url": "https://resources.tidal.com/images/missing/320x320.jpg",
        "embed_url": "https://embed.tidal.com/tracks/7",
    }
    item = {"track_id": 1, "artist": "Producer", "title": "Discovery", "facts": {}, "links": [link]}
    # External media is fulfilled locally; the test verifies our frame, not Tidal playback.
    open_app(page, queue={"items": [item]})
    page.route(
        "https://embed.tidal.com/**",
        lambda r: r.fulfill(body="<button>Play</button>", content_type="text/html"),
    )
    page.route(
        "https://resources.tidal.com/**",
        lambda r: r.fulfill(
            body='<svg xmlns="http://www.w3.org/2000/svg" width="320" height="320"><rect width="320" height="320" fill="purple"/></svg>',
            content_type="image/svg+xml",
        ),
    )
    page.reload()
    expect(page.locator("#detail h2")).to_have_text("Discovery")
    row = page.locator(".row-cover")
    expected_width = 40 if width == 390 else 32
    assert row.bounding_box()["width"] == expected_width
    expect(row.locator("img")).to_be_visible()
    page.route("https://resources.tidal.com/**", lambda r: r.abort())
    page.reload()
    expect(page.locator("#detail h2")).to_have_text("Discovery")
    expect(row.locator("img")).to_have_count(0)
    assert row.bounding_box()["width"] == expected_width
    page.locator(".track-select").click()
    frame = page.locator("iframe")
    expect(frame).to_have_count(1)
    expect(frame).to_be_visible()
    expect(page.locator("#detail-heading h2")).to_be_hidden()
    expect(page.locator("#detail-heading .artist")).to_be_hidden()
    expect(page.frame_locator("iframe").get_by_role("button", name="Play")).to_be_visible()
    assert frame.get_attribute("src") == link["embed_url"]
    assert frame.get_attribute("allow").find("encrypted-media") >= 0
    assert frame.bounding_box()["height"] == 150
    assert page.locator(".hero-cover").bounding_box()["width"] >= 280
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if width == 390:
        expect(page.locator("#sheet-embed iframe")).to_have_count(1)
        page.locator("#close-detail").click()
        expect(page.locator("iframe")).to_have_count(0)
        page.locator("#playing").click()
        expect(page.locator("#sheet-embed iframe")).to_have_count(1)
        page.set_viewport_size({"width": 1440, "height": 900})
        expect(page.locator("#desktop-embed iframe")).to_have_count(1)
    else:
        expect(page.locator("#desktop-embed iframe")).to_have_count(1)
    # Re-selecting a track retains one embed.
    page.locator(".track-select").click()
    expect(page.locator("iframe")).to_have_count(1)


@pytest.mark.parametrize("width", [390, 900, 1136, 1440])
def test_listening_workspace_keeps_reviews_visible_and_crates_reachable(browser_page, width):  # noqa: F811
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    if width <= 850:
        page.locator(".track-select").click()
    else:
        expect(page.locator(".player")).to_be_hidden()
        expect(page.locator("#ask-help")).to_be_hidden()
        page.locator("#ask").focus()
        expect(page.locator("#ask-help")).to_be_visible()
        page.locator("#heading").click()
        expect(page.locator("#ask-help")).to_be_hidden()
    actions = page.locator("#detail-actions .review-actions")
    expect(actions).to_be_visible()
    assert actions.bounding_box()["y"] + actions.bounding_box()["height"] <= 900
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.locator(".track-row").bounding_box()["height"] <= 60
    if width > 850:
        page.get_by_role("button", name="Crates", exact=True).click()
        page.get_by_role("button", name="Sunset selection", exact=True).click()
        expect(page.locator("#heading")).to_have_text("Sunset selection")
        expect(page.locator(".sidebar [data-view=crates]")).to_have_attribute(
            "aria-current", "page"
        )
        page.get_by_role("button", name="Sync status", exact=True).click()
        expect(page.get_by_role("dialog", name="Sync status", exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [900, 1136, 1500])
def test_sidebar_stays_stable_and_activity_preserves_selection(browser_page, width):  # noqa: F811
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    calls = open_app(page)
    expect(page.locator(".sidebar nav button")).to_have_text(["Queue", "Crates", "People"])
    sidebar = page.locator(".sidebar").bounding_box()
    page.locator(".track-select").evaluate("node => window.savedRow = node")
    page.get_by_role("button", name="Sync status", exact=True).click()
    expect(page.get_by_role("dialog", name="Sync status", exact=True)).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#sync-status")).to_be_focused()
    assert page.locator(".sidebar").bounding_box() == sidebar
    assert page.locator(".track-select").evaluate("node => node === window.savedRow")
    assert calls.count(("GET", "/api/crates")) == 0


def test_reselecting_track_preserves_row_artwork_and_player(browser_page):  # noqa: F811
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    item = {
        "track_id": 1,
        "artist": "Producer",
        "title": "Discovery",
        "facts": {},
        "links": [{"provider": "tidal", "embed_url": "https://embed.tidal.com/tracks/7"}],
    }
    open_app(page, queue={"items": [item]})
    expect(page.locator("#detail-content")).not_to_have_attribute("aria-busy", "true")
    page.evaluate("""() => {
        window.savedRow = document.querySelector('.track-select');
        window.savedCover = document.querySelector('.hero-cover');
        window.savedPlayer = document.querySelector('iframe');
    }""")
    page.locator(".track-select").click()
    assert page.evaluate("""() => window.savedRow === document.querySelector('.track-select') &&
        window.savedCover === document.querySelector('.hero-cover') &&
        window.savedPlayer === document.querySelector('iframe')""")
    expect(page.locator("#detail-content")).not_to_contain_text("Loading track details")


@pytest.mark.parametrize("width", [390, 900, 1136, 1440])
def test_queue_long_names_wrap_without_clipping(browser_page, width):  # noqa: F811
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    item = {
        "track_id": 1,
        "title": "Rock The Rhythm (I Like That) [feat. Luciana] (Extended Club Remix)",
        "artist": "Odd Mob & OMNOM pres. HYPERBEAM with a featured vocalist",
        "facts": {},
        "links": [],
    }
    open_app(page, queue={"items": [item]})
    expect(page.locator(".track-title strong")).to_have_text(item["title"])
    for selector in [".track-title strong", ".track-title span"]:
        assert page.locator(selector).evaluate(
            "node => node.scrollWidth <= node.clientWidth && "
            "node.scrollHeight <= node.clientHeight && "
            "getComputedStyle(node).whiteSpace === 'normal'"
        )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if width == 1136:
        expect(page.locator(".column-set")).to_be_hidden()
    if width == 900:
        expect(page.locator(".column-djs")).to_be_hidden()


def test_cover_recovers_using_same_image_smaller_rendition(browser_page):  # noqa: F811
    page = browser_page
    url = "https://resources.tidal.com/images/recover/320x320.jpg"
    item = {
        "track_id": 1,
        "artist": "Producer",
        "title": "Discovery",
        "facts": {},
        "links": [{"artwork_url": url}],
    }
    open_app(page, queue={"items": [item]})
    requests = []

    def image_route(route):
        requests.append(route.request.url)
        if route.request.url.endswith("320x320.jpg"):
            route.abort()
        else:
            route.fulfill(
                body='<svg xmlns="http://www.w3.org/2000/svg" width="160" height="160"><rect width="160" height="160" fill="purple"/></svg>',
                content_type="image/svg+xml",
            )

    page.route("https://resources.tidal.com/**", image_route)
    page.reload()
    expect(page.locator(".row-cover")).to_have_attribute("data-artwork", "ready")
    expect(page.locator(".row-cover img")).to_have_attribute(
        "src", url.replace("320x320", "160x160")
    )
    assert set(requests) == {url, url.replace("320x320", "160x160")}
