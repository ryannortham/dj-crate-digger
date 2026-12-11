"""Cold-start guidance shares Settings controls and never starts a dig or provider request."""

from urllib.parse import urlsplit

import pytest
from auth_helpers import OwnerClient as TestClient
from auth_helpers import create_owner_app as create_app
from playwright.sync_api import expect
from web_helpers import fulfil_disabled_download_stream, fulfil_web_asset, fulfil_web_response

from crate_digger.app.installation import prepare, record
from crate_digger.app.services import Services


@pytest.fixture
def fresh_app(tmp_path, browser_page, monkeypatch):
    monkeypatch.setenv("CRATE_DIGGER_DATA_DIR", str(tmp_path / "data"))
    path = tmp_path / "config/settings.yaml"
    path.parent.mkdir()
    path.write_text(f"collections:\n  rekordbox:\n    db_dir: {tmp_path / 'missing-collection'}\n")
    services = Services(prepare(path))
    record(services.config)
    page = browser_page
    calls = []
    with TestClient(create_app(services, token="fixture"), base_url="http://crate.test") as client:

        def route(request):
            url = urlsplit(request.request.url)
            assert url.netloc == "crate.test"
            if url.path.startswith("/assets/"):
                fulfil_web_asset(request)
            elif url.path == "/api/downloads/events":
                fulfil_disabled_download_stream(request)
            else:
                calls.append((request.request.method, url.path))
                response = client.request(
                    request.request.method,
                    url.path + ("?" + url.query if url.query else ""),
                    headers=request.request.headers,
                    content=request.request.post_data,
                )
                fulfil_web_response(request, response)

        page.route("**/*", route)
        yield page, services, calls
        page.context.close()


@pytest.mark.parametrize("width", [390, 1440])
def test_fresh_app_opens_connections_without_preparing_a_dig(fresh_app, width):
    page, _, calls = fresh_app
    page.set_viewport_size({"width": width, "height": 1000})
    page.goto("http://crate.test/#token=fixture")
    if width == 390:
        expect(page.get_by_role("heading", name="Listen", exact=True)).to_be_visible()
        page.get_by_role("button", name="Start a dig", exact=True).click()
    expect(page.get_by_role("heading", name="Welcome to Crate Digger", exact=True)).to_be_visible()
    assert not any(method == "POST" for method, _ in calls)
    page.get_by_role("button", name="Open Connections", exact=True).click()
    checklist = page.get_by_role("region", name="Getting started", exact=True)
    expect(checklist).to_be_visible()
    expect(checklist).to_contain_text("Needs setup")
    expect(page.get_by_label("Database folder", exact=True)).to_be_visible()
    expect(page.get_by_label("API key", exact=True)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_setup_reflects_saved_settings_and_deployment_managed_credentials(fresh_app, monkeypatch):
    from crate_digger.integrations.rekordbox.plugin import Rekordbox

    page, services, _ = fresh_app
    monkeypatch.setenv(services.config.judge.active.api_key.env, "fixture-deployment-key")
    page.goto("http://crate.test/?view=connections#token=fixture")
    expect(page.get_by_label("API key", exact=True)).to_be_disabled()
    expect(page.get_by_text("Configured", exact=True)).to_be_visible()
    monkeypatch.setattr(Rekordbox, "health", lambda _: [])
    page.reload()
    expect(page.get_by_role("region", name="Getting started", exact=True)).to_have_count(0)
