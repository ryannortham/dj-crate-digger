"""Rows select tracks without intercepting their own controls."""

import pytest
from playwright.sync_api import expect
from test_web_review_controls import open_review_page, review_browser  # noqa: F401


@pytest.mark.parametrize("target", [".track-facts", ".latest-set", ".last-seen", None])
def test_noninteractive_row_areas_select_the_track(review_browser, target):  # noqa: F811
    page, _, reviews, _, errors = open_review_page(review_browser)
    row = page.locator(".track-row").nth(1)
    if target:
        row.locator(target).click()
    else:
        row.click(position={"x": 2, "y": 2})
    expect(page.locator("#playing strong")).to_have_text("Track 2")
    expect(page.locator("#detail-heading h2")).to_have_text("Track 2")
    assert reviews == []
    assert errors == []


def test_row_controls_and_links_do_not_change_selection(review_browser):  # noqa: F811
    page, verdicts, _, _, errors = open_review_page(review_browser)
    row = page.locator(".track-row").nth(1)
    row.get_by_role("button", name="Like Track 2", exact=True).click()
    expect(row.get_by_role("button", name="Like Track 2", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(page.locator("#playing strong")).to_have_text("Track 1")
    assert verdicts[2] == "up"
    # Exercise bubbling from a nested link, including modifier-click. Prevent
    # navigation in the fixture while proving the link receives its own action.
    row.locator(".track-facts").evaluate("""node => {
        const link = document.createElement('a');
        link.href = '#fixture-profile';
        link.innerHTML = '<span>Fixture profile</span>';
        link.addEventListener('click', event => {
            window.linkClicked = true;
            event.preventDefault();
        });
        node.replaceChildren(link);
    }""")
    row.get_by_text("Fixture profile").click()
    assert page.evaluate("window.linkClicked")
    expect(page.locator("#playing strong")).to_have_text("Track 1")
    # Without preventDefault, the semantic link guard must still protect it.
    row.locator("a").evaluate("""node => {
        const link = node.cloneNode(true);
        node.replaceWith(link);
        link.querySelector('span').dispatchEvent(new MouseEvent('click', {
            bubbles: true, ctrlKey: true, cancelable: true,
        }));
    }""")
    expect(page.locator("#playing strong")).to_have_text("Track 1")
    assert errors == []


def test_phone_row_background_opens_details(review_browser):  # noqa: F811
    page, _, _, _, errors = open_review_page(review_browser, phone=True)
    page.locator(".track-row").nth(1).click(position={"x": 2, "y": 2})
    expect(page.get_by_role("dialog", name="Now playing", exact=True)).to_be_visible()
    expect(page.locator("#detail-heading h2")).to_have_text("Track 2")
    page.locator("#close-detail").click()
    expect(page.locator('[data-track-id="2"]')).to_be_focused()
    assert errors == []
