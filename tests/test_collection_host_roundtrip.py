"""Consumer/service acceptance over real pinned HTTPS using disposable fixture libraries."""

from __future__ import annotations

import json
import socket
import threading
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.collection import host_transport

ROOT = Path(__file__).resolve().parents[1]


def test_native_pair_capture_import_and_revoke(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "collection_host" / "src"))
    from collection_host.pairing import prepare, register
    from collection_host.service import Host, Server
    from collection_host.state import State, atomic

    services = Services(
        AppConfig(
            database={"path": tmp_path / "app.db"}, collections={"rekordbox": {"enabled": False}}
        )
    )
    hosts = services.collection_hosts
    state = State(tmp_path / "native")
    library = str(uuid4())
    state.config["collections"] = [
        {
            "collection_id": library,
            "reader": "fixture",
            "label": "Native fixture",
            "tracks": [{"source_id": "one", "artist": "Artist", "title": "Song"}],
        }
    ]
    atomic(state.config_path, json.dumps(state.config).encode())
    material = hosts.pairing("https://crate.example")
    prepare(state, material)

    class Registrar:
        def open(self, request, timeout):
            payload = json.loads(request.data)
            self.ack = hosts.register(material["token"], payload)
            self.connection = self.ack["connection_id"]
            return self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, limit):
            return json.dumps(self.ack).encode()

    registrar = Registrar()
    assert register(state, registrar)
    assert state.data["pending"] is None
    server = Server(("127.0.0.1", 0), Host(state))
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    # Only the test resolver permits loopback. All real TLS and HTTP paths remain in use.
    monkeypatch.setattr(
        host_transport,
        "resolved_addresses",
        lambda host, port: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", server.server_port))
        ],
    )
    address = f"https://native.example:{server.server_port}"
    try:
        result = hosts.test(registrar.connection, address)
        assert result["collections"][0]["collection_id"] == library
        hosts.save(registrar.connection, address, [library])
        services.collection_sync()
        services.collection_sync()
        with services.db.read() as conn:
            assert conn.execute("SELECT count(*) FROM tracks WHERE owned=1").fetchone()[0] == 1
            assert conn.execute("SELECT count(*) FROM listening_entries").fetchone()[0] == 0
        saved = hosts._host(registrar.connection)
        credential = hosts._secret_path(registrar.connection).read_text()
        hosts.disconnect(registrar.connection)
        hosts.maintenance()
        assert hosts._host(registrar.connection)["status"] == "revoked"
        assert not state.authorised(credential)
        with pytest.raises(ValueError, match="401"):
            host_transport.request(address, saved["certificate"], credential, "/v1/collections")
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_owner_gate_and_enrolment_through_real_middleware(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "collection_host" / "src"))
    from collection_host.state import State
    from fastapi.testclient import TestClient

    from crate_digger.app.auth import OwnerAuth
    from crate_digger.interfaces.api.app import create_app

    origin = "https://crate.example"
    services = Services(
        AppConfig(database={"path": tmp_path / "app.db"}, api={"public_origin": origin})
    )
    auth = OwnerAuth(services.db)
    code = auth.setup_code()
    app = create_app(services, "integration-key")
    with (
        TestClient(app, base_url=origin) as browser,
        closing(TestClient(app, base_url=origin)) as machine,
    ):
        assert browser.get("/api/collection-hosts").status_code == 401
        csrf = browser.get("/api/auth/state").json()["csrf"]
        setup = browser.post(
            "/api/auth/setup",
            headers={"Origin": origin, "X-CSRF-Token": csrf},
            json={"username": "owner", "password": "integration owner password", "code": code},
        )
        assert setup.status_code == 200
        headers = {"Origin": origin, "X-CSRF-Token": setup.json()["csrf"]}
        assert browser.get("/api/collection-hosts").status_code == 200
        assert (
            machine.get(
                "/api/collection-hosts", headers={"Authorization": "Bearer integration-key"}
            ).status_code
            == 401
        )
        assert (
            browser.post("/api/collection-hosts/pairing", json={"origin": origin}).status_code
            == 403
        )
        assert (
            browser.post(
                "/api/collection-hosts/pairing",
                headers=headers,
                json={"origin": "https://other.example"},
            ).status_code
            == 400
        )
        material = browser.post(
            "/api/collection-hosts/pairing", headers=headers, json={"origin": origin}
        ).json()
        native = State(tmp_path / "host")
        payload = {
            "attempt_id": material["attempt_id"],
            "host_id": native.data["host_id"],
            "certificate_pem": native.cert.read_text(),
            "credential": "machine-secret-" * 4,
            "label": "Laptop",
        }
        assert machine.post("/api/collection-hosts/register", json=payload).status_code == 401
        enrolment = {"Authorization": "Bearer " + material["token"]}
        invalid = machine.post(
            "/api/collection-hosts/register",
            headers=enrolment,
            json=payload | {"credential": "sensitive-invalid-key" * 100},
        )
        assert invalid.status_code == 422
        assert "sensitive-invalid-key" not in invalid.text
        registered = machine.post("/api/collection-hosts/register", headers=enrolment, json=payload)
        assert registered.status_code == 200
        assert (
            machine.post("/api/collection-hosts/register", headers=enrolment, json=payload).json()
            == registered.json()
        )
        assert machine.get("/api/collection-hosts", headers=enrolment).status_code == 401
        assert browser.post("/api/auth/logout", headers=headers).status_code == 200
        assert browser.get("/api/collection-hosts").status_code == 401
