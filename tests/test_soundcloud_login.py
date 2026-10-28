"""NAS-friendly browser pairing, durable sessions and honest, serialised renewal."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from time import time

import httpx
import pytest

from crate_digger.integrations.soundcloud.login import ACTIVATE, login
from crate_digger.integrations.soundcloud.plugin import SoundCloudConfig
from crate_digger.integrations.soundcloud.web_session import (
    REFRESH_URL,
    WebSession,
    read_session,
    response_session,
    write_session,
)
from crate_digger.plugins import SecretRef
from crate_digger.providers.playback import PlaybackUnavailable


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.delenv("TEST_SC_DEVICE_LEGACY", raising=False)
    return SoundCloudConfig(
        auth_mode="account",
        enabled=True,
        account_token=SecretRef(env="TEST_SC_DEVICE_LEGACY"),
        session_path=tmp_path / "persistent-data" / "soundcloud-session.json",
    )


def pairing_transport(*, status="activated", session=None, sign_in_status=200):
    requests = []

    def respond(request):
        requests.append(request)
        assert request.url.host == "api-reg.soundcloud.com"
        assert request.url.params["client_id"] == "publicwebclient"
        if request.url.path == "/pairing/codes":
            assert request.method == "POST"
            device = json.loads(request.content)["device"]
            assert device["name"] == "Crate Digger" and device["type"] == "cli"
            return httpx.Response(
                201,
                json={"code": "ABC-123", "poll_token": "private-poll", "poll_interval_seconds": 1},
            )
        if request.url.path == "/pairing/codes/ABC-123":
            assert request.url.params["poll_token"] == "private-poll"
            return httpx.Response(200, json={"status": status})
        assert request.url.path == "/pairing/sign-in"
        body = json.loads(request.content)
        assert body["pairing_code"] == "ABC-123" and body["poll_token"] == "private-poll"
        return httpx.Response(
            sign_in_status,
            json={
                "session": session
                or {
                    "access_token": "private-access",
                    "refresh_token": "private-refresh",
                    "expires_in": 3600,
                }
            },
        )

    return httpx.MockTransport(respond), requests


@pytest.mark.parametrize("sign_in_status", [200, 201])
def test_browser_approval_persists_private_session_and_survives_backend_restart(
    config, sign_in_status
):
    transport, requests = pairing_transport(sign_in_status=sign_in_status)
    session = WebSession(config, transport)
    notifications, verified = [], []
    result = login(session, "publicwebclient", notifications.append, verified.append)
    assert verified == ["private-access"]
    assert ACTIVATE + "ABC-123" in notifications[0]
    assert "private-poll" not in notifications[0]
    assert result["logged_in"] and result["connection"]["connected"]
    assert "private-" not in json.dumps(result)
    saved = read_session(config.session_path)
    assert saved["access_token"] == "private-access" and saved["refresh_token"] == "private-refresh"
    assert "private-poll" not in config.session_path.read_text()
    assert config.session_path.stat().st_mode & 0o777 == 0o600
    restarted = WebSession(
        config,
        httpx.MockTransport(lambda request: pytest.fail("No network on valid saved session")),
    )
    assert restarted.token() == "private-access"
    assert restarted.identity() == session.identity()
    assert len(requests) == 3
    # Renewal credentials alone are not evidence of a successful renewal.
    assert result["connection"]["features"][1]["status"] == "unverified"


@pytest.mark.parametrize("status", ["expired", "declined", "cancelled"])
def test_declined_or_expired_device_approval_does_not_save_a_session(config, status):
    transport, requests = pairing_transport(status=status)
    with pytest.raises(PlaybackUnavailable, match="expired or was declined"):
        login(
            WebSession(config, transport),
            "publicwebclient",
            lambda message: None,
            lambda token: None,
        )
    assert len(requests) == 2 and not config.session_path.exists()


def test_failed_post_pairing_verification_preserves_previous_session(config):
    transport, _ = pairing_transport()
    session = WebSession(config, transport)
    session.save_login({"access_token": "previous"}, "publicwebclient")
    before = config.session_path.read_bytes()

    def rejected(token):
        raise PlaybackUnavailable("SoundCloud rejected the account session.")

    with pytest.raises(PlaybackUnavailable, match="rejected"):
        login(session, "publicwebclient", lambda message: None, rejected)
    assert config.session_path.read_bytes() == before


def test_pairing_poll_waits_and_has_a_bounded_deadline(config, monkeypatch):
    import crate_digger.integrations.soundcloud.login as module

    waits = []
    monkeypatch.setattr(module.time, "sleep", waits.append)
    clock = iter([0, 0, 601])
    monkeypatch.setattr(module.time, "monotonic", lambda: next(clock))
    transport, requests = pairing_transport(status="pending")
    with pytest.raises(PlaybackUnavailable, match="ten minutes"):
        login(
            WebSession(config, transport),
            "publicwebclient",
            lambda message: None,
            lambda token: None,
        )
    assert waits == [1] and len(requests) == 2


def test_pairing_refuses_redirects_and_redacts_transport_failures(config):
    for failure in (False, True):

        def respond(request, failure=failure):
            if failure:
                raise httpx.ReadTimeout(
                    "private-access private-refresh private-poll", request=request
                )
            return httpx.Response(302, headers={"Location": "https://evil.test/steal"})

        with pytest.raises(PlaybackUnavailable) as error:
            login(
                WebSession(config, httpx.MockTransport(respond)),
                "publicwebclient",
                lambda message: None,
                lambda token: None,
            )
        assert "private-" not in str(error.value) and "evil.test" not in str(error.value)


def expired_session(config, transport):
    session = WebSession(config, transport)
    session.save_login(
        {"access_token": "old-access", "refresh_token": "one-use-refresh", "expires_at": 0},
        "publicwebclient",
    )
    return session


def test_expired_token_renews_and_rotates_privately_without_invalidating_playback_leases(config):
    calls, verified = [], []

    def respond(request):
        calls.append(request)
        assert str(request.url) == REFRESH_URL and request.method == "POST"
        assert request.headers["origin"] == "https://soundcloud.com"
        assert "oauth_refresh_token=one-use-refresh" in request.headers["cookie"]
        saved = read_session(config.session_path)
        assert "refresh_token" not in saved and "access_token" not in saved
        return httpx.Response(
            200,
            json={"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 3600},
        )

    session = expired_session(config, httpx.MockTransport(respond))
    identity = session.identity()
    assert session.token(verify=verified.append) == "new-access"
    assert verified == ["new-access"]
    assert session.identity() == identity
    assert WebSession(config).token() == "new-access"
    assert read_session(config.session_path)["refresh_token"] == "new-refresh"
    assert session.status()["features"][1]["status"] == "verified"
    assert len(calls) == 1


def test_cookie_based_renewal_response_is_supported_without_exposing_the_cookie_jar(config):
    response = httpx.Response(
        200,
        request=httpx.Request("POST", REFRESH_URL),
        headers=[
            ("Set-Cookie", "oauth_token=new-access; HttpOnly; Secure"),
            ("Set-Cookie", "oauth_refresh_token=new-refresh; HttpOnly; Secure"),
            ("Set-Cookie", "tracking=ignored"),
        ],
    )
    assert response_session(response) == {
        "access_token": "new-access",
        "refresh_token": "new-refresh",
    }


def test_cookie_only_renewal_does_not_keep_the_previous_tokens_expiry(config):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(
            200,
            headers=[
                ("Set-Cookie", "oauth_token=new-opaque-access; HttpOnly; Secure"),
                ("Set-Cookie", "oauth_refresh_token=new-refresh; HttpOnly; Secure"),
            ],
        )

    session = expired_session(config, httpx.MockTransport(respond))
    assert session.token() == "new-opaque-access"
    assert session.token() == "new-opaque-access"
    assert "expires_at" not in read_session(config.session_path)
    assert len(calls) == 1


@pytest.mark.parametrize("failure", ["timeout", "redirect", "rejected", "invalid-token"])
def test_failed_renewal_never_reuses_a_consumed_refresh_token_or_claims_connected(config, failure):
    calls = []

    def respond(request):
        calls.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("one-use-refresh private-upstream", request=request)
        if failure == "redirect":
            return httpx.Response(302, headers={"Location": "https://evil.test/"})
        if failure == "invalid-token":
            return httpx.Response(
                200, json={"access_token": "bad-token", "refresh_token": "bad-refresh"}
            )
        return httpx.Response(401, json={"error": "private-upstream"})

    def verify(token):
        if token == "bad-token":
            raise PlaybackUnavailable("Invalid account session.")

    session = expired_session(config, httpx.MockTransport(respond))
    with pytest.raises(PlaybackUnavailable) as error:
        session.token(verify=verify)
    assert "one-use-refresh" not in str(error.value) and "private-upstream" not in str(error.value)
    with pytest.raises(PlaybackUnavailable):
        session.token(verify=verify)
    saved = read_session(config.session_path)
    assert "refresh_token" not in saved and "access_token" not in saved
    assert not session.status()["connected"] and len(calls) == 1


def test_concurrent_playback_requests_rotate_the_refresh_token_only_once(config):
    calls = []
    barrier = threading.Barrier(4)

    def respond(request):
        calls.append(request)
        return httpx.Response(
            200,
            json={"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 3600},
        )

    transport = httpx.MockTransport(respond)
    expired_session(config, transport)

    def token(index):
        barrier.wait(timeout=5)
        return WebSession(config, transport).token()

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(token, range(4))) == ["new-access"] * 4
    assert len(calls) == 1


def test_unknown_lifetime_and_missing_refresh_material_are_reported_honestly(config):
    session = WebSession(
        config, httpx.MockTransport(lambda request: pytest.fail("No invented refresh flow"))
    )
    session.save_login({"access_token": "opaque-session"}, "publicwebclient")
    assert session.token() == "opaque-session"
    assert session.status()["features"][1]["status"] == "unsupported"
    with pytest.raises(PlaybackUnavailable, match="new account sign-in"):
        session.token(rejected="opaque-session")
    assert not session.status()["connected"]


def test_corrupt_session_is_not_advertised_as_connected(config):
    session = WebSession(config)
    session.save_login({"access_token": "saved", "expires_at": time() + 3600}, "publicwebclient")
    saved = read_session(config.session_path)
    saved["expires_at"] = "invalid"
    write_session(config.session_path, saved)
    assert not session.status()["connected"]
    with pytest.raises(PlaybackUnavailable, match="Sign in"):
        session.token()
