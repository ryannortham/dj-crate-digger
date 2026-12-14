"""Rows select tracks without intercepting their own controls."""

from playwright.sync_api import expect
from test_web_review_controls import open_review_page


def test_phone_row_background_opens_details(web_browser):
    preview = {
        "provider": "beatport",
        "label": "Beatport",
        "url": "https://www.beatport.com/track/track/7",
        "playback_mode": "preview",
    }
    page, _, _, _, errors = open_review_page(web_browser, phone=True, second_links=[preview])
    audio = page.locator("audio").element_handle()
    original = audio.evaluate("node => node.src")
    row = page.locator(".track-row").nth(1)
    selected = page.locator(".track-row.selected").first
    cover = selected.locator(".row-cover").bounding_box()
    highlight = selected.bounding_box()
    assert cover["x"] - highlight["x"] >= 8
    assert cover["y"] - highlight["y"] >= 8
    assert highlight["y"] - page.locator("main").bounding_box()["y"] >= 8
    assert cover["x"] == row.locator(".row-cover").bounding_box()["x"]
    overlay = """button => {
        const style = getComputedStyle(button);
        const icon = getComputedStyle(button.querySelector('.track-play'));
        return [style.backgroundImage, style.backgroundColor, icon.color, icon.fill];
    }"""
    listen = row.get_by_role("button", name="Play Track 2", exact=True)
    expect(listen).to_have_accessible_description("Preview")
    expect(row).not_to_contain_text("Preview")
    listen_style = listen.evaluate(overlay)
    # The rounded corner is outside the row's hit area; use its left padding.
    assert row.evaluate("node => node.scrollWidth <= node.clientWidth")
    row.click(position={"x": 2, "y": row.bounding_box()["height"] / 2})
    sheet = page.get_by_role("dialog", name="Track details", exact=True)
    expect(sheet).to_be_visible()
    expect(page.locator("#detail-heading h2")).to_have_text("Track 2")
    expect(sheet.locator(".mini-identity")).to_have_accessible_name("Now playing: Track 1")
    play = sheet.get_by_role("button", name="Play this track", exact=True)
    expect(play).to_be_enabled()
    expect(play).to_have_accessible_description("Preview")
    expect(sheet.get_by_text("Preview", exact=True)).to_have_count(0)
    bounds = play.bounding_box()
    assert bounds["width"] == bounds["height"] >= 44
    assert bounds == sheet.locator("#detail-heading .cover-card-artwork").bounding_box()
    expect(play.locator(".track-play")).to_be_visible()
    assert play.evaluate(overlay) == listen_style
    assert audio.evaluate("node => node.paused && node.src") == original
    page.locator("#close-detail").click()
    expect(page.locator('[data-track-id="2"]')).to_be_focused()
    row.get_by_role("button", name="Track details: Track 2", exact=True).tap()
    play.tap()
    expect(page.get_by_role("dialog", name="Now playing", exact=True)).to_be_visible()
    expect(page.locator("#playing strong")).to_have_text("Track 2")
    page.wait_for_function("!document.querySelector('audio').paused")
    expect(page.locator("audio")).to_have_count(1)
    assert audio.evaluate("node => node === document.querySelector('audio')")
    assert audio.evaluate("node => node.src") != original
    assert errors == []
