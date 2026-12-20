"""Real owner HTTP flow rendered at desktop and phone widths, with no external traffic."""

from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import expect
from web_helpers import check_phone_brand, fulfil_web_asset, fulfil_web_response

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.interfaces.api.app import create_app

PASSWORD = "browser fixture password"


def test_phone_autofill_matches_typed_sign_in_fields(browser_page):
    page = browser_page
    page.set_viewport_size({"width": 390, "height": 844})
    page.route("**/*", fulfil_web_asset)
    page.route(
        "**/api/auth/state",
        lambda route: route.fulfill(json={"configured": True, "authenticated": False}),
    )
    page.goto("https://crate.test/")
    check_phone_brand(page, interactive=False)
    username = page.get_by_label("Username", exact=True)
    password = page.get_by_label("Password", exact=True)
    username.fill("owner")
    password.fill("fixture")

    def appearance(field):
        field.focus()
        # Chromium reports its own background-color even when the app paints over it.
        # Sample the empty end of the field, clear of text, borders and the eye button.
        box = field.bounding_box()
        assert box
        swatch = page.screenshot(
            clip={"x": box["x"] + box["width"] - 12, "y": box["y"] + 8, "width": 4, "height": 4},
            animations="disabled",
        )
        ink = field.evaluate("""input => {
            const style = getComputedStyle(input);
            return [style.webkitTextFillColor, style.caretColor];
        }""")
        return ink, swatch

    cdp = page.context.new_cdp_session(page)
    cdp.send("DOM.enable")
    cdp.send("CSS.enable")
    root = cdp.send("DOM.getDocument")["root"]["nodeId"]
    fields = cdp.send("DOM.querySelectorAll", {"nodeId": root, "selector": "input[autocomplete]"})

    # The signed-out form defaults to dark. Exercise both shared input palettes.
    for theme in ("dark", "light"):
        page.emulate_media(color_scheme=theme)
        page.evaluate("theme => document.documentElement.className = theme", theme)
        for node in fields["nodeIds"]:
            cdp.send("CSS.forcePseudoState", {"nodeId": node, "forcedPseudoClasses": []})
        expect(page.locator("input:autofill")).to_have_count(0)
        # Trigger Chromium's actual autofill CSS without saving credentials.
        typed_username = appearance(username)
        typed_password = appearance(password)
        for node in fields["nodeIds"]:
            cdp.send("CSS.forcePseudoState", {"nodeId": node, "forcedPseudoClasses": ["autofill"]})
        expect(page.locator("input:autofill")).to_have_count(2)
        assert appearance(username) == typed_username
        assert appearance(password) == typed_password
        page.get_by_role("button", name="Show password").click()
        expect(password).to_have_attribute("type", "text")
        assert appearance(password) == typed_password
        page.get_by_role("button", name="Hide password").click()
        expect(password).to_have_attribute("type", "password")


