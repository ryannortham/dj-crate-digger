"""Named settings sections and navigation at the narrowest phone width."""

from playwright.sync_api import expect
from test_web_people_tuning import mock_app


def test_settings_index_fits_and_supports_keyboard_and_back(browser_page):
    width = 320
    page = browser_page
    page.set_viewport_size({"width": width, "height": 945})
    mock_app(page)
    page.get_by_role("button", name="Settings", exact=True).click()
    index = page.get_by_role("navigation", name="Settings sections")
    expect(index.get_by_role("button")).to_have_count(5)
    assert index.evaluate("""list => list.scrollWidth <= list.clientWidth &&
        [...list.querySelectorAll('button')].every(tab => {
            const box = tab.getBoundingClientRect();
            return box.width >= 44 && box.height >= 44;
        })""")
    first = index.get_by_role("button", name="General")
    first.focus()
    first.press("Tab")
    expect(index.get_by_role("button", name="Connections")).to_be_focused()
    first.press("Enter")
    expect(page.get_by_role("combobox", name="Popularity")).to_be_visible()
    page.get_by_role("button", name="Back to settings").click()
    index.get_by_role("button", name="Security").click()
    expect(index).to_be_hidden()
    change = page.get_by_role("button", name="Change password", exact=True)
    expect(change).to_be_visible()
    expect(change).to_have_accessible_description(
        "Changing your password signs you out of all browsers."
    )
    assert change.evaluate("button => button.scrollWidth <= button.clientWidth")
    page.get_by_role("button", name="Log out all browsers", exact=True).click()
    confirmation = page.get_by_role("group", name="Confirm logout")
    expect(confirmation).to_be_visible()
    confirmation.get_by_role("button", name="Cancel").click()
    expect(confirmation).to_be_hidden()
    page.go_back()
    expect(index).to_be_visible()
    page.get_by_role("button", name="Back", exact=True).click()
    expect(page.locator("#tracks")).to_be_visible()
