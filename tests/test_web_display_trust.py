"""Overall trust controls over real local HTTP, with assessment calls forbidden."""

from urllib.parse import urlsplit

import pytest
from auth_helpers import OwnerClient as TestClient
from auth_helpers import create_owner_app as create_app
from conftest import FakeApi
from playwright.sync_api import expect
from test_display_trust import assessment_keys
from test_display_trust import library as library
from web_helpers import fulfil_web_response


def test_web_uses_overall_summary_and_saves_through_existing_adjustments(
    library, browser_page, monkeypatch
):
    app, api, maker, _ = library
    app.queue_list()
    calls = len(api.requests)
    keys = assessment_keys(app)

    def forbidden(*args, **kwargs):
        pytest.fail("A trust summary or control attempted an assessment")

    monkeypatch.setattr(FakeApi, "__call__", forbidden)
    page = browser_page
    page.set_viewport_size({"width": 1440, "height": 900})
    with TestClient(create_app(app, "fixture"), base_url="http://crate.test") as client:

        def route(request):
            url = urlsplit(request.request.url)
            assert url.netloc == "crate.test"
            response = client.request(
                request.request.method,
                url.path + (f"?{url.query}" if url.query else ""),
                headers=request.request.headers,
                content=request.request.post_data,
            )
            fulfil_web_response(request, response)

        page.route("**/*", route)
        page.goto("http://crate.test/?view=people#token=fixture")
        meter = page.get_by_role("meter", name="Producer affinity for Maker")
        expect(meter).to_have_attribute("aria-valuetext", "+0.11")
        page.get_by_role("button", name="Increase Producer affinity for Maker").click()
        expect(meter).to_have_attribute("aria-valuetext", "+0.21")
        expect(
            page.get_by_role("button", name="Increase Producer affinity for Maker")
        ).to_be_enabled()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.set_viewport_size({"width": 390, "height": 900})
        page.reload()
        page.get_by_role("button", name="Maker", exact=True).click()
        expect(meter).to_have_attribute("aria-valuetext", "+0.21")
        assert app.affinities_show(maker)["roles"]["producer"]["value"] == pytest.approx(0.1)
        assert assessment_keys(app) == keys
        assert len(api.requests) == calls
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
