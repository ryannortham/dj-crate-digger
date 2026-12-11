"""Artwork bounds and the single player across responsive layouts, without live media."""

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app


@pytest.mark.parametrize("width", [1440, 390])
@pytest.mark.parametrize("theme", ["dark", "light"])
def test_artwork_bounds_player_selection_and_mobile_sheet(browser_page, width, theme):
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
    expect(page.locator("#playing strong")).to_have_text("Discovery")
    row = page.locator(".row-cover")
    expected_width = 44 if width <= 850 else 48
    assert row.bounding_box()["width"] == expected_width
    expect(row.locator("img")).to_be_visible()
    page.route("https://resources.tidal.com/**", lambda r: r.abort())
    page.reload()
    expect(page.locator("#playing strong")).to_have_text("Discovery")
    expect(row.locator("img")).to_have_count(0)
    assert row.bounding_box()["width"] == expected_width
    if width <= 850:
        page.locator(".mini-identity").click()
        expect(page.locator("#sheet-detail .hero-cover")).to_have_count(1)
        page.get_by_role("button", name="Track details", exact=True).click()
        expect(page.locator("#sheet-detail .hero-cover")).to_have_count(1)
    else:
        page.locator(".track-select").click()
    frame = page.locator(".audio-player")
    expect(frame).to_have_count(1)
    expect(frame).to_be_visible()
    expect(page.locator("#detail-heading h2")).to_be_visible()
    expect(page.locator("#detail-heading p")).to_be_visible()
    expect(frame.get_by_role("button", name="Play", exact=True)).to_be_visible()
    assert page.locator("audio").get_attribute("src") is None
    assert page.locator("audio").evaluate("audio => audio.volume") == 1
    if width > 850:
        expect(page.get_by_role("slider", name="Volume", exact=True)).to_have_attribute(
            "aria-valuenow", "1"
        )
    else:
        expect(page.get_by_role("slider", name="Volume", exact=True)).to_have_count(0)
        expect(page.get_by_role("button", name="Mute", exact=True)).to_be_visible()
    tidal = page.get_by_role("link", name="Open in Tidal", exact=True)
    expect(tidal).to_be_visible()
    expect(tidal).to_have_attribute("href", "https://tidal.com/track/7")
    if width > 850:
        expect(tidal.locator("svg")).to_have_attribute("viewBox", "0 2.4 16 10.667")
    title = page.locator("#detail-heading h2" if width <= 850 else "#playing").bounding_box()
    icon = tidal.bounding_box()
    if width > 850:
        assert icon["x"] + icon["width"] <= title["x"]
    expect(
        page.locator(".hero-cover" if width <= 850 else ".player-content .player-cover")
    ).to_be_visible()
    expect(page.locator("iframe")).to_have_count(0)
    artwork = page.locator(".hero-cover").bounding_box()
    assert 200 <= artwork["width"] <= 360
    assert abs(artwork["width"] - artwork["height"]) < 1
    if width > 850:
        inspector = page.locator("#inspector").bounding_box()
        assert artwork["x"] == inspector["x"]
        assert artwork["y"] == inspector["y"]
        # Overlay scrollbars never narrow or crop the artwork.
        assert artwork["width"] == inspector["width"]
        assert artwork["width"] == page.locator(".inspector-body").evaluate(
            "node => node.clientWidth"
        )
        for selector in ["#detail-heading h2", "#detail-heading p"]:
            label = page.locator(selector).bounding_box()
            assert artwork["y"] < label["y"]
            assert label["y"] + label["height"] <= artwork["y"] + artwork["height"]
        main = page.locator("main").bounding_box()
        player = page.locator(".player").bounding_box()
        assert player["x"] == main["x"]
        assert player["width"] == main["width"]
        assert player["y"] == main["y"] + main["height"]
        assert page.locator(".player").evaluate(
            "node => getComputedStyle(node).backgroundColor === "
            "getComputedStyle(node.querySelector('.track-transition-content')).backgroundColor"
        )
        assert page.locator(".player").evaluate(
            "node => getComputedStyle(node).backgroundColor === "
            "getComputedStyle(document.querySelector('.app-shell')).backgroundColor"
        )
        expect(page.locator("main")).to_have_css("overflow-y", "auto")
        for selector in [".sidebar", ".main-panel", "aside#inspector"]:
            expect(page.locator(selector)).to_have_css("border-radius", "8px")
        assert (
            page.locator(".sidebar").bounding_box()["y"]
            == page.locator(".main-panel").bounding_box()["y"]
        )
        header = page.locator(".workspace-header").bounding_box()
        assert main["y"] == header["y"] + header["height"]
        assert inspector["y"] + inspector["height"] == player["y"] + player["height"]
        controls = page.locator("#compact-playback").bounding_box()
        assert controls["x"] >= player["x"]
        assert controls["x"] + controls["width"] <= player["x"] + player["width"]
    else:
        assert page.locator("#detail-actions").bounding_box()["y"] >= 0
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if width == 390:
        expect(page.locator("#sheet-embed .audio-player")).to_have_count(1)
        expect(page.locator(".player")).to_be_hidden()
        actions = page.locator("#detail-actions").bounding_box()
        sheet = page.locator("#inspector").bounding_box()
        assert actions["y"] + actions["height"] <= sheet["y"] + sheet["height"]
        page.locator("#close-detail").click()
        expect(page.locator(".mobile-mini .audio-player")).to_have_count(1)
        page.locator(".mini-identity").click()
        expect(page.locator("#sheet-embed .audio-player")).to_have_count(1)
        page.set_viewport_size({"width": 1440, "height": 900})
        expect(page.locator("#compact-playback .audio-player")).to_have_count(1)
    else:
        expect(page.locator("#compact-playback .audio-player")).to_have_count(1)
    # Re-selecting a track retains one player.
    page.locator(".track-select").click()
    expect(page.locator(".audio-player")).to_have_count(1)


