"""The existing connection UI completes browser pairing against the real local runner."""

import json
import threading

import httpx
import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.integrations.soundcloud.account import AccountSession
from crate_digger.integrations.soundcloud.plugin import SoundCloud
from crate_digger.interfaces.api.app import create_app


@pytest.mark.parametrize("width", [1440, 390])
def test_browser_sign_in_link_and_saved_session_without_cookie_fields(
    browser_page, tmp_path, monkeypatch, width
):
    approved = threading.Event()
    verified = []

    def upstream(request):
        assert request.url.host == "api-reg.soundcloud.com"
        if request.url.path == "/pairing/codes":
            return httpx.Response(
                201,
                json={
                    "code": "BROWSER-123",
                    "poll_token": "private-poll",
                    "poll_interval_seconds": 1,
                },
            )
        if request.url.path.startswith("/pairing/codes/"):
            approved.wait(timeout=1)
            return httpx.Response(
                200, json={"status": "activated" if approved.is_set() else "pending"}
            )
        assert request.url.path == "/pairing/sign-in"
        return httpx.Response(
            200,
            json={
                "session": {
                    "access_token": "private-access",
                    "refresh_token": "private-refresh",
                    "expires_in": 3600,
                }
            },
        )

    original = SoundCloud.__init__
    monkeypatch.setattr(
        SoundCloud,
        "__init__",
        lambda self, config: original(self, config, httpx.MockTransport(upstream)),
    )
    monkeypatch.setattr(AccountSession, "discover_client_id", lambda self: "publicwebclient")
    monkeypatch.setattr(AccountSession, "verify_token", lambda self, token: verified.append(token))
    services = Services(
        AppConfig.model_validate(
            {
                "database": {"path": str(tmp_path / "db")},
                "providers": {
                    "soundcloud": {
                        "enabled": True,
                        "session_path": str(tmp_path / "data" / "session.json"),
                    }
                },
            }
        )
    )
    page = browser_page
    page.set_viewport_size({"width": width, "height": 1000})
    with TestClient(create_app(services, token="fixture")) as client:

        def route(request):
            url = request.request.url
            assert url.startswith("http://fixture.test/"), url
            if "/events" in url:
                # Polling fallback avoids buffering an SSE response in TestClient.
                request.abort()
                return
            response = client.request(
                request.request.method,
                url.removeprefix("http://fixture.test"),
                headers={
                    "Authorization": "Bearer fixture",
                    "Content-Type": request.request.headers.get("content-type", "application/json"),
                },
                content=request.request.post_data,
            )
            request.fulfill(
                status=response.status_code,
                body=response.content,
                content_type=response.headers.get("content-type"),
            )

        page.route("**/*", route)
        try:
            page.goto("http://fixture.test/?view=connections")

            row = page.get_by_role("group", name="SoundCloud", exact=True)
            for label in (
                "Account session token",
                "Upload parsing OpenAI API key",
                "Login mode",
                "Application client ID",
                "Application client secret",
            ):
                expect(row.get_by_label(label, exact=True)).to_have_count(0)
            row.get_by_role("button", name="Sign in to SoundCloud", exact=True).click()
            link = row.get_by_role("link", name="Open account connection", exact=True)
            expect(link).to_have_attribute(
                "href", "https://secure.soundcloud.com/activate/BROWSER-123"
            )
            run = services.runs_list()[0]
            assert run["kind"] == "integrations-login"
            assert "BROWSER-123" not in json.dumps(services.runs_show(run["id"]))
            approved.set()
            expect(
                row.get_by_role("button", name="Reconnect SoundCloud", exact=True)
            ).to_be_visible(timeout=10000)
            expect(link).to_have_count(0)
            assert verified == ["private-access"]
            assert services.runs_show(run["id"])["status"] == "done"
            with services.db.connect() as conn:
                stored = json.dumps(
                    [tuple(value) for value in conn.execute("SELECT * FROM run_events")]
                )
            for secret in ("BROWSER-123", "private-access", "private-refresh", "private-poll"):
                assert secret not in stored
                assert secret not in json.dumps(services.runs_show(run["id"]))
            assert "private-" not in page.locator("body").inner_text()
        finally:
            approved.set()
