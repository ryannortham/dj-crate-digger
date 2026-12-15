"""Real credential lifecycle against isolated SQLite and app-managed secret files."""

import concurrent.futures
import stat
import struct
import time
from urllib.parse import urljoin

import pytest
from fastapi.testclient import TestClient

from crate_digger.app.auth import InstanceKey, OwnerAuth, digest
from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.interfaces.api.app import create_app

PASSWORD = "fixture password long enough"
ORIGIN = "http://localhost"


@pytest.fixture
def owner_app(tmp_path):
    services = Services(
        AppConfig.model_validate(
            {
                "database": {"path": str(tmp_path / "db")},
                "api": {"development": True, "public_origin": ORIGIN},
            }
        )
    )
    app = create_app(services, token="legacy")
    with TestClient(app, base_url=ORIGIN) as client:
        yield services, app, client


def bootstrap(client, auth, *, remember=False):
    csrf = client.get("/api/auth/state").json()["csrf"]
    response = client.post(
        "/api/auth/setup",
        headers={"Origin": ORIGIN, "X-CSRF-Token": csrf},
        json={
            "code": auth.setup_code(),
            "username": "owner",
            "password": PASSWORD,
            "remember": remember,
        },
    )
    assert response.status_code == 200, response.text
    return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf"]}


def test_android_launch_assets_are_public_before_sign_in(owner_app):
    _, _, client = owner_app
    path = "/assets/app.webmanifest"
    assert f'rel="manifest" href="{path}"' in client.get("/").text
    response = client.get(path)
    assert response.headers["content-type"].startswith("application/manifest+json")
    manifest = response.json()
    assert manifest["display"] == "standalone"
    assert manifest["id"] == manifest["start_url"] == manifest["scope"] == "/"
    sizes = set()
    for icon in manifest["icons"]:
        image = client.get(urljoin(path, icon["src"]))
        assert image.headers["content-type"] == icon["type"] == "image/png"
        assert image.content.startswith(b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", image.content[16:24])
        assert icon["sizes"] == f"{width}x{height}"
        sizes.add((icon.get("purpose", "any"), width, height))
    assert {("any", 192, 192), ("any", 512, 512), ("maskable", 512, 512)} <= sizes


def test_shell_does_not_authenticate_and_setup_is_single_use(owner_app):
    services, app, client = owner_app
    assert "set-cookie" not in client.get("/").headers
    for path in ("/api/status", "/api/runs/1/events", "/api/tracks/1/playback", "/mcp"):
        assert client.get(path).status_code == 401
    auth = app.state.owner_auth
    code = auth.setup_code()
    csrf = client.get("/api/auth/state").json()["csrf"]
    payload = {"code": code, "username": "owner", "password": PASSWORD}
    assert client.post("/api/auth/setup", json=payload).status_code == 403
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf}
    assert (
        client.post(
            "/api/auth/setup", headers=headers | {"Origin": "https://evil.test"}, json=payload
        ).status_code
        == 403
    )
    response = client.post("/api/auth/setup", headers=headers, json=payload)
    assert response.status_code == 200
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "Max-Age" not in response.headers["set-cookie"].split(",")[0]
    assert client.get("/api/status").status_code == 200
    assert client.post("/mcp", headers={"X-Crate-Digger-Web": "1"}).status_code == 401
    with pytest.raises(ValueError):
        auth.setup(code, "another", PASSWORD)
    with services.db.read() as conn:
        stored = str([tuple(row) for row in conn.execute("SELECT * FROM auth_owner")])
        sessions = str([tuple(row) for row in conn.execute("SELECT * FROM auth_sessions")])
    assert PASSWORD not in stored and "$argon2id$" in stored
    assert client.cookies.get("crate-digger-session") not in sessions