@pytest.mark.parametrize("width", [390, 900, 1136, 1440])
def test_listening_workspace_keeps_reviews_visible_and_activity_reachable(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    if width <= 850:
        page.locator(".mini-identity").click()
    else:
        expect(page.locator(".player")).to_be_visible()
        expect(page.locator("#ask-form")).to_have_count(0)
    actions = page.locator("#detail-actions .review-actions")
    expect(actions).to_be_visible()
    page.wait_for_function(
        "document.querySelector('#detail-actions').getBoundingClientRect().bottom <= innerHeight"
    )
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.locator(".track-row").bounding_box()["height"] <= 80
    if width > 850:
        expect(page.locator(".sidebar [data-view=crates]")).to_have_count(0)
        page.get_by_role("button", name="Settings", exact=True).click()
        page.get_by_role("tab", name="Activity", exact=True).click()
        expect(page.get_by_role("heading", name="Activity", exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [900, 1136, 1500])
def test_sidebar_stays_stable_and_activity_uses_settings(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    calls = open_app(page)
    expect(page.locator(".sidebar nav button")).to_have_text(["New Dig", "Listen", "Artists"])
    nav_width = page.locator(".sidebar").bounding_box()["width"]
    page.get_by_role("button", name="Settings", exact=True).click()
    expect(page.get_by_role("radiogroup", name="Explore", exact=True)).to_be_visible()
    page.wait_for_function(
        "width => Math.abs(document.querySelector('.sidebar').getBoundingClientRect().width - width) < 1",
        arg=nav_width,
    )
    sidebar = page.locator(".sidebar").bounding_box()
    page.get_by_role("tab", name="Activity", exact=True).click()
    expect(page.locator("#heading")).to_have_text("Activity")
    assert page.locator(".sidebar").bounding_box() == sidebar
    page.get_by_role("button", name="Listen", exact=True).click()
    expect(page.locator(".track-select")).to_be_visible()
    assert calls.count(("GET", "/api/crates")) == 0


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_settings_selection_matches_library_navigation(browser_page, theme):
    page = browser_page
    page.emulate_media(reduced_motion="reduce")
    page.set_viewport_size({"width": 1440, "height": 900})
    page.add_init_script(f'localStorage.setItem("crate-digger-theme", "{theme}")')
    open_app(page)
    selected_style = """node => {
        const style = getComputedStyle(node);
        return [style.backgroundColor, style.color, style.boxShadow, style.fontWeight];
    }"""
    expected = page.locator('.sidebar [data-view="queue"]').evaluate(selected_style)
    page.get_by_role("button", name="Settings", exact=True).click()
    settings = page.locator('.sidebar [data-view="discovery"]')
    for tab in ["General", "Connections", "Activity"]:
        page.get_by_role("tab", name=tab, exact=True).click()
        expect(settings).to_have_attribute("aria-current", "page")
        expect(page.locator(".sidebar [aria-current=page]")).to_have_count(1)
        expect(settings).to_have_css("background-color", expected[0])
        assert settings.evaluate(selected_style)[1:] == expected[1:]
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.mouse.move(0, 0)
    expect(page.locator('.sidebar [data-view="dig"]')).to_have_attribute("aria-current", "page")
    expect(page.locator('.sidebar [data-view="dig"]')).to_have_css("background-color", expected[0])


@pytest.mark.parametrize("width", [390, 1440])
def test_settings_without_a_selected_track_has_no_empty_player(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    open_app(page)
    page.goto("http://crate.test/?view=discovery")
    expect(page.get_by_role("heading", name="Discovery", exact=True)).to_be_visible()
    expect(page.get_by_role("radiogroup", name="Track age", exact=True)).to_have_count(0)
    expect(page.locator(".player")).to_be_hidden()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_reselecting_track_preserves_row_artwork_and_player(browser_page):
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
def test_queue_long_names_use_two_lines_and_preserve_full_text(browser_page, width):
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
        label = page.locator(selector)
        expect(label).to_have_css(
            "white-space", "normal" if width == 390 and selector.endswith("strong") else "nowrap"
        )
        expect(label).to_have_css("text-overflow", "ellipsis")
    expect(page.locator(".track-title > span")).to_have_text(
        f"No playback · {item['artist']}" if width <= 850 else item["artist"], use_inner_text=True
    )
    assert page.locator(".track-row").bounding_box()["height"] <= (120 if width == 390 else 80)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if width == 1136:
        expect(page.locator(".column-set")).to_be_hidden()
    if width == 900:
        expect(page.locator(".column-djs")).to_be_visible()


def test_cover_recovers_using_same_image_smaller_rendition(browser_page):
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
    expect(page.locator(".track-row .row-cover")).to_have_attribute("data-artwork", "ready")
    expect(page.locator(".row-cover img")).to_have_attribute(
        "src", url.replace("320x320", "160x160")
    )
    assert set(requests) == {url, url.replace("320x320", "160x160")}


def test_panels_resize_collapse_and_restore_without_reloading_player(browser_page):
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
    page.keyboard.press("ArrowLeft", delay=100)
    page.wait_for_function(
        "document.querySelector('#inspector').getBoundingClientRect().width > " + str(initial)
    )
    box = page.get_by_role("separator", name="Library width").bounding_box()
    expected_nav_width = page.locator(".sidebar").bounding_box()["width"] + 40
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 60)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] / 2 + 40, box["y"] + 60, steps=10)
    page.mouse.up()
    nav_width = page.locator(".sidebar").bounding_box()["width"]
    page.wait_for_function(
        "Math.abs(document.querySelector('.sidebar').getBoundingClientRect().width - "
        + str(expected_nav_width)
        + ") < 1"
    )
    nav_width = page.locator(".sidebar").bounding_box()["width"]
    for name, selector in [("nav", ".sidebar"), ("detail", "#inspector")]:
        toggle = page.locator(f"#toggle-{name}")
        assert toggle.locator("svg").count() == 1
        assert toggle.locator("xpath=ancestor::aside").count() == 1
        toggle.click()
        expect(toggle).to_have_attribute("aria-expanded", "false")
        expect(toggle).to_be_visible()
        assert page.locator(selector).bounding_box()["width"] <= 64
        if name == "nav":
            expect(page.get_by_role("button", name="Listen", exact=True)).to_be_visible()
            expect(page.locator(".sidebar .nav-label").first).to_be_hidden()
        else:
            expect(page.locator("#detail")).to_be_hidden()
        toggle.click()
        expect(page.locator(selector)).to_be_visible()
    assert page.locator(".audio-player").evaluate("node => node === window.savedPlayer")
    page.reload()
    expect(page.locator("#playing strong")).to_have_text("Discovery")
    assert abs(page.locator(".sidebar").bounding_box()["width"] - nav_width) < 1
    page.wait_for_function(
        "document.querySelector('#inspector').getBoundingClientRect().width > " + str(initial)
    )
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
    page.locator(".row-details").click()
    expect(page.locator("#inspector")).to_be_visible()


def test_collapsed_library_navigation_and_player_reopen(browser_page):
    page = browser_page
    open_app(page)
    page.locator("#toggle-nav").click()
    page.get_by_role("button", name="New Dig", exact=True).click()
    expect(page.locator("#heading")).to_have_text("On Deck")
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


def test_collapsed_settings_retains_icon_after_run(browser_page):
    page = browser_page
    open_app(page)
    page.locator("#toggle-nav").click()
    page.get_by_role("button", name="New Dig", exact=True).click()
    page.get_by_role("button", name="Start dig", exact=True).click()
    settings = page.locator('.sidebar [data-view="discovery"]')
    expect(page.get_by_role("button", name="Next Dig", exact=True)).to_be_visible()
    expect(page.locator("#heading")).to_have_text("On Deck")
    expect(page.locator("#run")).to_have_count(0)
    expect(settings.locator("svg")).to_be_visible()
    expect(settings.locator(".nav-label")).to_be_hidden()
    assert settings.bounding_box()["width"] >= 40


@pytest.mark.parametrize("width", [900, 1440, 1900])
def test_settings_and_footer_controls_stay_in_place_when_panel_changes(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    item = {
        "track_id": 1,
        "title": "Discovery",
        "artist": "Producer",
        "facts": {},
        "links": [{"provider": "tidal", "url": "https://tidal.com/track/7"}],
    }
    open_app(page, queue={"items": [item]})
    expect(page.locator(".topbar")).to_have_count(0)
    brand = page.locator(".sidebar-heading .brand")
    expect(brand).to_have_accessible_name("Crate Digger")
    expect(brand).to_be_visible()
    assert page.locator(".sidebar").bounding_box()["y"] == 8
    expect(page.locator("#theme")).to_have_count(0)
    sidebar = page.locator(".sidebar").bounding_box()
    settings = page.locator('.sidebar [data-view="discovery"]').bounding_box()
    assert settings["x"] >= sidebar["x"]
    assert settings["x"] + settings["width"] <= sidebar["x"] + sidebar["width"]
    for _ in range(2):
        expect(page.locator("#inspector #detail-actions")).to_have_count(0)
        expect(page.locator(".player #detail-actions")).to_be_visible()
        assert_review_controls_fit(page)
        centre = page.locator("#compact-playback").bounding_box()
        footer = page.locator(".player").bounding_box()
        assert centre["x"] >= footer["x"]
        assert centre["x"] + centre["width"] <= footer["x"] + footer["width"]
        link = page.locator("#player-link").bounding_box()
        assert footer["x"] <= link["x"] < footer["x"] + footer["width"]
        expect(page.locator("#player-artwork")).to_have_count(0)
        page.locator("#toggle-detail").click()
        assert page.locator('.sidebar [data-view="discovery"]').bounding_box() == settings
    page.locator("#toggle-nav").click()
    expect(page.locator("#toggle-nav")).to_have_attribute("aria-expanded", "false")
    page.locator("main").hover()
    expect(brand.locator(".nav-label")).to_be_hidden()
    expect(brand.locator("svg")).to_have_css("opacity", "1")
    expect(page.locator("#theme")).to_have_count(0)
    expect(page.locator("#toggle-nav")).to_have_css("opacity", "0")
    page.locator(".sidebar").hover()
    expect(page.locator("#toggle-nav")).to_have_css("opacity", "1")
    expect(brand.locator("svg")).to_have_css("opacity", "0")
    page.locator("#toggle-nav").click()
    expect(brand.locator(".nav-label")).to_be_visible()


@pytest.mark.parametrize("width", [390, 1440])
def test_footer_links_track_to_tidal_and_credited_artists_to_local_profiles(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    item = {
        "track_id": 1,
        "title": "Discovery",
        "artist": "Producer & Collaborator",
        "links": [{"provider": "tidal", "url": "https://tidal.com/track/7"}],
        "facts": {
            "credits": [
                {
                    "name": "Producer",
                    "person_id": 7,
                    "role": "artist",
                    "artwork": [{"provider": "tidal", "external_id": "42"}],
                },
                {
                    "name": "Collaborator",
                    "person_id": 8,
                    "role": "artist",
                    "artwork": [{"provider": "tidal", "external_id": "84"}],
                },
            ]
        },
    }
    calls = open_app(page, queue={"items": [item]})
    if width == 390:
        page.locator(".mini-identity").click()
    identity = page.locator("#detail-heading" if width == 390 else "#playing")
    title = identity.get_by_role(
        "heading" if width == 390 else "button", name="Discovery", exact=True
    )
    expect(title).to_be_visible()
    expect(
        page.locator(".detail-providers a" if width == 390 else "#player-link a").first
    ).to_have_attribute("href", "https://tidal.com/track/7")
    expect(identity.locator(".player-artist")).to_have_text("Producer & Collaborator")
    for name, person_id in [("Producer", 7), ("Collaborator", 8)]:
        link = identity.get_by_role("link", name=name, exact=True)
        expect(link).to_have_attribute("href", f"?view=people&person={person_id}")
    expect(page.locator("#player-artwork")).to_have_count(0)
    assert not any(path.startswith("/api/") and "playback" in path for _, path in calls)
    page.route("**/api/people?*", lambda route: route.fulfill(json={"items": [], "total": 0}))
    page.route("**/api/prefs", lambda route: route.fulfill(json=[]))
    page.route(
        "**/api/people/7?*",
        lambda route: route.fulfill(
            json={
                "person_id": 7,
                "name": "Producer",
                "role": "producer",
                "artwork": [],
                "collection": {"items": [], "total": 0},
                "recommendations": {"items": [], "total": 0},
                "tracklists": {"items": [], "total": 0},
            }
        ),
    )
    identity.get_by_role("link", name="Producer", exact=True).click()
    expect(page).to_have_url("http://crate.test/?view=people&person=7")
    expect(page.locator(".person-profile h1")).to_have_text("Producer")


def test_footer_does_not_invent_a_local_artist_profile_without_a_person_id(browser_page):
    page = browser_page
    item = {
        "track_id": 1,
        "title": "Discovery",
        "artist": "Producer",
        "facts": {},
        "links": [{"provider": "tidal", "url": "https://tidal.com/track/7"}],
    }
    open_app(page, queue={"items": [item]})
    expect(page.locator("#playing .player-artist")).to_have_text("Producer")
    expect(page.locator("#playing .player-artist a")).to_have_count(0)


def assert_review_controls_fit(page):
    row_buttons = page.locator(".track-row").first.locator(".review-actions button")
    player_buttons = page.locator(".player .review-actions button")
    if not row_buttons.first.is_visible():
        for button in player_buttons.all():
            expect(button).to_be_visible()
        return
    for row_button, player_button in zip(row_buttons.all(), player_buttons.all(), strict=True):
        row = row_button.bounding_box()
        player = player_button.bounding_box()
        assert abs(player["x"] - row["x"]) < 1
        assert row["width"] == player["width"]


@pytest.mark.parametrize("width", [390, 1136])
@pytest.mark.parametrize("linked", [False, True])
def test_player_review_controls_keep_table_button_sizes(browser_page, width, linked):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    item = {
        "track_id": 1,
        "title": "Discovery",
        "artist": "Producer",
        "facts": {},
        "links": [{"provider": "tidal", "url": "https://tidal.com/track/7"}] if linked else [],
    }
    open_app(page, queue={"items": [item]})
    if width == 390:
        page.locator(".mini-identity").click()
        expect(page.locator("#detail-actions .review-actions")).to_be_visible()
        for action in page.locator("#detail-actions button").all():
            assert action.bounding_box()["height"] >= 44
    else:
        expect(page.locator(".player .review-actions")).to_be_visible()
    assert_review_controls_fit(page)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize(("width", "scrollbar_width"), [(390, 12), (1440, 17), (1900, 17)])
def test_player_review_layout_stays_aligned_with_the_list_scrollbar(
    browser_page,
    width,
    scrollbar_width,
):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    items = [
        {
            "track_id": i,
            "title": f"Track {i}",
            "artist": "Producer",
            "facts": {},
            "links": [{"provider": "tidal", "url": "https://tidal.com/track/7"}],
        }
        for i in range(1, 51)
    ]
    page.add_init_script(
        f"""document.addEventListener("readystatechange", () => {{
            const style = document.createElement("style");
            style.textContent = "main::-webkit-scrollbar, .player::-webkit-scrollbar {{width: {scrollbar_width}px}}";
            document.head.append(style);
        }}, {{once: true}})"""
    )
    open_app(page, queue={"items": items})
    expect(page.locator(".track-row")).to_have_count(50)
    main = page.locator("main")
    assert main.evaluate("element => element.scrollHeight > element.clientHeight")
    expect(main).to_have_css("overflow-y", "auto")
    main.hover()
    page.mouse.wheel(0, 500)
    page.wait_for_function("document.querySelector('main').scrollTop > 0")
    expect(page.locator(".track-row").first).to_have_css("border-radius", "10px")
    expect(page.locator(".track-row").first).to_have_css("border-bottom-width", "0px")
    assert main.evaluate("element => element.offsetWidth - element.clientWidth") == scrollbar_width
    assert (
        page.locator(".player").evaluate("element => element.offsetWidth - element.clientWidth")
        == 0
    )
    assert_review_controls_fit(page)
    main.evaluate("element => element.scrollTop = 600")
    assert_review_controls_fit(page)
    if width > 850:
        page.locator("#toggle-detail").click()
        assert_review_controls_fit(page)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width", [1440, 1136, 390])
def test_related_set_titles_truncate_within_the_scroll_viewport(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    title = "Selector @ a very long venue and event name " * 12
    open_app(page)
    page.route(
        "**/api/tracks/1",
        lambda route: route.fulfill(
            json={
                "track_id": 1,
                "artist": "Producer",
                "title": "Discovery",
                "facts": {},
                "appearances": [{"title": title, "kind": "set", "url": "https://example.com/set"}],
            }
        ),
    )
    page.reload()
    if width == 390:
        page.locator(".row-details").first.click()
    link = page.locator("#detail-content .appearance-event")
    expect(link).to_be_visible()
    expect(link).not_to_have_attribute("title")
    link.hover()
    expect(page.get_by_role("tooltip")).to_have_text(title)
    page.keyboard.press("Escape")
    assert link.evaluate("""el => {
        const viewport = el.closest('[data-slot="scroll-area-viewport"]');
        const style = getComputedStyle(el);
        return style.textOverflow === 'ellipsis' && style.overflowX === 'hidden'
            && el.scrollWidth > el.clientWidth
            && viewport.scrollWidth <= viewport.clientWidth
            && el.getBoundingClientRect().right <= viewport.getBoundingClientRect().right;
    }""")
