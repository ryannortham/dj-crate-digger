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
    # Artwork is fulfilled locally; playback requires an explicit Play.
    open_app(page, queue={"items": [item]})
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
    frame = page.locator(".audio-player")
    expect(frame).to_have_count(1)
    expect(frame).to_be_visible()
    expect(page.locator("#detail-heading h2")).to_be_visible()
    expect(page.locator("#detail-heading .artist")).to_be_visible()
    expect(frame.get_by_role("button", name="Play", exact=True)).to_be_visible()
    assert page.locator("audio").get_attribute("src") is None
    assert page.locator("audio").evaluate("audio => audio.volume") == 1
    expect(page.get_by_label("Volume", exact=True)).to_have_count(0)
    expect(page.locator("iframe")).to_have_count(0)
    artwork = page.locator(".hero-cover").bounding_box()
    assert 200 <= artwork["width"] <= 360
    assert abs(artwork["width"] - artwork["height"]) < 1
    if width > 850:
        main = page.locator("main").bounding_box()
        player = page.locator(".player").bounding_box()
        assert player["x"] == main["x"]
        assert player["width"] == main["width"]
        assert player["y"] == main["y"] + main["height"]
        controls = page.locator("#compact-playback").bounding_box()
        assert abs(controls["x"] + controls["width"] / 2 - player["x"] - player["width"] / 2) < 1
    else:
        assert page.locator("#detail-actions").bounding_box()["y"] >= (
            frame.bounding_box()["y"] + frame.bounding_box()["height"]
        )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if width == 390:
        expect(page.locator("#sheet-embed .audio-player")).to_have_count(1)
        expect(page.locator(".player")).to_be_hidden()
        actions = page.locator("#detail-actions").bounding_box()
        sheet = page.locator("#inspector").bounding_box()
        assert actions["y"] + actions["height"] <= sheet["y"] + sheet["height"]
        page.locator("#close-detail").click()
        expect(page.locator("#compact-playback .audio-player")).to_have_count(1)
        page.locator("#playing").click()
        expect(page.locator("#sheet-embed .audio-player")).to_have_count(1)
        page.set_viewport_size({"width": 1440, "height": 900})
        expect(page.locator("#compact-playback .audio-player")).to_have_count(1)
    else:
        expect(page.locator("#compact-playback .audio-player")).to_have_count(1)
    # Re-selecting a track retains one player.
    page.locator(".track-select").click()
    expect(page.locator(".audio-player")).to_have_count(1)


