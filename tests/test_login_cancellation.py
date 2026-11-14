"""Sign-in cancellation preserves sessions and rejects late approvals."""

import json
import threading
from types import SimpleNamespace

import httpx
import pytest
from auth_helpers import create_owner_app as create_app
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from crate_digger.app import login_control
from crate_digger.app.config import AppConfig
from crate_digger.app.runner import Runner
from crate_digger.app.services import Services
from crate_digger.integrations.soundcloud.account import AccountSession
from crate_digger.integrations.soundcloud.plugin import SoundCloud
from crate_digger.integrations.soundcloud.web_session import WebSession
from crate_digger.interfaces.cli.commands import app

AUTH = {"Authorization": "Bearer fixture"}


def test_api_cancel_rejects_late_soundcloud_approval_and_preserves_previous_session(
    tmp_path, monkeypatch
):
    arrived, release = threading.Event(), threading.Event()
    calls = []

    def upstream(request):
        calls.append(request.url.path)
        if request.url.path == "/pairing/codes":
            return httpx.Response(
                201,
                json={
                    "code": "PRIVATE-CODE",
                    "poll_token": "private-poll",
                    "poll_interval_seconds": 1,
                },
            )
        assert request.url.path.startswith("/pairing/codes/")
        arrived.set()
        assert release.wait(5)
        return httpx.Response(200, json={"status": "activated"})

    original = SoundCloud.__init__
    monkeypatch.setattr(
        SoundCloud,
        "__init__",
        lambda self, config: original(self, config, httpx.MockTransport(upstream)),
    )
    monkeypatch.setattr(AccountSession, "discover_client_id", lambda self: "publicwebclient")
    monkeypatch.setattr(
        AccountSession,
        "verify_token",
        lambda *args: pytest.fail("Cancelled approval must not be exchanged"),
    )
    services = Services(
        AppConfig(
            database={"path": tmp_path / "db"},
            providers={"soundcloud": {"enabled": True, "session_path": tmp_path / "session.json"}},
        )
    )
    session = WebSession(services.config.providers["soundcloud"])
    session.save_login({"access_token": "previous-session"}, "publicwebclient")
    before = session.config.session_path.read_bytes()
    with TestClient(create_app(services, token="fixture")) as client:
        run = client.post(
            "/api/runs",
            headers=AUTH,
            json={"kind": "integrations-login", "params": {"name": "soundcloud"}},
        ).json()
        try:
            assert arrived.wait(5)
            url = f"/api/runs/{run['id']}/cancel"
            assert client.post(url).status_code == 401
            assert not services.runs_show(run["id"]).get("result")
            cancelled = client.post(url, headers=AUTH)
            assert cancelled.status_code == 200 and cancelled.json()["result"]["cancel_requested"]
        finally:
            release.set()
        with services.connection_lock("soundcloud"):
            final = client.get(f"/api/runs/{run['id']}", headers=AUTH).json()
        assert final["status"] == "done" and final["result"]["cancelled"]
        assert client.post(url, headers=AUTH).json()["result"]["cancelled"]
        tool = client.post(
            "/mcp",
            headers=AUTH | {"Accept": "application/json, text/event-stream"},
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "runs_cancel", "arguments": {"run_id": run["id"]}},
            },
        ).json()
        assert tool["result"]["structuredContent"]["result"]["cancelled"]
        assert session.config.session_path.read_bytes() == before
        assert "/pairing/sign-in" not in calls
        assert "PRIVATE-CODE" not in json.dumps(services.runs_show(run["id"]))


def test_cli_cancel_stops_tidal_before_late_tokens_are_processed(tmp_path, monkeypatch):
    arrived, release = threading.Event(), threading.Event()
    path = tmp_path / "session.json"
    path.write_text("previous session")
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"database": {"path": str(tmp_path / "db")}}))
    services = Services(
        AppConfig(database={"path": tmp_path / "db"}, providers={"tidal": {"session_path": path}})
    )

    def poll(*args, **kwargs):
        arrived.set()
        assert release.wait(5)
        return SimpleNamespace(ok=True, json=lambda: {"access_token": "late-token"})

    session = SimpleNamespace(
        get_link_login=lambda: SimpleNamespace(
            verification_uri_complete="login.test/code",
            user_code="PRIVATE-CODE",
            expires_in=60,
            device_code="device",
            interval=1,
        ),
        config=SimpleNamespace(
            api_oauth2_token="https://token.test", client_id="client", client_secret="secret"
        ),
        request_session=SimpleNamespace(post=poll),
        process_auth_token=lambda *args, **kwargs: pytest.fail("Late tokens must not be processed"),
    )
    monkeypatch.setattr("tidalapi.Session", lambda: session)
    runner = Runner(services)
    run = runner.submit("integrations-login", {"name": "tidal"})
    try:
        assert arrived.wait(5)
        result = CliRunner().invoke(
            app, ["--config", str(config_path), "runs", "cancel", str(run["id"]), "--json"]
        )
        assert result.exit_code == 0, result.stdout
        assert json.loads(result.stdout)["result"]["cancel_requested"]
    finally:
        release.set()
    with services.connection_lock("tidal"):
        assert runner.show(run["id"])["result"]["cancelled"]
    assert path.read_text() == "previous session"


def test_cancellation_after_session_commit_leaves_successful_sign_in_intact(tmp_path, monkeypatch):
    services = Services(AppConfig(database={"path": tmp_path / "db"}))
    saved, release = threading.Event(), threading.Event()

    def login(name, progress):
        with login_control.commit():
            (tmp_path / "session").write_text("new session")
        saved.set()
        assert release.wait(5)
        return {"logged_in": True}

    monkeypatch.setattr(services, "integrations_login", login)
    runner = Runner(services)
    run = runner.submit("integrations-login", {"name": "tidal"})
    try:
        assert saved.wait(5)
        result = services.runs_cancel(run["id"])
        assert result["result"]["login_committed"]
        assert not result["result"].get("cancel_requested")
    finally:
        release.set()
    with services.connection_lock("tidal"):
        assert runner.show(run["id"])["result"]["logged_in"]
    assert (tmp_path / "session").read_text() == "new session"


def test_cancel_refuses_library_work(tmp_path):
    services = Services(AppConfig(database={"path": tmp_path / "db"}))
    with services.db.connect() as conn:
        run_id = services.db.runs.start(conn, "sync", {})
    with pytest.raises(ValueError, match="Only sign-in"):
        services.runs_cancel(run_id)
