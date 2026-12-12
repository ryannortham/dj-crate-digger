"""Settings tabs support keyboard focus at the narrowest phone width."""

from playwright.sync_api import expect
from test_web_people_tuning import mock_app


def test_settings_tabs_fit_and_keep_keyboard_navigation(browser_page):
    width = 320
    page = browser_page
    page.set_viewport_size({"width": width, "height": 945})
    mock_app(page)
    page.get_by_role("button", name="Settings", exact=True).click()
    tabs = page.get_by_role("tablist", name="Settings")
    last = tabs.get_by_role("tab").last
    last.focus()
    assert last.evaluate("""el => {
        const list = el.closest('[role=tablist]').getBoundingClientRect();
        const tab = el.getBoundingClientRect();
        return tab.height >= 28 && tab.left >= list.left - 1 && tab.right <= list.right + 1;
    }""")
    last.press("Home")
    first = tabs.get_by_role("tab").first
    expect(first).to_be_focused()
    assert first.evaluate("""el => {
        const list = el.closest('[role=tablist]').getBoundingClientRect();
        const tab = el.getBoundingClientRect();
        return tab.left >= list.left - 1 && tab.right <= list.right + 1;
    }""")