def test_owner_security_and_key_rotation_survive_restart(owner_app):
    services, app, client = owner_app
    headers = bootstrap(client, app.state.owner_auth, remember=True)
    old_cookie = client.cookies.get("crate-digger-session")
    assert client.post("/api/auth/key/reveal", headers=headers).status_code == 403
    assert (
        client.post("/api/auth/verify", headers=headers, json={"password": PASSWORD}).status_code
        == 200
    )
    assert client.post("/api/auth/key/reveal", headers=headers).json()["key"] == "legacy"
    new = client.post("/api/auth/key/rotate", headers=headers).json()["key"]
    assert new != "legacy"
    client.cookies.clear()
    assert client.get("/api/status", headers={"Authorization": "Bearer legacy"}).status_code == 401
    assert client.get("/api/status", headers={"Authorization": "Bearer " + new}).status_code == 200
    assert (
        client.post("/api/auth/key/reveal", headers={"Authorization": "Bearer " + new}).status_code
        == 401
    )
    restarted = create_app(services, token="legacy")
    with TestClient(restarted, base_url=ORIGIN) as other:
        other.cookies.set("crate-digger-session", old_cookie)
        assert other.get("/api/status").status_code == 200
        assert restarted.state.instance_key.reveal() == new
    assert stat.S_IMODE(app.state.instance_key.path.stat().st_mode) == 0o600


def test_key_write_failure_preserves_active_key(owner_app, monkeypatch):
    _, app, _ = owner_app

    def fail(*args):
        raise OSError("read-only filesystem")

    monkeypatch.setattr("crate_digger.app.auth.os.replace", fail)
    with pytest.raises(OSError):
        app.state.instance_key.rotate()
    assert app.state.instance_key.verify("Bearer legacy")


def test_reset_revokes_all_sessions_and_password(owner_app):
    _, app, client = owner_app
    auth = app.state.owner_auth
    headers = bootstrap(client, auth)
    second = auth.login(True)
    assert (
        client.patch("/api/auth/owner", headers=headers, json={"username": "new"}).status_code
        == 403
    )
    assert (
        client.post("/api/auth/verify", headers=headers, json={"password": PASSWORD}).status_code
        == 200
    )
    assert (
        client.patch("/api/auth/owner", headers=headers, json={"username": "new"}).status_code
        == 200
    )
    assert (
        client.patch(
            "/api/auth/owner", headers=headers, json={"password": "replacement password"}
        ).status_code
        == 200
    )
    assert auth.session(second) is None
    assert client.get("/api/status").status_code == 401
    assert not auth.verify("new", PASSWORD)
    assert auth.verify("new", "replacement password")


def test_expiry_throttle_setup_races_and_fixed_lifetime(owner_app, monkeypatch):
    services, app, _ = owner_app
    auth = app.state.owner_auth
    code = auth.setup_code()

    def claim():
        try:
            auth.setup(code, "owner", PASSWORD)
            return True
        except ValueError:
            return False

    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(lambda _: claim(), range(2))) == 1
    now = time.time()
    raw = auth.login(False)
    assert now + 43199 < auth.session(raw)["expires"] < now + 43201
    remembered = auth.login(True)
    assert now + 30 * 86400 - 1 < auth.session(remembered)["expires"]
    for _ in range(10):
        assert auth.throttle("client", "owner")
    assert not auth.throttle("client", "owner")
    monkeypatch.setattr("crate_digger.app.auth.time.time", lambda: now + 43202)
    assert auth.session(raw) is None
    assert auth.throttle("client", "owner")
    with services.db.read() as conn:
        assert (
            conn.execute(
                "SELECT expires FROM auth_sessions WHERE verifier=?", (digest(raw),)
            ).fetchone()[0]
            < now + 43201
        )


def test_origin_validation_and_proxy_headers(owner_app):
    _, app, client = owner_app
    headers = bootstrap(client, app.state.owner_auth)
    assert (
        client.patch(
            "/api/settings", json={"freshness_half_life_days": 25}, headers={"Origin": ORIGIN}
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/auth/logout",
            headers=headers
            | {
                "Origin": "https://evil.test",
                "X-Forwarded-Host": "localhost",
                "X-Forwarded-Proto": "https",
            },
        ).status_code
        == 403
    )
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/status").status_code == 401


def test_expired_and_replaced_setup_codes(owner_app, monkeypatch):
    _, app, _ = owner_app
    auth = app.state.owner_auth
    code = auth.setup_code()
    replacement = auth.setup_code()
    with pytest.raises(ValueError):
        auth.setup(code, "owner", PASSWORD)
    now = time.time()
    monkeypatch.setattr("crate_digger.app.auth.time.time", lambda: now + 901)
    with pytest.raises(ValueError):
        auth.setup(replacement, "owner", PASSWORD)


