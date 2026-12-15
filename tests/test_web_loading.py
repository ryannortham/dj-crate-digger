"""Track list and player geometry remain stable when data arrives."""

from playwright.sync_api import expect
from test_web_browser import mock_routes
from test_web_people_tuning import filter_controls


def test_track_loading_columns_and_player_identity_match_loaded_content(browser_page):
    mock_routes(browser_page)
    for width, view, playable in [(390, "reviewed", False), (2135, "queue", True)]:
        _check_track_loading(browser_page, width, view, playable)


def _check_track_loading(page, width, view, playable):
    page.set_viewport_size({"width": width, "height": 1000})
    endpoint = "**/api/queue?*" if view == "queue" else "**/api/tracks/reviewed?*"
    held = []
    page.route(endpoint, lambda route: held.append(route))
    with page.expect_request(endpoint):
        page.goto(f"http://crate.test/?view={view}")
    loading = page.get_by_role("status", name="Preparing your tracks", exact=True)
    expect(loading).to_be_visible()
    mark = page.locator(".main-panel > .page-watermark")
    expect(mark).to_have_css("opacity", "1")
    expect(mark.locator("svg")).to_have_css("opacity", "0.12")
    assert mark.evaluate("""mark => {
        const box = mark.getBoundingClientRect();
        const panel = mark.parentElement.getBoundingClientRect();
        return Math.abs(box.x + box.width / 2 - panel.x - panel.width / 2) < 1
            && Math.abs(box.y + box.height / 2 - panel.y - panel.height / 2) < 1
            && Math.abs(box.width - box.height) < 1;
    }""")
    if width != 390:
        expect(page.locator(".player-content")).to_have_css("opacity", "0")
        expect(page.locator("#detail")).to_have_css("opacity", "0")
    filters = filter_controls(page, "tracks")
    row = loading.locator(".track-row-skeleton").first
    columns = row.evaluate("el => getComputedStyle(el).gridTemplateColumns")
    row_height = row.bounding_box()["height"]
    copy = ".cover-card-copy" if width == 390 else ".track-select-skeleton"
    identity_x = row.locator(copy).bounding_box()["x"]
    identity = page.locator(".mini-text" if width == 390 else ".player .playing")
    if width == 390:
        expect(row).to_have_attribute("data-media-card", "cover")
        expect(loading.locator(".list-heading")).to_have_count(0)
        expect(page.locator(".player-slot")).to_have_attribute("data-open", "false")
    else:
        player_x = identity.bounding_box()["x"]
        player_height = page.locator(".player").bounding_box()["height"]
    player_controls = {
        selector: page.locator(f".player {selector}").bounding_box()
        for selector in (
            ()
            if width == 390
            else (
                ".transport",
                ".playback-progress",
                ".volume-control",
                "#detail-actions",
                ".player-centre",
                ".playing",
            )
        )
    }
    heading = None if width == 390 else loading.locator(".list-heading").bounding_box()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.unroute(endpoint)
    for route in held:
        route.fulfill(
            json={
                "items": [
                    {
                        "track_id": 1,
                        "artist": "Both",
                        "title": "Discovery",
                        "facts": {},
                        "links": [{"provider": "tidal", "url": "https://tidal.com/track/7"}]
                        if playable
                        else [],
                    }
                ],
                "total": 1,
            }
        )
    expect(loading).to_have_count(0)
    expect(mark).to_have_css("opacity", "0")
    expect(page.locator(".track-title strong").first).to_have_text("Discovery")
    for control in filters:
        expect(control).to_be_enabled()
    loaded = page.locator(".track-row").first
    assert loaded.evaluate("el => getComputedStyle(el).gridTemplateColumns") == columns
    assert abs(loaded.bounding_box()["height"] - row_height) < 1
    assert abs(loaded.locator(".track-select").bounding_box()["x"] - identity_x) < 1
    if width == 390:
        expect(loaded).to_have_attribute("data-media-card", "cover")
        expect(page.locator(".list-heading")).to_have_count(0)
        expect(page.locator(".mini-text")).to_have_count(0)
        expect(page.locator(".player-slot")).to_have_attribute("data-open", "false")
    else:
        expect(page.locator("#playing strong")).to_have_text("Discovery")
        assert abs(identity.bounding_box()["x"] - player_x) < 1
        assert abs(page.locator(".player").bounding_box()["height"] - player_height) < 1
    for selector, before in player_controls.items():
        after = page.locator(f".player {selector}").bounding_box()
        for dimension in ("x", "y", "width", "height"):
            assert abs(before[dimension] - after[dimension]) < 1, (selector, dimension)
    if width != 390:
        assert heading
        loaded_heading = page.locator(".list-heading").bounding_box()
        assert abs(loaded_heading["height"] - heading["height"]) < 1
