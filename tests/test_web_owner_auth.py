"""Real owner HTTP flow rendered at desktop and phone widths, with no external traffic."""

from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import expect
from web_helpers import fulfil_web_response

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.interfaces.api.app import create_app

PASSWORD = "browser fixture password"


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
        expect(page.locator('[name="password"]')).to_have_attribute("autocomplete", "new-password")
        page.get_by_label("Setup code").fill(app.state.owner_auth.setup_code())
        page.get_by_label("Username", exact=True).fill("owner")
        page.get_by_label("Password", exact=True).fill(PASSWORD)
        page.get_by_role("button", name="Show password").click()
        expect(page.get_by_label("Password", exact=True)).to_have_attribute("type", "text")
        page.get_by_role("checkbox", name="Stay signed in", exact=True).check()
        page.get_by_role("button", name="Create owner").click()
        expect(page.get_by_role("heading", name="Account", exact=True, level=2)).to_be_visible()
        cookie = next(c for c in context.cookies() if c["name"] == "crate-digger-session")
        assert cookie["httpOnly"] and cookie["secure"] and cookie["sameSite"] == "Lax"
        assert cookie["expires"] > 0
        page.get_by_label("Current password").fill(PASSWORD)
        page.get_by_role("button", name="Reveal API key").click()
        expect(page.get_by_label("Integration API key", exact=True)).to_have_value("fixture")
        page.get_by_role("button", name="Regenerate API key").click()
        expect(page.get_by_label("Integration API key", exact=True)).not_to_have_value("fixture")
        second = context.new_page()
        second.set_viewport_size({"width": 1280, "height": 844})
        second.goto("https://crate.test/?view=security")
        expect(second.get_by_role("heading", name="Security", exact=True, level=2)).to_be_visible()
        page.get_by_role("button", name="Log out all browsers", exact=True).click()
        confirmation = page.get_by_role("group", name="Confirm logout")
        expect(confirmation).to_contain_text("every browser session")
        confirmation.get_by_role("button", name="Cancel").click()
        expect(confirmation).to_have_count(0)
        expect(second.get_by_role("heading", name="Security", exact=True, level=2)).to_be_visible()
        page.get_by_role("button", name="Log out this browser", exact=True).click()
        for tab in (page, second):
            expect(tab.get_by_role("heading", name="Sign in", exact=True)).to_be_visible()
            expect(tab.get_by_role("heading", name="Security", exact=True, level=1)).to_have_count(
                0
            )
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
        expect(page.get_by_role("heading", name="Account", exact=True, level=2)).to_be_visible()
        cookie = next(c for c in context.cookies() if c["name"] == "crate-digger-session")
        assert cookie["expires"] == -1
        context.close()
