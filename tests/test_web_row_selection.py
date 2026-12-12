"""Rows select tracks without intercepting their own controls."""

from playwright.sync_api import expect
from test_web_review_controls import open_review_page


def test_phone_row_background_opens_details(web_browser):
    page, _, _, _, errors = open_review_page(web_browser, phone=True)
    row = page.locator(".track-row").nth(1)
    selected = page.locator(".track-row.selected").first
    cover = selected.locator(".row-cover").bounding_box()
    highlight = selected.bounding_box()
    assert cover["x"] - highlight["x"] >= 8
    assert cover["y"] - highlight["y"] >= 8
    assert highlight["y"] - page.locator("main").bounding_box()["y"] >= 8
    assert cover["x"] == row.locator(".row-cover").bounding_box()["x"]
    # The rounded corner is outside the row's hit area; use its left padding.
    assert row.evaluate("node => node.scrollWidth <= node.clientWidth")
    row.click(position={"x": 2, "y": row.bounding_box()["height"] / 2})
    expect(page.get_by_role("dialog", name="Track details", exact=True)).to_be_visible()
    expect(page.locator("#detail-heading h2")).to_have_text("Track 2")
    page.locator("#close-detail").click()
    expect(page.locator('[data-track-id="2"]')).to_be_focused()
    assert errors == []
