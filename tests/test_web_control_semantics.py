"""Named settings sections and navigation at the narrowest phone width."""

from playwright.sync_api import expect
from test_web_people_tuning import mock_app
from web_helpers import check_phone_brand, check_phone_navigation


def test_settings_index_fits_and_supports_keyboard_and_back(browser_page):
    width = 320
    page = browser_page
    page.set_viewport_size({"width": width, "height": 945})
    page.add_init_script("""
        Object.defineProperty(navigator, "maxTouchPoints", {value: 5});
        Object.defineProperty(navigator, "wakeLock", {value: {request: async () => null}});
    """)
    mock_app(page)
    check_phone_navigation(page)
    check_phone_brand(page)
    settings = page.get_by_role("button", name="Settings", exact=True)
    settings.press("Enter")
    index = page.get_by_role("navigation", name="Settings sections")
    expect(page.get_by_role("heading", level=1)).to_have_text("Crate Digger")
    expect(index.get_by_role("button")).to_have_text(
        ["Account", "Appearance", "Connections", "Discovery", "Grouping", "Logs"]
    )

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
    first = index.get_by_role("button", name="Account", exact=True)
    first.focus()
    first.press("Tab")
    appearance = index.get_by_role("button", name="Appearance", exact=True)
    expect(appearance).to_be_focused()
    appearance.press("Enter")
    expect(page.get_by_role("heading", level=1)).to_have_text("Appearance")
    theme = page.get_by_role("radiogroup", name="Theme", exact=True)
    expect(theme).to_be_visible()
    expect(page.get_by_role("radiogroup", name="Accent colour", exact=True)).to_be_visible()
    check_gutters(page.locator('[data-mobile-panel="content"]:has(#theme-heading)'))
    check_gutters(page.locator('[data-mobile-panel="content"]:has(#accent-heading)'))
    wake = page.get_by_role("switch", name="Keep screen awake during playback")
    expect(wake).to_be_checked()
    wake.press("Space")
    expect(wake).not_to_be_checked()
    page.reload()
    expect(wake).not_to_be_checked()
    expect(page.get_by_role("combobox", name="Popularity")).to_have_count(0)
    page.get_by_role("button", name="Back to settings").click()
    index.get_by_role("button", name="Discovery", exact=True).click()
    expect(page.get_by_role("combobox", name="Popularity")).to_be_visible()
    expect(theme).to_have_count(0)
    discovery = page.locator('[data-mobile-panel="content"]:has(.discovery-settings)')
    check_gutters(discovery)
    expect(page.get_by_role("heading", level=1)).to_have_text("Discovery")
    expect(page.get_by_role("heading", name="Discovery", exact=True)).to_have_count(1)
    expect(page.get_by_text("Keyboard shortcuts", exact=True)).to_have_count(0)
    page.get_by_role("button", name="Back to settings").click()
    first.click()
    expect(page.get_by_role("heading", level=1)).to_have_text("Account")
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
    confirmation.get_by_role("button", name="No", exact=True).click()
    expect(confirmation).to_be_hidden()
    password.click()
    expect(page.get_by_label("New password", exact=True)).to_have_value("not-yet-saved")
    page.go_back()
    expect(index).to_be_visible()
    for title in ("Connections", "Grouping", "Logs"):
        index.get_by_role("button", name=title).click()
        expect(page.get_by_role("heading", level=1)).to_have_text(title)
        check_phone_brand(page)
        page.get_by_role("button", name="Back to settings").click()
    # Returning via the header logo should not insert a second index.
    first.click()
    expect(settings).to_have_attribute("aria-current", "page")
    expect(index).to_be_hidden()
    settings.press("Space")
    expect(index).to_be_visible()
    page.get_by_role("button", name="Back", exact=True).click()
    expect(page.locator("#tracks")).to_be_visible()

    # Arriving directly at a section has no parent index to pop.
    for view, title in (
        ("activity", "Logs"),
        ("appearance", "Appearance"),
        ("discovery", "Discovery"),
    ):
        page.goto(f"http://crate.test/?view={view}#token=fixture-only")
        expect(page.get_by_role("heading", level=1)).to_have_text(title)
        page.get_by_role("button", name="Back to settings").click()
        expect(index).to_be_visible()
        page.get_by_role("button", name="Back", exact=True).click()
        expect(page.locator("#tracks")).to_be_visible()
