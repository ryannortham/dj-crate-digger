"""Hover help uses themed framework controls and remains available from the keyboard."""

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_playback import item
from test_web_review_controls import open_review_page


def test_track_row_spacing_and_hover_play_icon(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 1900, "height": 1000})
    unavailable = {**item(2), "links": []}
    open_app(page, queue={"items": [item(), unavailable]})
    row = page.locator(".track-row").first
    heading = page.locator(".list-heading").bounding_box()
    bounds = row.bounding_box()
    assert bounds["y"] - heading["y"] - heading["height"] == 8
    number = row.locator(".track-number")
    assert number.bounding_box()["width"] == 32
    page.mouse.move(0, 0)
    expect(row.locator(".track-position")).to_have_css("opacity", "1")
    expect(row.locator(".track-play")).to_have_css("opacity", "0")
    row.hover()
    expect(row.locator(".track-position")).to_have_css("opacity", "0")
    expect(row.locator(".track-play")).to_have_css("opacity", "1")
    unavailable_number = page.locator(".track-row").nth(1).locator(".track-number")
    unavailable_number.hover()
    expect(unavailable_number).to_have_text("2")
    expect(unavailable_number).to_have_css("opacity", "1")
    for property in ("color", "font-size", "font-weight"):
        assert unavailable_number.evaluate(
            "(node, property) => getComputedStyle(node).getPropertyValue(property)", property
        ) == number.evaluate(
            "(node, property) => getComputedStyle(node).getPropertyValue(property)", property
        )
    assert row.bounding_box() == bounds
    page.mouse.move(0, 0)
    row.locator(".track-select").focus()
    expect(row.locator(".track-play")).to_have_css("opacity", "1")


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_icon_help_uses_theme_tokens_and_keyboard_dismissal(browser_page, theme):
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    page.add_init_script(f"localStorage.setItem('crate-digger-theme', '{theme}')")
    open_app(page)
    for selector, label in [
        ("#theme", "Dark theme" if theme == "light" else "Light theme"),
        ("#toggle-nav", "Collapse library sidebar"),
        ("#toggle-detail", "Collapse player sidebar"),
        (".track-row .review-up", "Like"),
    ]:
        control = page.locator(selector)
        control.focus()
        tooltip = page.get_by_role("tooltip")
        expect(tooltip).to_have_text(label)
        expect(control).to_have_accessible_description(label)
        assert control.evaluate("node => getComputedStyle(node).boxShadow") != "none"
        assert page.locator('[data-slot="tooltip-content"]').evaluate("""node => {
            const styles = getComputedStyle(node);
            const token = document.createElement('div');
            token.style.backgroundColor = 'var(--popover)';
            document.body.append(token);
            const matches = styles.backgroundColor === getComputedStyle(token).backgroundColor;
            token.remove();
            return matches;
        }""")
        control.press("Escape")
        expect(tooltip).to_be_hidden()
        expect(control).to_be_focused()
    assert page.locator("button[title], a[title], button button, a button").count() == 0


def test_review_hover_changes_to_undo_and_provider_link_keeps_semantics(web_browser):
    page, _, reviews, _, errors = open_review_page(web_browser)
    like = page.locator(".track-row").first.get_by_role("button", name="Like Track 1", exact=True)
    like.click()
    expect(like).to_have_attribute("aria-pressed", "true")
    page.mouse.move(0, 0)
    like.hover()
    expect(page.get_by_role("tooltip")).to_have_text("Undo like")
    like.click()
    expect(like).to_have_attribute("aria-pressed", "false")
    expect(page.get_by_role("tooltip")).to_be_hidden()
    assert [review[1] for review in reviews] == ["up", "clear"]
    link = page.get_by_role("link", name="Open in Tidal", exact=True)
    link.focus()
    expect(page.get_by_role("tooltip")).to_have_text("Open in Tidal")
    expect(link).to_have_attribute("target", "_blank")
    expect(link).to_have_attribute("rel", "noopener noreferrer")
    link.press("Escape")
    previous = page.get_by_role("button", name="Previous track", exact=True)
    expect(previous).to_be_disabled()
    previous.hover()
    expect(page.get_by_role("tooltip")).to_have_text("Previous track")
    assert errors == []
