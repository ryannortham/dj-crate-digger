from __future__ import annotations

import copy
import json
import socket
import ssl
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from uuid import uuid4

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from crate_digger.app.collection_host_migration import migrate, rollback
from crate_digger.app.collection_hosts import HostConnections
from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.collection import host_transport
from crate_digger.collection.source import CollectionRead, CollectionSource
from crate_digger.collection.sync import CollectionSyncError, sync
from crate_digger.interfaces.api.collection_hosts import register
from crate_digger.models.owned import ListeningEntry, OwnedTrack


@pytest.fixture
def cert(tmp_path):
    return make_certificate(tmp_path)


def make_certificate(tmp_path, valid_days=30):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "native-test")])
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(UTC) - timedelta(days=2))
        .not_valid_after(datetime.now(UTC) + timedelta(days=valid_days))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    pem = certificate.public_bytes(serialization.Encoding.PEM).decode()
    (tmp_path / "cert.pem").write_text(pem)
    (tmp_path / "key.pem").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return pem


@pytest.fixture
def services(tmp_path):
    return Services(
        AppConfig(
            database={"path": tmp_path / "app.db"}, collections={"rekordbox": {"enabled": False}}
        )
    )


def sample(host, library):
    return {
        "schema_version": 1,
        "host_id": host,
        "collection_id": library,
        "snapshot_id": str(uuid4()),
        "captured_at": datetime.now(UTC).isoformat(),
        "source": {"description": "Native library", "modified_at": None, "fallback": False},
        "tracks": [
            {
                "source_id": "1",
                "artist": "Artist",
                "title": "Track",
                "credits": [["Artist", "producer"]],
            }
        ],
        "history": [
            {
                "entry_id": "row-1",
                "session_id": "s",
                "source_track_id": "1",
                "position": 1,
                "played_on": "2026-10-01",
                "raw_date": "2026-10-01",
                "date_precision": "session_day",
            }
        ],
    }


@pytest.fixture
def enrolled(services, cert, monkeypatch):
    hosts = services.collection_hosts
    pairing = hosts.pairing("https://crate.example")
    payload = {
        "attempt_id": pairing["attempt_id"],
        "host_id": str(uuid4()),
        "certificate_pem": cert,
        "credential": "x" * 43,
        "label": "Laptop",
    }
    acknowledgement = hosts.register(pairing["token"], payload)
    library = str(uuid4())
    snapshot = sample(payload["host_id"], library)
    calls = []

    def request(address, certificate, credential, path, method="GET"):
        calls.append((path, method))
        if path.endswith("/snapshot"):
            return copy.deepcopy(snapshot)
        if method == "DELETE":
            return {}
        return {
            "schema_version": 1,
            "host_id": payload["host_id"],
            "collections": [
                {
                    "collection_id": library,
                    "label": "Music",
                    "capabilities": ["history"],
                    "available": True,
                    "error": None,
                }
            ],
        }

    monkeypatch.setattr(host_transport, "request", request)
    return hosts, pairing, payload, acknowledgement["connection_id"], library, snapshot, calls


def test_pairing_retry_restart_changed_expired(enrolled):
    hosts, pairing, payload, connection, *_ = enrolled
    restarted = HostConnections(hosts.services)
    assert restarted.register(pairing["token"], payload)["connection_id"] == connection
    with pytest.raises(ValueError, match="different"):
        restarted.register(pairing["token"], payload | {"label": "Different"})
    with pytest.raises(ValueError, match="invalid"):
        restarted.register("wrong", payload)
    with hosts.db.connect() as conn:
        conn.execute("UPDATE collection_host_attempts SET expires_at=0")
    with pytest.raises(ValueError, match="expired"):
        restarted.register(pairing["token"], payload)
    assert hosts._secret_path(connection).stat().st_mode & 0o777 == 0o600
    assert payload["credential"] not in json.dumps(hosts.list())


