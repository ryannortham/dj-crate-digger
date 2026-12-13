"""Named settings sections and navigation at the narrowest phone width."""

from playwright.sync_api import expect
from test_web_people_tuning import mock_app
from web_helpers import check_phone_brand


def test_settings_index_fits_and_supports_keyboard_and_back(browser_page):
    width = 320
    page = browser_page
    page.set_viewport_size({"width": width, "height": 945})
    mock_app(page)
    library = page.get_by_role("navigation", name="Library")
    settings = library.get_by_role("button", name="Settings", exact=True)
    settings.click()
    index = page.get_by_role("navigation", name="Settings sections")
    expect(index.get_by_role("button")).to_have_count(5)

    # The fixed header and the scrollable body must use the same gutters,
    # including in browsers where the scrollbar would take up layout space.
    def check_gutters(content):
        check_phone_brand(page)
        assert content.evaluate("""node => {
            const header = document.querySelector('.workspace-header > header');
            const inset = parseFloat(getComputedStyle(header).paddingLeft);
            const box = node.getBoundingClientRect();
            return inset > 0 && Math.abs(box.left - inset) < 1
                && Math.abs(innerWidth - box.right - inset) < 1;
        }""")

    check_gutters(index)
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
    appearance = page.locator(".appearance-choice summary")
    appearance.press("Enter")
    expect(page.get_by_role("radiogroup", name="Appearance")).to_be_visible()
    discovery = page.locator('[data-mobile-panel="content"]:has(.discovery-settings)')
    check_gutters(discovery)
    assert appearance.evaluate("""row => {
        const body = document.querySelector('.discovery-settings').getBoundingClientRect();
        const label = row.getBoundingClientRect();
        return Math.abs(body.left - label.left) < 1 && Math.abs(body.right - label.right) < 1;
    }""")
    appearance.press("Space")
    expect(page.get_by_role("radiogroup", name="Appearance")).to_be_hidden()
    page.get_by_role("button", name="Back to settings").click()
    index.get_by_role("button", name="Account & sign-in").click()
    expect(index).to_be_hidden()
    password = page.get_by_role("button", name="Change password", exact=True)
    expect(password).to_have_attribute("aria-expanded", "false")
    check_gutters(page.locator(".owner-security"))
    expect(page.get_by_label("Current password", exact=True)).to_have_count(0)
    password.press("Enter")
    expect(password).to_have_attribute("aria-expanded", "true")
    page.get_by_label("New password", exact=True).fill("not-yet-saved")
    change = page.get_by_role("button", name="Save new password", exact=True)
    expect(change).to_be_visible()
    expect(change).to_have_accessible_description(
        "Changing your password signs you out of all browsers."
    )
    assert change.evaluate("button => button.scrollWidth <= button.clientWidth")
    sessions = page.get_by_role("button", name="Log out", exact=True)
    sessions.click()
    expect(password).to_have_attribute("aria-expanded", "false")
    page.get_by_role("button", name="Log out all browsers", exact=True).click()
    confirmation = page.get_by_role("dialog", name="Log out everywhere?")
    expect(confirmation).to_be_visible()
    confirmation.get_by_role("button", name="Cancel").click()
    expect(confirmation).to_be_hidden()
    password.click()
    expect(page.get_by_label("New password", exact=True)).to_have_value("not-yet-saved")
    page.go_back()
    expect(index).to_be_visible()
    for title in ("Connections", "Grouping", "Activity"):
        index.get_by_role("button", name=title).click()
        expect(page.get_by_role("heading", level=1)).to_have_text(title)
        check_phone_brand(page)
        page.get_by_role("button", name="Back to settings").click()
    # Returning via the selected bottom tab should not insert a second index.
    first.click()
    expect(settings).to_have_attribute("aria-current", "page")
    expect(index).to_be_hidden()
    settings.click()
    expect(index).to_be_visible()
    page.get_by_role("button", name="Back", exact=True).click()
    expect(page.locator("#tracks")).to_be_visible()

    # Arriving directly at a section has no parent index to pop.
    page.goto("http://crate.test/?view=discovery#token=fixture-only")
    page.get_by_role("button", name="Back to settings").click()
    expect(index).to_be_visible()
    page.get_by_role("button", name="Back", exact=True).click()
    expect(page.locator("#tracks")).to_be_visible()