def test_missing_managed_key_never_reimports_legacy(owner_app):
    services, app, _ = owner_app
    app.state.instance_key.path.unlink()
    with pytest.raises(RuntimeError, match="missing"):
        InstanceKey(services.db, "legacy")


@pytest.mark.parametrize("credential", ["browser", "integration"])
def test_idle_stream_closes_after_revocation(owner_app, monkeypatch, credential):
    import anyio

    from crate_digger.interfaces.api.auth import AuthMiddleware

    services, app, client = owner_app
    bootstrap(client, app.state.owner_auth)
    raw = client.cookies.get("crate-digger-session")
    monkeypatch.setattr("crate_digger.interfaces.api.auth.REVOCATION_INTERVAL", 0.01)
    closed = []
    messages = []

    async def run():
        started = anyio.Event()

        async def stream(scope, receive, send):
            try:
                await send({"type": "http.response.start", "status": 200, "headers": []})
                started.set()
                await anyio.sleep_forever()
            finally:
                closed.append(True)

        async def receive():
            await anyio.sleep_forever()

        async def send(message):
            messages.append(message)

        middleware = AuthMiddleware(
            stream, app.state.owner_auth, app.state.instance_key, services.config.api
        )
        headers = (
            [(b"cookie", ("crate-digger-session=" + raw).encode())]
            if credential == "browser"
            else [(b"authorization", b"Bearer legacy")]
        )
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/api/runs/1/events",
            "headers": headers,
            "scheme": "http",
            "server": ("localhost", 80),
            "query_string": b"",
        }
        async with anyio.create_task_group() as group:
            group.start_soon(middleware, scope, receive, send)
            await started.wait()
            if credential == "browser":
                app.state.owner_auth.logout(raw)
            else:
                app.state.instance_key.rotate()

    anyio.run(run)
    assert closed == [True]
    assert messages[-1] == {"type": "http.response.body", "body": b"", "more_body": False}


def test_production_cookie_secure_on_internal_http_hop(tmp_path):
    services = Services(
        AppConfig.model_validate(
            {
                "database": {"path": str(tmp_path / "db")},
                "api": {"public_origin": "https://music.example.test"},
            }
        )
    )
    app = create_app(services, token="legacy")
    with TestClient(app, base_url="http://internal") as client:
        state = client.get("/api/auth/state")
        assert "set-cookie" not in state.headers
        csrf = state.json()["csrf"]
        response = client.post(
            "/api/auth/setup",
            headers={
                "Origin": "https://music.example.test",
                "X-CSRF-Token": csrf,
                "Cookie": "crate-digger-csrf=" + csrf,
            },
            json={
                "code": app.state.owner_auth.setup_code(),
                "username": "owner",
                "password": PASSWORD,
                "remember": True,
            },
        )
        assert response.status_code == 200
        assert "Secure" in response.headers["set-cookie"]
        assert "Max-Age=2592000" in response.headers["set-cookie"]


def test_enrolment_seam_is_only_exact_post_route(owner_app):
    services, _, _ = owner_app
    app = create_app(
        services,
        token="legacy",
        enrolment_verifier=lambda request: request.headers.get("x-enrolment") == "valid",
    )

    @app.post("/api/collection-hosts/register")
    def register():
        return {"registered": True}

    app.router.routes.insert(0, app.router.routes.pop())
    with TestClient(app, base_url=ORIGIN) as client:
        assert (
            client.post(
                "/api/collection-hosts/register", headers={"x-enrolment": "valid"}
            ).status_code
            == 200
        )
        for method, path in [
            ("GET", "/api/collection-hosts/register"),
            ("POST", "/api/collection-hosts/other"),
            ("GET", "/api/status"),
        ]:
            assert client.request(method, path, headers={"x-enrolment": "valid"}).status_code == 401
        assert (
            client.post(
                "/api/collection-hosts/register", headers={"x-enrolment": "wrong"}
            ).status_code
            == 401
        )


def test_login_throttles_generic_failures_and_rejects_csrf(owner_app):
    _, app, client = owner_app
    bootstrap(client, app.state.owner_auth)
    client.cookies.clear()
    csrf = client.get("/api/auth/state").json()["csrf"]
    headers = {"Origin": ORIGIN, "X-CSRF-Token": csrf}
    body = {"username": "owner", "password": "wrong"}
    assert client.post("/api/auth/login", json=body).status_code == 403
    for _ in range(9):
        response = client.post("/api/auth/login", headers=headers, json=body)
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid credentials or setup code"
    assert client.post("/api/auth/login", headers=headers, json=body).status_code == 429