@pytest.mark.parametrize("width", [390, 900, 1136, 1440])
def test_listening_workspace_keeps_reviews_visible_and_crates_reachable(browser_page, width):  # noqa: F811
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    if width <= 850:
        page.locator(".track-select").click()
    else:
        expect(page.locator(".player")).to_be_visible()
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
        page.get_by_role("button", name="Digs", exact=True).click()
        page.get_by_role("button", name="Sunset selection", exact=True).click()
        expect(page.locator("#heading")).to_have_text("Sunset selection")
        expect(page.locator(".sidebar [data-view=crates]")).to_have_attribute(
            "aria-current", "page"
        )
        page.get_by_role("button", name="Dig activity", exact=True).click()
        expect(page.get_by_role("dialog", name="Dig activity", exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [900, 1136, 1500])
def test_sidebar_stays_stable_and_activity_preserves_selection(browser_page, width):  # noqa: F811
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    calls = open_app(page)
    expect(page.locator(".sidebar nav button")).to_have_text(["Listen", "Digs", "People"])
    sidebar = page.locator(".sidebar").bounding_box()
    page.locator(".track-select").evaluate("node => window.savedRow = node")
    page.get_by_role("button", name="Dig activity", exact=True).click()
    expect(page.get_by_role("dialog", name="Dig activity", exact=True)).to_be_visible()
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
        window.savedPlayer = document.querySelector('.audio-player');
    }""")
    page.locator(".track-select").click()
    assert page.evaluate("""() => window.savedRow === document.querySelector('.track-select') &&
        window.savedCover === document.querySelector('.hero-cover') &&
        window.savedPlayer === document.querySelector('.audio-player')""")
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


def test_panels_resize_collapse_and_restore_without_reloading_player(browser_page):  # noqa: F811
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    item = {
        "track_id": 1,
        "title": "Discovery",
        "artist": "Producer",
        "facts": {},
        "links": [{"provider": "tidal", "embed_url": "https://embed.tidal.com/tracks/7"}],
    }
    open_app(page, queue={"items": [item]})
    page.locator(".audio-player").evaluate("node => window.savedPlayer = node")
    handle = page.get_by_role("separator", name="Player width")
    initial = page.locator("#inspector").bounding_box()["width"]
    handle.focus()
    page.keyboard.press("ArrowLeft")
    assert page.locator("#inspector").bounding_box()["width"] == initial + 16
    box = page.get_by_role("separator", name="Library width").bounding_box()
    page.mouse.move(box["x"] + 4, box["y"] + 60)
    page.mouse.down()
    page.mouse.move(box["x"] + 44, box["y"] + 60)
    page.mouse.up()
    nav_width = page.locator(".sidebar").bounding_box()["width"]
    assert nav_width == 340
    for name, selector in [("nav", ".sidebar"), ("detail", "#inspector")]:
        toggle = page.locator(f"#toggle-{name}")
        assert toggle.locator("svg").count() == 1
        assert toggle.locator("xpath=ancestor::aside").count() == 1
        toggle.click()
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(toggle).to_be_visible()
        assert page.locator(selector).bounding_box()["width"] == 56
        if name == "nav":
            expect(page.get_by_role("button", name="Listen", exact=True)).to_be_visible()
            expect(page.locator(".sidebar .nav-label").first).to_be_hidden()
        else:
            expect(page.locator("#detail")).to_be_hidden()
        toggle.click()
        expect(page.locator(selector)).to_be_visible()
    assert page.locator(".audio-player").evaluate("node => node === window.savedPlayer")
    page.reload()
    expect(page.locator("#detail h2")).to_have_text("Discovery")
    assert page.locator(".sidebar").bounding_box()["width"] == nav_width
    assert page.locator("#inspector").bounding_box()["width"] == initial + 16
    page.set_viewport_size({"width": 900, "height": 900})
    for name in ["Library width", "Player width"]:
        page.get_by_role("separator", name=name).focus()
        page.keyboard.press("End")
    assert page.locator("main").bounding_box()["width"] >= 300
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#toggle-nav").click()
    page.locator("#toggle-detail").click()
    page.set_viewport_size({"width": 390, "height": 900})
    expect(page.locator(".sidebar")).to_be_visible()
    page.locator(".track-select").click()
    expect(page.locator("#inspector")).to_be_visible()


def test_review_status_has_consistent_clear_control(browser_page):  # noqa: F811
    page = browser_page
    open_app(page)
    clear = page.locator("#detail-actions").get_by_role("button", name="Clear review")
    expect(clear).to_be_disabled()
    page.locator("#detail-actions").get_by_role("button", name="Skip Discovery").click()
    expect(clear).to_be_enabled()
    expect(page.locator(".review-status .verdict")).to_have_text("Skipped")
    expect(
        page.locator("#detail-actions").get_by_role("button", name="Skip Discovery")
    ).to_have_attribute("aria-pressed", "true")
    clear.click()
    expect(clear).to_be_disabled()
    expect(page.locator(".review-status .verdict")).to_have_text("Not reviewed")


def test_collapsed_library_navigation_and_player_reopen(browser_page):  # noqa: F811
    page = browser_page
    open_app(page)
    page.locator("#toggle-nav").click()
    page.get_by_role("button", name="Digs", exact=True).click()
    expect(page.locator("#heading")).to_have_text("Digs")
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator("#heading")).to_have_text("Listen")
    page.locator("#toggle-detail").click()
    page.reload()
    expect(page.locator("#toggle-detail")).to_have_attribute("aria-expanded", "false")
    expect(page.locator("#toggle-nav")).to_have_attribute("aria-expanded", "false")
    page.get_by_role("button", name="Expand player sidebar").click()
    expect(page.locator("#detail-actions")).to_be_visible()
    page.get_by_role("button", name="Expand library sidebar").click()
    expect(page.locator(".sidebar .nav-label").first).to_be_visible()


def test_collapsed_sync_status_retains_icon_after_run(browser_page):  # noqa: F811
    page = browser_page
    open_app(page)
    page.locator("#toggle-nav").click()
    page.get_by_role("button", name="New dig", exact=True).click()
    page.get_by_role("button", name="Start dig", exact=True).click()
    expect(page.locator("#sync-status .nav-label")).to_contain_text("Complete")
    expect(page.locator("#sync-status .icon")).to_be_visible()
    expect(page.locator("#sync-status .nav-label")).to_be_hidden()
    assert page.locator("#sync-status").bounding_box()["width"] == 40
