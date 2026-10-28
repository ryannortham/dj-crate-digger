"""Browser → real API/runner/database → public upload match → artist profile."""

from urllib.parse import urlsplit

import httpx
import pytest
from conftest import add_set, cache_assessments, track_id
from fastapi.testclient import TestClient
from playwright.sync_api import expect
from test_api import AUTH, finished_run
from test_soundcloud_search import upload

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.integrations.soundcloud.plugin import SoundCloud
from crate_digger.interfaces.api.app import create_app


@pytest.mark.parametrize("width", [1440, 390])
def test_search_match_is_saved_and_displayed_on_profile_end_to_end(
    browser_page, tmp_path, monkeypatch, width
):
    upstream = []

    def respond(request):
        upstream.append(request)
        if request.url.host == "soundcloud.com" and request.url.path == "/":
            return httpx.Response(200, text='<script src="https://a-v2.sndcdn.com/assets/app.js">')
        if request.url.host == "a-v2.sndcdn.com":
            return httpx.Response(200, text='client_id:"' + "a" * 32 + '"')
        if request.url.host == "api-v2.soundcloud.com":
            return httpx.Response(200, json={"collection": [upload()]})
        pytest.fail(f"Unexpected upstream request: {request.url.host}")

    original = SoundCloud.__init__
    monkeypatch.setattr(
        SoundCloud,
        "__init__",
        lambda self, config: original(self, config, httpx.MockTransport(respond)),
    )
    svc = Services(
        AppConfig.model_validate(
            {
                "database": {"path": str(tmp_path / "db")},
                "providers": {
                    "tidal": {"enabled": False},
                    "soundcloud": {"enabled": True},
                },
            }
        )
    )
    add_set(svc.db, "https://test/set", ["Odd Mob"], ["Enamour - That's Just Jazz!"])
    tid = track_id(svc.db, "Enamour - That's Just Jazz!")
    cache_assessments(svc)
    with svc.db.connect() as conn:
        svc.db.links.attempt(conn, tid, "soundcloud", "unavailable")
    page = browser_page
    page.set_viewport_size({"width": width, "height": 900})
    with TestClient(create_app(svc, token="secret")) as client:
        before = client.get("/api/queue", headers=AUTH).json()
        assert before["items"][0]["links"] == []
        response = client.post(
            "/api/runs",
            headers=AUTH,
            json={"kind": "links-match", "params": {"provider": "soundcloud"}},
        )
        assert response.status_code == 202, response.text
        run = finished_run(client, response.json())
        assert run["status"] == "done", run
        with svc.db.connect() as conn:
            saved = svc.db.links.for_provider(conn, "soundcloud")[tid]
            assert saved.external_id == "7" and saved.evidence["method"] == "search"

        def bridge(route):
            request = route.request
            parsed = urlsplit(request.url)
            response = client.request(
                request.method,
                parsed.path + ("?" + parsed.query if parsed.query else ""),
                content=request.post_data_buffer,
                headers={**request.headers, **AUTH},
            )
            route.fulfill(
                status=response.status_code,
                body=response.content,
                content_type=response.headers.get("content-type"),
            )

        page.route("http://crate.test/**", bridge)
        page.route("https://**", lambda route: route.abort())
        page.goto("http://crate.test/")
        page.get_by_role("button", name="Recommendations", exact=True).click()
        expect(page.locator(".track-row")).to_contain_text("That's Just Jazz!")
        page.get_by_role("button", name="Artists", exact=True).click()
        page.get_by_role("button", name="Odd Mob", exact=True).click()
        expect(
            page.locator(".profile-recommendation").filter(has_text="That's Just Jazz!")
        ).to_be_visible()
        search_count = sum(request.url.host == "api-v2.soundcloud.com" for request in upstream)
        page.reload()
        expect(
            page.locator(".profile-recommendation").filter(has_text="That's Just Jazz!")
        ).to_be_visible()
        assert (
            sum(request.url.host == "api-v2.soundcloud.com" for request in upstream) == search_count
        )