def test_recovery_command_accepts_stdin_without_echo(tmp_path):
    import json

    from typer.testing import CliRunner

    from crate_digger.interfaces.cli.commands import app, services

    runner = CliRunner()
    issued = runner.invoke(app, ["owner", "setup-code", "--json"])
    assert issued.exit_code == 0, issued.stdout
    auth = OwnerAuth(services().db)
    auth.setup(json.loads(issued.stdout)["setup_code"], "owner", PASSWORD)
    raw = auth.login(True)
    reset = runner.invoke(
        app, ["owner", "reset-password", "--json"], input="new recovered password\n"
    )
    assert reset.exit_code == 0, reset.stdout
    assert json.loads(reset.stdout) == {"reset": True}
    assert "new recovered password" not in reset.output
    assert auth.session(raw) is None
    assert auth.verify("owner", "new recovered password")


def test_installation_ignores_removed_legacy_mount_after_migration(owner_app, monkeypatch):
    from crate_digger.app.installation import prepare

    services, app, _ = owner_app
    new = app.state.instance_key.rotate()
    services.config.api.token.files = []
    monkeypatch.setattr("crate_digger.app.config.load_config", lambda path: services.config)
    # Existing config/data identity checks still apply; this fixture only exercises secret retirement.
    services.config._path.write_text("{}")
    assert not prepare().api.token.read()
    assert InstanceKey(services.db, "obsolete").reveal() == new


def test_revocation_finishes_response_before_shielded_upstream_returns(owner_app, monkeypatch):
    import anyio

    from crate_digger.interfaces.api.auth import AuthMiddleware

    services, app, client = owner_app
    bootstrap(client, app.state.owner_auth)
    raw = client.cookies.get("crate-digger-session")
    monkeypatch.setattr("crate_digger.interfaces.api.auth.REVOCATION_INTERVAL", 0.01)

    async def run():
        started, finished, release = anyio.Event(), anyio.Event(), anyio.Event()

        async def stream(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            started.set()
            # Mirrors Starlette's shielded run_sync during a blocking upstream read.
            with anyio.CancelScope(shield=True):
                await release.wait()
            await send({"type": "http.response.body", "body": b"must not be delivered"})

        async def receive():
            await anyio.sleep_forever()

        async def send(message):
            if message["type"] == "http.response.body":
                assert message["body"] == b""
                finished.set()

        middleware = AuthMiddleware(
            stream, app.state.owner_auth, app.state.instance_key, services.config.api
        )
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/api/tracks/1/playback",
            "headers": [(b"cookie", ("crate-digger-session=" + raw).encode())],
            "scheme": "http",
            "server": ("localhost", 80),
            "query_string": b"",
        }
        async with anyio.create_task_group() as group:
            group.start_soon(middleware, scope, receive, send)
            await started.wait()
            app.state.owner_auth.logout(raw)
            try:
                with anyio.fail_after(1):
                    await finished.wait()
            finally:
                release.set()

    anyio.run(run)


def test_concurrent_key_managers_publish_complete_keys(owner_app):
    services, app, _ = owner_app
    managers = [app.state.instance_key, InstanceKey(services.db, "ignored")]
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        rotated = list(pool.map(lambda manager: manager.rotate(), managers))
    active = managers[0].reveal()
    assert active in rotated
    assert all(manager.reveal() == active for manager in managers)
    assert all(manager.verify("Bearer " + active) for manager in managers)
    assert not any(manager.verify("Bearer legacy") for manager in managers)


def test_eight_character_password_setup_and_recovery(owner_app):
    _, app, client = owner_app
    auth = app.state.owner_auth
    code = auth.setup_code()
    with pytest.raises(ValueError, match="8 to 1024"):
        auth.setup(code, "owner", "seven77")
    auth.setup(code, "owner", "eight888")
    assert auth.verify("owner", "eight888")
    with pytest.raises(ValueError, match="8 to 1024"):
        auth.change(password="seven77")
    assert auth.verify("owner", "eight888")
    auth.change(password="newpass8")
    csrf = client.get("/api/auth/state").json()["csrf"]
    response = client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN, "X-CSRF-Token": csrf},
        json={"username": "owner", "password": "newpass8"},
    )
    assert response.status_code == 200


