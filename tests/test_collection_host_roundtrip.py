"""Consumer/service acceptance over real pinned HTTPS using disposable fixture libraries."""

from __future__ import annotations

import json
import socket
import threading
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
