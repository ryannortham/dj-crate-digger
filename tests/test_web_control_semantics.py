"""Framework composition: disclosure, combobox and form accessibility contracts."""

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_connections import integrations, open_connections
from test_web_people_tuning import mock_app


def test_tabs_and_activity_disclosure_keep_their_accessible_relationships(browser_page):
    page = browser_page
    open_app(page, run_events=[{"line": "Read the collection"}])
    page.get_by_role("button", name="Settings", exact=True).click()
    for tab in page.get_by_role("tab").all():
        panel = page.locator(f"[id='{tab.get_attribute('aria-controls')}']")
        expect(panel).to_have_count(1)
        expect(panel).to_have_attribute("aria-labelledby", tab.get_attribute("id"))
    page.evaluate("""() => {
        window.navigationCount = 0;
        const push = history.pushState.bind(history);
        history.pushState = (...args) => { window.navigationCount++; return push(...args); };
    }""")
    page.get_by_role("tab", name="Activity", exact=True).click()
    trigger = page.get_by_role("button", name="Details for Dig", exact=True)
    expect(trigger).to_have_attribute("aria-expanded", "false")
    assert page.evaluate("window.navigationCount") == 1
    trigger.focus()
    trigger.press("Enter")
    trigger = page.get_by_role("button", name="Details for Dig", exact=True)
    expect(trigger).to_have_attribute("aria-expanded", "true")
    content_id = trigger.get_attribute("aria-controls")
    expect(trigger).to_be_focused()
    expect(page.locator(f"[id='{content_id}']")).to_contain_text("Read the collection")
    trigger.press("Space")
    expect(page.get_by_role("button", name="Details for Dig", exact=True)).to_have_attribute(
        "aria-expanded", "false"
    )
    expect(page.locator(f"[id='{content_id}']")).to_be_hidden()


def test_search_dismissal_and_reopening_preserve_combobox_keyboard_behaviour(browser_page):
    page = browser_page
    mock_app(page)
    page.get_by_role("button", name="New Dig", exact=True).click()
    field = page.get_by_role("combobox", name="Add an artist or DJ")
    expect(field).to_have_attribute("aria-expanded", "false")
    field.fill("New Person")
    option = page.get_by_role("option", name="Add “New Person”")
    expect(option).to_be_visible()
    expect(field).to_have_attribute("aria-expanded", "true")
    expect(page.locator(f"[id='{field.get_attribute('aria-controls')}']")).to_be_visible()
    field.press("Escape")
    expect(field).to_have_attribute("aria-expanded", "false")
    expect(option).to_be_hidden()
    field.press("Enter")
    expect(page.locator(".dig-grid .dig-person-name")).to_have_text(["Both"])
    field.press("ArrowDown")
    expect(option).to_be_visible()
    expect(field).to_have_attribute("aria-expanded", "true")
    field.press("Enter")
    expect(page.locator(".dig-grid .dig-person-name")).to_have_text(["Both", "New Person"])
    expect(field).to_have_attribute("aria-expanded", "false")
    expect(field).to_be_focused()


def test_form_controls_have_real_help_targets_and_labels(browser_page):
    page = browser_page
    data = integrations()
    data[0]["fields"].append(
        {
            "key": "mode",
            "label": "Reading mode",
            "type": "select",
            "value": "Full",
            "choices": ["Full", "Quick"],
            "help": "Choose how much to read.",
        }
    )
    open_app(page, integrations=data)
    page.get_by_role("button", name="Settings", exact=True).click()
    group = page.get_by_role("radiogroup", name="Explore")
    expect(group).to_have_accessible_description(
        "Use 20% of searches to explore less familiar artists from your collection."
    )
    open_connections(page)

    expect(page.get_by_label("Database folder", exact=True)).to_have_accessible_description("")
    expect(page.get_by_role("combobox", name="Reading mode")).to_have_accessible_description("")
    expect(page.get_by_text("The folder on your server.", exact=True)).to_have_count(0)
    expect(page.get_by_text("Choose how much to read.", exact=True)).to_have_count(0)
    assert page.locator("[aria-describedby]").evaluate_all(r"""nodes => nodes.every(node =>
        node.getAttribute('aria-describedby').split(/\s+/).every(id => document.getElementById(id))
    )""")
    assert page.locator("button button, button a, a button, a a").count() == 0


@pytest.mark.parametrize("width", [320, 1512, 2560])
def test_settings_tabs_fit_and_keep_keyboard_navigation(browser_page, width, tmp_path):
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
    page.screenshot(path=str(tmp_path / f"settings-tabs-{width}.png"))