def test_trusted_proxies_reads_environment_and_rejects_wildcard(monkeypatch):
    from pydantic import ValidationError

    from crate_digger.app.config import ApiConfig

    monkeypatch.setenv("CRATE_DIGGER_TRUSTED_PROXIES", "127.0.0.1, ::1, 172.18.0.0/16")
    assert ApiConfig().trusted_proxies == ["127.0.0.1", "::1", "172.18.0.0/16"]
    assert ApiConfig(trusted_proxies=["10.0.0.1"]).trusted_proxies == ["10.0.0.1"]
    monkeypatch.setenv("CRATE_DIGGER_TRUSTED_PROXIES", "0.0.0.0/0")
    with pytest.raises(ValidationError):
        ApiConfig()


def test_throttle_spray_cannot_lock_out_owner(owner_app):
    services, app, _ = owner_app
    auth = app.state.owner_auth
    auth.setup(auth.setup_code(), "owner", PASSWORD)
    now = time.time()
    with services.db.connect() as conn:
        conn.executemany(
            "INSERT INTO auth_attempts VALUES(?, 1, ?)",
            [(f"account:spray-{i}", now + 300 + i) for i in range(10005)],
        )
    assert auth.throttle("203.0.113.10", "owner")
    with services.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM auth_attempts").fetchone()[0] <= 10000


def test_security_headers_openapi_disabled_and_cookie_deletion_flags(owner_app):
    services, app, client = owner_app
    headers = bootstrap(client, app.state.owner_auth)
    for path in ("/", "/api/auth/state", "/api/status"):
        response = client.get(path)
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert "permissions-policy" in response.headers
        csp = response.headers["content-security-policy"]
        assert (
            "script-src 'self'" in csp
            and "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
        )
        assert "frame-ancestors 'none'" in csp
    assert (
        client.get("/openapi.json", headers={"Authorization": "Bearer legacy"}).status_code == 404
    )
    logout = client.post("/api/auth/logout", headers=headers)
    assert logout.status_code == 200
    cookie_header = logout.headers["set-cookie"]
    assert "HttpOnly" in cookie_header and "SameSite=lax" in cookie_header

    # Verify production mode includes Secure on delete_cookie too.
    services.config.api.development = False
    services.config.api.public_origin = "https://crate.example"
    prod_app = create_app(services, token="legacy")
    with TestClient(prod_app, base_url="https://crate.example") as prod_client:
        csrf = prod_client.get("/api/auth/state").json()["csrf"]
        signed = prod_client.post(
            "/api/auth/login",
            headers={"Origin": "https://crate.example", "X-CSRF-Token": csrf},
            json={"username": "owner", "password": PASSWORD},
        )
        assert signed.status_code == 200
        out = prod_client.post(
            "/api/auth/logout-all",
            headers={"Origin": "https://crate.example", "X-CSRF-Token": signed.json()["csrf"]},
        )
        assert out.status_code == 200
        assert "Secure" in out.headers["set-cookie"]
        assert "HttpOnly" in out.headers["set-cookie"]


def test_write_boundary_url_validation_and_https_only_tracklist_pattern(owner_app):
    import re

    from crate_digger.integrations.tracklists_1001.plugin import Tracklists1001

    services, _, _ = owner_app
    assert not any(
        re.match(pattern, "http://www.1001tracklists.com/tracklist/abc/set.html")
        for pattern in Tracklists1001.url_patterns
    )
    assert any(
        re.match(pattern, "https://www.1001tracklists.com/tracklist/abc/set.html")
        for pattern in Tracklists1001.url_patterns
    )
    with pytest.raises(ValueError, match="Unsupported artwork URL"):
        services.people_add("Bad Art", artwork_url="https://evil.example/img.jpg")
    with pytest.raises(ValueError, match="https://"):
        services.digs_add("Bad Profile", profile_url="javascript:alert(1)")
    with pytest.raises(ValueError, match="Unsupported artwork URL"):
        services.digs_add("Bad Dig Art", artwork=[{"url": "http://resources.tidal.com/a.jpg"}])
