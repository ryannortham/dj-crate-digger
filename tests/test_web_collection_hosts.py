"""Native-host onboarding controls against an entirely local simulated host registry."""

import json

import pytest
from playwright.sync_api import expect
from test_web_browser import open_app
from test_web_connections import integrations, open_connections


@pytest.mark.parametrize("width", [1440, 390])
def test_host_test_save_and_disconnect(browser_page, width):
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    open_app(page, integrations=integrations())
    host = {
        "id": "host",
        "label": "Native laptop",
        "address": None,
        "status": "registered",
        "error": None,
        "collections": [],
        "instances": [],
        "certificate_expiring": False,
    }
    library = {
        "collection_id": "library",
        "label": "Music library",
        "available": True,
        "error": None,
    }
    calls = []

    def route(request):
        path = request.request.url.split("crate.test")[-1]
        if request.request.method == "POST":
            calls.append((path, json.loads(request.request.post_data)))
            if path.endswith("/test"):
                host["collections"] = [library]
                request.fulfill(json={"collections": [library]})
                return
            if path.endswith("/save"):
                host["status"] = "connected"
            if path.endswith("/disconnect"):
                host["status"] = "revocation_pending"
        request.fulfill(
            json={
                "hosts": [host],
                "installers": ["macos-arm64", "macos-x86_64"],
                "local_collections": [],
            }
        )

    page.route("**/api/collection-hosts**", route)
    open_connections(page)
    section = page.get_by_role("region", name="Collection hosts")
    expect(section.get_by_role("link", name="Download Mac (Apple silicon)")).to_have_attribute(
        "href", "/api/collection-hosts/installers/macos-arm64"
    )
    expect(section.get_by_role("link", name="Download Mac (Intel)")).to_be_visible()
    section.get_by_label("Address for Native laptop").fill("https://native.local:8743")
    expect(section.get_by_role("button", name="Save selected libraries")).to_be_disabled()
    section.get_by_role("button", name="Test", exact=True).click()
    section.get_by_role("checkbox").check()
    section.get_by_role("button", name="Save selected libraries").click()
    expect(section.get_by_text("Connected", exact=True)).to_be_visible()
    section.get_by_role("button", name="Disconnect", exact=True).click()
    expect(
        section.get_by_text("Disconnected · remote revocation pending", exact=True)
    ).to_be_visible()
    assert [path.rsplit("/", 1)[-1] for path, _ in calls] == ["test", "save", "disconnect"]
    assert calls[1][1] == {"address": "https://native.local:8743", "collections": ["library"]}
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