def test_test_save_import_null_history_and_disconnect(enrolled):
    hosts, _, _, connection, library, snapshot, calls = enrolled
    hosts.test(connection, "https://native.local:8743")
    assert calls == [("/v1/collections", "GET")]
    assert hosts.instances() == []
    hosts.save(connection, "https://native.local:8743", [library])
    services = hosts.services
    services.collection_sync()
    services.collection_sync()
    with hosts.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM tracks WHERE owned=1").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM listening_entries").fetchone()[0] == 1
    snapshot["history"] = None
    services.collection_sync()
    with hosts.db.read() as conn:
        assert conn.execute("SELECT active FROM listening_entries").fetchone()[0] == 1
    hosts.disconnect(connection)
    with pytest.raises(CollectionSyncError, match="disconnected"):
        services.collection_sync()
    with hosts.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM tracks WHERE owned=1").fetchone()[0] == 1
    assert hosts._secret_path(connection).exists()
    hosts.maintenance()
    assert not hosts._secret_path(connection).exists()
    assert hosts.list()["hosts"][0]["status"] == "revoked"


@pytest.mark.parametrize(
    "change",
    [
        "fallback",
        "duplicate",
        "future",
        "older",
        "identity",
        "version",
        "boolean",
        "date",
        "precision",
        "empty_artist",
    ],
)
def test_bad_snapshot_preserves_import(enrolled, change):
    hosts, _, _, connection, library, snapshot, _ = enrolled
    hosts.save(connection, "https://native.local", [library])
    hosts.services.collection_sync()
    if change == "fallback":
        snapshot["source"]["fallback"] = True
    if change == "duplicate":
        snapshot["tracks"] *= 2
    if change == "future":
        snapshot["captured_at"] = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    if change == "older":
        snapshot["captured_at"] = "2020-01-01T00:00:00Z"
    if change == "identity":
        snapshot["host_id"] = str(uuid4())
    if change == "version":
        snapshot["schema_version"] = 2
    if change == "boolean":
        snapshot["schema_version"] = True
    if change == "date":
        snapshot["tracks"][0]["date_added"] = "not-a-date"
    if change == "precision":
        snapshot["history"][0]["date_precision"] = "unknown"
    if change == "empty_artist":
        snapshot["tracks"][0]["artist"] = ""
    with pytest.raises(CollectionSyncError):
        hosts.services.collection_sync()
    with hosts.db.read() as conn:
        assert conn.execute("SELECT count(*) FROM tracks WHERE owned=1").fetchone()[0] == 1


def test_offline_revocation_backoff_and_restart(enrolled, monkeypatch):
    hosts, _, _, connection, library, _, _ = enrolled
    hosts.save(connection, "https://native.local", [library])
    hosts.disconnect(connection)

    def offline(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(host_transport, "request", offline)
    hosts.maintenance()
    assert hosts._host(connection)["status"] == "revocation_pending"
    assert hosts._host(connection)["retry_at"] > time.time()
    assert hosts._secret_path(connection).exists()
    # Lost acknowledgement: a restarted service's tombstone can acknowledge a retry.
    monkeypatch.setattr(host_transport, "request", lambda *args: {})
    with hosts.db.connect() as conn:
        conn.execute("UPDATE collection_hosts SET retry_at=0")
    HostConnections(hosts.services).maintenance()
    assert hosts._host(connection)["status"] == "revoked"


def test_migration_rehearsal_preserves_identity_and_rollback(enrolled):
    hosts, _, _, connection, library, _, _ = enrolled
    services = hosts.services
    services.config.collections["rekordbox"].enabled = True

    class Local(CollectionSource):
        name = "rekordbox"
        label = "Local"

        def read(self):
            return CollectionRead(
                [OwnedTrack("rekordbox", "Artist", "Track", source_id="1")],
                "local",
                [ListeningEntry("row-1", "s", "1", 1)],
                "old-path-hash",
            )

    sync(hosts.db, services.config.library, [Local(None)], ["rekordbox"])
    with hosts.db.connect() as conn:
        track = conn.execute("SELECT id FROM tracks").fetchone()[0]
        hosts.db.reviews.set(conn, track, "up")
    hosts.save(connection, "https://native.local", [library])
    assert migrate(hosts, "rekordbox", connection, library)["applied"] is False
    assert hosts.instances()[0]["id"] != "rekordbox"
    result = migrate(hosts, "rekordbox", connection, library, False)
    assert result["applied"]
    assert hosts.enabled() == ["rekordbox"]
    assert services.collection_sources()[0].name == "remote"
    services.collection_sync()
    with hosts.db.read() as conn:
        assert conn.execute("SELECT id FROM tracks").fetchone()[0] == track
        assert conn.execute("SELECT verdict FROM reviews").fetchone()[0] == "up"
        rows = conn.execute("SELECT library_id FROM listening_entries").fetchall()
        assert [row[0] for row in rows] == [library]
    rollback(hosts, "rekordbox")
    assert services.collection_sources()[0].name == "rekordbox"
    with hosts.db.read() as conn:
        assert (
            conn.execute("SELECT library_id FROM listening_entries").fetchone()[0]
            == "old-path-hash"
        )


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "169.254.169.254",
        "::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "100.100.100.200",
        "168.63.129.16",
        "fd00:ec2::254",
        "0.0.0.1",
    ],
)
def test_ssrf_rejects_resolved_destinations(ip, monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))],
    )
    with pytest.raises(ValueError):
        host_transport.resolved_addresses("native.local", 443)