def test_owner_setup_login_security_and_cross_tab_logout(tmp_path, web_browser):
    services = Services(
        AppConfig.model_validate(
            {
                "database": {"path": str(tmp_path / "db")},
                "api": {"public_origin": "https://crate.test"},
            }
        )
    )
    app = create_app(services, token="fixture")
    context = web_browser.new_context(viewport={"width": 390, "height": 844})
    with TestClient(app, base_url="https://crate.test") as client:

        def route(route):
            url = urlsplit(route.request.url)
            assert url.netloc == "crate.test"
            client.cookies.clear()  # Only the actual browser cookie authenticates each request.
            response = client.request(
                route.request.method,
                url.path + ("?" + url.query if url.query else ""),
                headers=route.request.headers,
                content=route.request.post_data,
            )
            fulfil_web_response(route, response)

        context.route("**/*", route)
        page = context.new_page()
        page.goto("https://crate.test/?view=security")
        expect(page.get_by_role("heading", name="Set up owner")).to_be_visible()
        check_phone_brand(page, interactive=False)
        expect(page.locator('[name="password"]')).to_have_attribute("autocomplete", "new-password")
        page.get_by_label("Setup code").fill(app.state.owner_auth.setup_code())
        page.get_by_label("Username", exact=True).fill("owner")
        page.get_by_label("Password", exact=True).fill(PASSWORD)
        page.get_by_role("button", name="Show password").click()
        expect(page.get_by_label("Password", exact=True)).to_have_attribute("type", "text")
        page.get_by_role("checkbox", name="Stay signed in", exact=True).check()
        create = page.get_by_role("button", name="Create owner")
        action_fill = create.evaluate("button => getComputedStyle(button).backgroundColor")
        create.click()
        expect(page.get_by_role("heading", name="Account", exact=True, level=1)).to_be_visible()
        cookie = next(c for c in context.cookies() if c["name"] == "crate-digger-session")
        assert cookie["httpOnly"] and cookie["secure"] and cookie["sameSite"] == "Lax"
        assert cookie["expires"] > 0
        expect(page.get_by_label("Current password")).to_have_count(0)
        expect(page.get_by_text("Manage API key", exact=True)).to_have_count(0)
        check_mcp_key(page)
        page.get_by_role("button", name="Back to settings").click()
        page.get_by_role("button", name="Account", exact=True).click()
        second = context.new_page()
        second.set_viewport_size({"width": 1280, "height": 844})
        second.goto("https://crate.test/?view=security")
        expect(second.get_by_role("heading", name="Account", exact=True, level=1)).to_be_visible()
        page.get_by_role("button", name="Log out", exact=True).click()
        expect(page.get_by_role("textbox", name="Integration API key", exact=True)).to_have_count(0)
        page.get_by_role("button", name="Log out all browsers", exact=True).click()
        confirmation = page.get_by_role("dialog", name="Log out everywhere?")
        expect(confirmation).to_have_css("border-width", "0px")
        expect(confirmation.get_by_role("button")).to_have_text(["No", "Yes"])
        expect(confirmation.get_by_role("button", name="Yes")).to_have_css(
            "background-color", action_fill
        )
        confirmation.get_by_role("button", name="No", exact=True).click()
        expect(confirmation).to_have_count(0)
        expect(second.get_by_role("heading", name="Account", exact=True, level=1)).to_be_visible()
        page.get_by_role("button", name="Log out this browser", exact=True).click()
        for tab in (page, second):
            expect(tab.get_by_role("heading", name="Sign in", exact=True)).to_be_visible()
            expect(tab.get_by_role("heading", name="Account", exact=True, level=1)).to_have_count(0)
        page.get_by_label("Username", exact=True).fill("owner")
        password = page.get_by_label("Password", exact=True)
        expect(password).to_have_attribute("type", "password")
        password.fill(PASSWORD)
        username_box = page.get_by_label("Username", exact=True).bounding_box()
        password_group = page.locator('[data-slot="input-group"]').filter(has=password)
        password_box = password_group.bounding_box()
        toggle = page.get_by_role("button", name="Show password")
        toggle_box = toggle.bounding_box()
        assert username_box and password_box and toggle_box
        assert password_box["width"] == username_box["width"]
        assert toggle_box["x"] + toggle_box["width"] <= password_box["x"] + password_box["width"]
        toggle.click()
        expect(password).to_be_focused()
        assert password_group.bounding_box() == password_box
        expect(password).to_have_attribute("type", "text")
        expect(password).to_have_value(PASSWORD)
        page.get_by_role("button", name="Hide password").click()
        expect(password).to_have_attribute("type", "password")
        expect(password).to_have_attribute("autocomplete", "current-password")
        page.get_by_role("button", name="Sign in", exact=True).click()
        expect(page.get_by_role("heading", name="Account", exact=True, level=1)).to_be_visible()
        cookie = next(c for c in context.cookies() if c["name"] == "crate-digger-session")
        assert cookie["expires"] == -1

        # Account edits share the short verification window. Saving a username
        # keeps the session, whereas a new password signs both tabs out.
        page.get_by_role("button", name="Change username", exact=True).click()
        page.get_by_label("New username", exact=True).fill("second-name")
        page.get_by_label("Current password", exact=True).fill(PASSWORD)
        page.get_by_role("button", name="Save username", exact=True).click()
        expect(page.get_by_text("Username saved.", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Change username", exact=True)).to_contain_text(
            "second-name"
        )
        second.reload()
        expect(second.get_by_role("button", name="Change username", exact=True)).to_contain_text(
            "second-name"
        )
        page.get_by_role("button", name="Change password", exact=True).click()
        expect(page.get_by_label("Current password", exact=True)).to_have_count(0)
        page.get_by_label("New password", exact=True).fill(PASSWORD + "-updated")
        page.get_by_role("button", name="Save new password", exact=True).click()
        for tab in (page, second):
            expect(tab.get_by_role("heading", name="Sign in", exact=True)).to_be_visible()
        context.close()


def check_mcp_key(page):
    page.get_by_role("button", name="Back to settings").click()
    page.get_by_role("button", name="Connections", exact=True).click()
    mcp = page.get_by_role("button", name="MCP settings", exact=True)
    expect(mcp).to_have_attribute("aria-expanded", "false")
    expect(mcp).to_contain_text("API key")
    expect(mcp.locator('[data-connection-logo="mcp"]')).to_be_visible()
    check_phone_brand(page)
    mcp.click()
    current = page.get_by_label("Crate Digger password", exact=True)
    key = page.get_by_role("textbox", name="Integration API key", exact=True)
    reveal = page.get_by_role("button", name="Reveal API key", exact=True)
    current.fill("incorrect-password")
    reveal.click()
    expect(current).to_have_accessible_description("Your current password is incorrect. Try again.")
    expect(key).to_have_count(0)
    current.fill(PASSWORD)
    expect(current).to_have_attribute("aria-invalid", "false")
    reveal.click()
    expect(key).to_have_value("fixture")
    expect(key).not_to_be_editable()
    expect(page.get_by_role("button", name="Copy API key")).to_be_visible()
    page.get_by_role("button", name="Hide API key").click()
    expect(key).to_have_count(0)
    reveal.click()
    expect(key).to_have_value("fixture")
    mcp.click()
    expect(key).to_have_count(0)
    mcp.click()
    expect(current).to_have_value("")
    expect(key).to_have_count(0)
    current.fill(PASSWORD)
    reveal.click()
    expect(key).to_have_value("fixture")
    rotate = page.get_by_role("button", name="Regenerate API key", exact=True)
    rotate.click()
    confirm_key = page.get_by_role("dialog", name="Regenerate API key?")
    expect(confirm_key.get_by_role("button", name="Cancel")).to_be_focused()
    page.keyboard.press("Escape")
    expect(rotate).to_be_focused()
    expect(key).to_have_value("fixture")
    rotate.click()
    confirm_key.get_by_role("button", name="Regenerate", exact=True).click()
    expect(key).not_to_have_value("fixture")
    assert key.input_value()
