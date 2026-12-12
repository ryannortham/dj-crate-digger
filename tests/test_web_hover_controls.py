"""Hover help uses themed framework controls and remains available from the keyboard."""

from playwright.sync_api import expect
from test_web_browser import open_app


def test_icon_help_uses_theme_tokens_and_keyboard_dismissal(browser_page):
    theme = "dark"
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    page.add_init_script(f"localStorage.setItem('crate-digger-theme', '{theme}')")
    open_app(page)
    for selector, label in [
        ("#toggle-nav", "Collapse library sidebar"),
        ("#toggle-detail", "Collapse player sidebar"),
        (".player .review-up", "Like"),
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
    assert page.locator("[title], button button, a button").count() == 0