def test_private_destination_and_unsafe_urls(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.5", 443))],
    )
    assert host_transport.resolved_addresses("host.docker.internal", 443)
    for address in [
        "http://host",
        "https://user:pass@host",
        "https://host/path",
        "https://host?query",
        "https://host#fragment",
    ]:
        with pytest.raises(ValueError):
            host_transport.destination(address)


def test_migration_direct_from_test_never_enables_duplicate(enrolled):
    hosts, _, _, connection, library, _, _ = enrolled
    hosts.services.config.collections["rekordbox"].enabled = True
    hosts.test(connection, "https://native.local")
    result = migrate(hosts, "rekordbox", connection, library, True)
    assert not result["applied"]
    assert hosts.instances() == []
    assert hosts._host(connection)["status"] == "registered"
    migrate(hosts, "rekordbox", connection, library, False)
    assert [source.instance_id for source in hosts.services.collection_sources()] == ["rekordbox"]


def test_empty_history_withdraws_and_disable_removes_ownership(enrolled):
    hosts, _, _, connection, library, snapshot, _ = enrolled
    hosts.save(connection, "https://native.local", [library])
    hosts.services.collection_sync()
    snapshot["history"] = []
    hosts.services.collection_sync()
    with hosts.db.read() as conn:
        assert conn.execute("SELECT active FROM listening_entries").fetchone()[0] == 0
    instance = hosts.instances()[0]["id"]
    with pytest.raises(ValueError, match="Confirm"):
        hosts.set_enabled(instance, False)
    hosts.set_enabled(instance, False, True)
    with hosts.db.read() as conn:
        assert conn.execute("SELECT owned FROM tracks").fetchone()[0] == 0


def test_healthy_instance_saves_when_other_is_invalid(enrolled):
    hosts, _, _, connection, library, snapshot, _ = enrolled
    hosts.save(connection, "https://native.local", [library])
    snapshot["tracks"] *= 2

    class Healthy(CollectionSource):
        name = "healthy"
        label = "Healthy"

        def read(self):
            return CollectionRead([OwnedTrack("healthy", "Another", "Good")], "local")

    remote = hosts.services.collection_sources()[0]
    with pytest.raises(CollectionSyncError):
        sync(
            hosts.db,
            hosts.services.config.library,
            [remote, Healthy(None)],
            [remote.instance_id, "healthy"],
        )
    with hosts.db.read() as conn:
        assert conn.execute("SELECT title FROM tracks WHERE owned=1").fetchone()[0] == "Good"


def test_routes_owner_only_and_enrolment_bearer(services, cert):
    services.config.api.public_origin = "https://crate.example"
    app = FastAPI()
    register(app, services)
    client = TestClient(app)
    assert (
        client.get(
            "/api/collection-hosts", headers={"Authorization": "Bearer instance-key"}
        ).status_code
        == 403
    )

    def owner(request):
        if request.headers.get("x-owner") != "yes":
            raise HTTPException(403)

    app.state.owner_session_gate = owner
    pairing = client.post(
        "/api/collection-hosts/pairing",
        headers={"x-owner": "yes"},
        json={"origin": "https://crate.example"},
    )
    assert pairing.headers["cache-control"] == "no-store"
    payload = {
        "attempt_id": pairing.json()["attempt_id"],
        "host_id": str(uuid4()),
        "certificate_pem": cert,
        "credential": "a" * 43,
        "label": "Native",
    }
    assert client.post("/api/collection-hosts/register", json=payload).status_code == 401
    assert (
        client.post(
            "/api/collection-hosts/register",
            headers={"Authorization": "Bearer " + pairing.json()["token"]},
            json=payload,
        ).status_code
        == 200
    )


