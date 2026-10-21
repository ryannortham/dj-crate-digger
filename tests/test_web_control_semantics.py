"""Framework composition: disclosure, combobox and form accessibility contracts."""

from playwright.sync_api import expect
from test_web_browser import browser_page, open_app  # noqa: F401
from test_web_connections import integrations, open_connections
from test_web_people_tuning import mock_app


def test_tabs_and_activity_disclosure_keep_their_accessible_relationships(browser_page):  # noqa: F811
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
    trigger = page.get_by_role("button", name="Details", exact=True)
    expect(trigger).to_have_attribute("aria-expanded", "false")
    assert page.evaluate("window.navigationCount") == 1
    trigger.focus()
    trigger.press("Enter")
    trigger = page.get_by_role("button", name="Hide details", exact=True)
    expect(trigger).to_have_attribute("aria-expanded", "true")
    content_id = trigger.get_attribute("aria-controls")
    expect(trigger).to_be_focused()
    expect(page.locator(f"[id='{content_id}']")).to_contain_text("Read the collection")
    trigger.press("Space")
    expect(page.get_by_role("button", name="Details", exact=True)).to_have_attribute(
        "aria-expanded", "false"
    )
    expect(page.locator(f"[id='{content_id}']")).to_be_hidden()


def test_search_dismissal_and_reopening_preserve_combobox_keyboard_behaviour(browser_page):  # noqa: F811
    page = browser_page
    mock_app(page)
    page.get_by_role("button", name="New dig", exact=True).click()
    field = page.get_by_role("combobox", name="Add an artist or DJ")
    expect(field).to_have_attribute("aria-expanded", "false")
    field.fill("New Person")
    option = page.get_by_role("option", name="Add “New Person” anyway")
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


def test_form_controls_have_real_help_targets_and_labels(browser_page):  # noqa: F811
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
    page.get_by_label("Configure rekordbox", exact=True).click()
    expect(page.get_by_label("Database folder", exact=True)).to_have_accessible_description(
        "The folder on your server."
    )
    expect(page.get_by_role("combobox", name="Reading mode")).to_have_accessible_description(
        "Choose how much to read."
    )
    assert page.locator("[aria-describedby]").evaluate_all(r"""nodes => nodes.every(node =>
        node.getAttribute('aria-describedby').split(/\s+/).every(id => document.getElementById(id))
    )""")
    assert page.locator("button button, button a, a button, a a").count() == 0