@pytest.mark.parametrize("valid_days", [30, -1])
def test_real_tls_pin_before_credentials_and_redirect(tmp_path, monkeypatch, valid_days):
    cert = make_certificate(tmp_path, valid_days)
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append(self.headers.get("Authorization"))
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "https://169.254.169.254/")
                self.end_headers()
                return
            body = b'{"ok":true}'
            self.send_response(200)
            self.send_header(
                "Content-Length", str(len(body) + (4 if self.path == "/truncated" else 0))
            )
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "cert.pem", tmp_path / "key.pem")
    server.socket = context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(
        host_transport,
        "resolved_addresses",
        lambda host, port: socket.getaddrinfo("127.0.0.1", port, type=socket.SOCK_STREAM),
    )
    try:
        address = f"https://native.local:{server.server_port}"
        alternate = tmp_path / "alternate"
        alternate.mkdir()
        wrong = make_certificate(alternate)
        with pytest.raises(ValueError, match="certificate"):
            host_transport.request(address, wrong, "secret", "/")
        assert received == []
        if valid_days < 0:
            with pytest.raises(ValueError, match="certificate"):
                host_transport.request(address, cert, "secret", "/")
            assert received == []
            return
        assert host_transport.request(address, cert, "secret", "/") == {"ok": True}
        with pytest.raises(ValueError, match="302"):
            host_transport.request(address, cert, "secret", "/redirect")
        with pytest.raises(ValueError, match="truncated"):
            host_transport.request(address, cert, "secret", "/truncated")
        assert received == ["Bearer secret", "Bearer secret", "Bearer secret"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_migration_keeps_other_remote_ownership(enrolled):
    hosts, _, payload, connection, library, _, _ = enrolled
    hosts.services.config.collections["rekordbox"].enabled = True
    hosts.test(connection, "https://native.local")
    other = str(uuid4())
    with hosts.db.connect() as conn:
        conn.execute(
            "INSERT INTO collection_instances(id,connection_id,host_id,collection_id,label) "
            "VALUES(?,?,?,?,?)",
            (other, connection, payload["host_id"], str(uuid4()), "Other"),
        )
        track = hosts.db.tracks.upsert(conn, "Other artist", "Other song")
        hosts.db.owned.replace(
            conn, other, {track: {"artist": "Other artist", "title": "Other song"}}
        )
        hosts.db.owned.apply(conn, [other])
    migrate(hosts, "rekordbox", connection, library, False)
    with hosts.db.read() as conn:
        assert conn.execute("SELECT owned FROM tracks WHERE id=?", (track,)).fetchone()[0] == 1


def test_native_downloads_require_owner_and_serve_only_configured_packages(services, tmp_path):
    from auth_helpers import create_owner_app, login_owner

    package = tmp_path / "collection-host-macos-arm64.zip"
    package.write_bytes(b"fixture native archive")
    checksum = package.with_name(package.name + ".sha256")
    checksum.write_text("fixture checksum")
    services.config.collection_hosts.installers = {
        "macos-arm64": package,
        "macos-x86_64": package,  # Retired even when an old override still points to a file.
        "windows": tmp_path / "absent.zip",
        "unexpected": package,
    }
    endpoint = "/api/collection-hosts/installers/macos-arm64"
    with TestClient(create_owner_app(services, token="integration-only")) as client:
        assert client.get(endpoint).status_code == 401
        assert (
            client.get(endpoint, headers={"Authorization": "Bearer integration-only"}).status_code
            == 401
        )
        login_owner(client)
        assert client.get("/api/collection-hosts").json()["installers"] == ["macos-arm64"]
        response = client.get(endpoint)
        assert response.content == package.read_bytes()
        assert package.name in response.headers["content-disposition"]
        assert response.headers["cache-control"] == "no-store"
        assert client.get(endpoint + "?checksum=true").text == checksum.read_text()
        checksum.unlink()
        assert client.get(endpoint + "?checksum=true").status_code == 404
        assert client.get("/api/collection-hosts/installers/unexpected").status_code == 404
        assert client.get("/api/collection-hosts/installers/macos-x86_64").status_code == 404
