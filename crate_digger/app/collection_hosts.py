"""Owner-managed native hosts, single-use enrolment and durable self-revocation."""

from __future__ import annotations

import builtins
import hashlib
import json
import os
import secrets
import sqlite3
import ssl
import threading
import time
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from cryptography import x509

from crate_digger.collection import host_transport
from crate_digger.collection.host_protocol import Enumeration
from crate_digger.collection.remote import RemoteCollection


class HostConnections:
    def __init__(self, services):
        self.services = services
        self.db = services.db
        self.secret_dir = self.db.path.parent / "collection-host-secrets"
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None

    def _secret_path(self, connection: str) -> Path:
        return self.secret_dir / str(UUID(connection))

    def _store_secret(self, connection: str, value: str) -> None:
        self.secret_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.secret_dir.chmod(0o700)
        path = self._secret_path(connection)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
            file.write(value)
            file.flush()
            os.fsync(file.fileno())

    def list(self) -> dict:
        with self.db.read() as conn:
            hosts = [
                dict(row)
                for row in conn.execute(
                    "SELECT id,host_id,label,address,status,error,discovered,certificate FROM collection_hosts"
                )
            ]
            instances = [dict(row) for row in conn.execute("SELECT * FROM collection_instances")]
        for host in hosts:
            expiry = x509.load_pem_x509_certificate(
                host.pop("certificate").encode()
            ).not_valid_after_utc
            host["certificate_expires_at"] = expiry.isoformat()
            host["certificate_expiring"] = (expiry - datetime.now(UTC)).days < 30
            host["collections"] = json.loads(host.pop("discovered") or "[]")
            host["instances"] = [item for item in instances if item["connection_id"] == host["id"]]
        return {
            "hosts": hosts,
            "local_collections": [
                name
                for name in self.services.config.enabled_collections()
                if name not in {item["replaces_plugin"] for item in instances}
            ],
            "installers": [
                platform
                for platform in self.services.config.collection_hosts.installers
                if self.installer(platform) is not None
            ],
        }

    def installer(self, platform: str, *, checksum: bool = False) -> Path | None:
        if platform not in {"macos", "macos-arm64", "macos-x86_64", "windows"}:
            return None
        path = self.services.config.collection_hosts.installers.get(platform)
        if path is None or not path.is_file():
            return None
        if checksum:
            path = path.with_name(path.name + ".sha256")
        return path if path.is_file() else None

    def pairing(self, origin: str) -> dict:
        host_transport.destination(origin)
        token = secrets.token_urlsafe(32)
        attempt, connection = str(uuid4()), str(uuid4())
        expires = time.time() + 900
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO collection_host_attempts VALUES (?,?,?,?,NULL)",
                (attempt, hashlib.sha256(token.encode()).hexdigest(), expires, connection),
            )
        return {
            "schema_version": 1,
            "origin": origin.rstrip("/"),
            "attempt_id": attempt,
            "token": token,
            "expires_at": datetime.fromtimestamp(expires, UTC).isoformat(),
        }

    def enrolment_allowed(self, request) -> bool:
        """Only an unexpired enrolment bearer reaches the registration body parser."""
        authorization = request.headers.get("authorization", "")
        if not authorization.startswith("Bearer ") or len(authorization) > 1024:
            return False
        with self.db.read() as conn:
            return (
                conn.execute(
                    "SELECT 1 FROM collection_host_attempts WHERE token_hash=? AND expires_at>?",
                    (hashlib.sha256(authorization[7:].encode()).hexdigest(), time.time()),
                ).fetchone()
                is not None
            )

    def register(self, token: str, payload: dict) -> dict:
        attempt = str(UUID(payload["attempt_id"]))
        host_id = str(UUID(payload["host_id"]))
        certificate, credential = payload["certificate_pem"], payload["credential"]
        if not isinstance(credential, str) or not 32 <= len(credential) <= 1024:
            raise ValueError("Invalid connection credential")
        if any(ord(char) < 33 or ord(char) > 126 for char in credential):
            raise ValueError("Invalid connection credential")
        if not isinstance(certificate, str) or len(certificate) > 16384:
            raise ValueError("Invalid host certificate")
        ssl.PEM_cert_to_DER_cert(certificate)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cadata=certificate)
        parsed_certificate = x509.load_pem_x509_certificate(certificate.encode())
        if (
            not parsed_certificate.not_valid_before_utc
            <= datetime.now(UTC)
            < parsed_certificate.not_valid_after_utc
        ):
            raise ValueError(
                "Host certificate is expired or not yet valid; check the host clock and pair again"
            )
        label = payload["label"]
        if not isinstance(label, str) or not 1 <= len(label) <= 200:
            raise ValueError("Invalid host label")
        bound = host_transport.binding(payload)
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM collection_host_attempts WHERE id=?", (attempt,)
            ).fetchone()
            if (
                row is None
                or row["expires_at"] <= time.time()
                or not secrets.compare_digest(
                    row["token_hash"], hashlib.sha256(token.encode()).hexdigest()
                )
            ):
                raise ValueError("Pairing file expired or is invalid; create a new pairing file")
            if row["binding"] is not None and row["binding"] != bound:
                raise ValueError("This pairing file was already used by a different registration")
            if row["binding"] is None:
                self._store_secret(row["connection_id"], credential)
                conn.execute(
                    "INSERT INTO collection_hosts(id,host_id,label,certificate) VALUES(?,?,?,?)",
                    (row["connection_id"], host_id, label, certificate),
                )
                conn.execute(
                    "UPDATE collection_host_attempts SET binding=? WHERE id=?", (bound, attempt)
                )
            return {
                "attempt_id": attempt,
                "connection_id": row["connection_id"],
                "status": "registered",
            }

    def _host(self, connection: str) -> dict:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM collection_hosts WHERE id=?", (connection,)
            ).fetchone()
        if row is None:
            raise ValueError("Unknown collection host")
        return dict(row)

    def _request(self, host: dict, path: str, method: str = "GET", address: str | None = None):
        return host_transport.request(
            address or host["address"],
            host["certificate"],
            self._secret_path(host["id"]).read_text(),
            path,
            method,
        )

    def fetch(self, connection: str, path: str) -> dict:
        host = self._host(connection)
        if host["status"] != "connected":
            raise ValueError("Collection host is disconnected; last imported data is retained")
        return self._request(host, path)

    def test(self, connection: str, address: str) -> dict:
        host = self._host(connection)
        if host["status"] not in {"registered", "connected"}:
            raise ValueError("Disconnected hosts must be paired again")
        host_transport.destination(address)
        try:
            enumeration = Enumeration.model_validate(
                self._request(host, "/v1/collections", address=address)
            )
            if enumeration.host_id != host["host_id"]:
                raise ValueError("Host identity changed; pair it again")
        except Exception:
            with self.db.connect() as conn:
                conn.execute(
                    "UPDATE collection_hosts SET tested_address=NULL,error=? WHERE id=?",
                    ("Connection test failed; check host address and certificate", connection),
                )
            raise
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE collection_hosts SET tested_address=?,discovered=?,error=NULL WHERE id=?",
                (
                    address,
                    json.dumps([item.model_dump() for item in enumeration.collections]),
                    connection,
                ),
            )
        return enumeration.model_dump()

    def save(self, connection: str, address: str, selected: builtins.list[str]) -> dict:
        if not selected or len(set(selected)) != len(selected):
            raise ValueError("Select at least one distinct library")
        # A fresh explicit enumeration confirms credentials and destination; never extracts tracks.
        enumeration = self.test(connection, address)
        libraries = {item["collection_id"]: item for item in enumeration["collections"]}
        if any(item not in libraries for item in selected):
            raise ValueError("Selected library is not advertised by this host")
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            host = conn.execute(
                "SELECT * FROM collection_hosts WHERE id=?", (connection,)
            ).fetchone()
            if host["status"] not in {"registered", "connected"}:
                raise ValueError("Host was disconnected during setup; pair it again")
            for collection in selected:
                existing = conn.execute(
                    "SELECT * FROM collection_instances WHERE host_id=? AND collection_id=?",
                    (host["host_id"], collection),
                ).fetchone()
                if existing and existing["connection_id"] != connection:
                    old = conn.execute(
                        "SELECT status FROM collection_hosts WHERE id=?",
                        (existing["connection_id"],),
                    ).fetchone()
                    if old["status"] not in {"revocation_pending", "revoked"}:
                        raise ValueError(
                            "Disconnect the existing connection before re-pairing its libraries"
                        )
                conn.execute(
                    "INSERT INTO collection_instances(id,connection_id,host_id,collection_id,label) "
                    "VALUES(?,?,?,?,?) ON CONFLICT(host_id,collection_id) DO UPDATE SET "
                    "connection_id=excluded.connection_id,label=excluded.label,enabled=1",
                    (
                        str(uuid4()),
                        connection,
                        host["host_id"],
                        collection,
                        libraries[collection]["label"],
                    ),
                )
            conn.execute(
                "UPDATE collection_hosts SET address=?,status='connected',error=NULL WHERE id=?",
                (address, connection),
            )
        return self.list()

    def instances(self) -> builtins.list[dict]:
        with self.db.read() as conn:
            return [
                dict(row)
                for row in conn.execute("SELECT * FROM collection_instances ORDER BY rowid")
            ]

    def disconnect(self, connection: str) -> dict:
        self._host(connection)
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE collection_hosts SET status='revocation_pending',retry_at=0,address=coalesce(address,tested_address) "
                "WHERE id=? AND status!='revoked'",
                (connection,),
            )
        # Maintenance owns network IO, never a read or the dig runner.
        return self.list()

    def maintenance(self) -> None:
        with self.db.read() as conn:
            revoked = [
                row[0]
                for row in conn.execute("SELECT id FROM collection_hosts WHERE status='revoked'")
            ]
            pending = [
                dict(row)
                for row in conn.execute(
                    "SELECT * FROM collection_hosts WHERE status='revocation_pending' AND retry_at<=?",
                    (time.time(),),
                )
            ]
        for connection in revoked:
            self._secret_path(connection).unlink(missing_ok=True)
        for host in pending:
            try:
                if not host["address"]:
                    raise ValueError("Confirm the host address to revoke its credential")
                self._request(host, "/v1/connections/current", "DELETE")
            except Exception:
                count = host["revoke_attempts"] + 1
                with self.db.connect() as conn:
                    conn.execute(
                        "UPDATE collection_hosts SET revoke_attempts=?,retry_at=?,error=? WHERE id=?",
                        (
                            count,
                            time.time() + min(3600, 5 * 2 ** min(count, 10)),
                            "Remote revocation pending; host is offline or unreachable",
                            host["id"],
                        ),
                    )
            else:
                # Erase only after remote acknowledgement; tombstone permits lost-ack retries.
                with self.db.connect() as conn:
                    conn.execute(
                        "UPDATE collection_hosts SET status='revoked',error=NULL WHERE id=?",
                        (host["id"],),
                    )
                self._secret_path(host["id"]).unlink(missing_ok=True)

    def revocation_address(self, connection: str, address: str) -> dict:
        host_transport.destination(address)
        with self.db.connect() as conn:
            changed = conn.execute(
                "UPDATE collection_hosts SET address=?,retry_at=0 WHERE id=? "
                "AND status='revocation_pending'",
                (address, connection),
            )
            if not changed.rowcount:
                raise ValueError("This connection has no pending revocation")
        return self.list()

    def start(self) -> None:
        if self.thread is not None:
            return
        self.stop.clear()

        def run():
            while not self.stop.is_set():
                with suppress(sqlite3.Error, OSError):
                    self.maintenance()
                self.stop.wait(5)

        self.thread = threading.Thread(target=run, name="collection-host-maintenance", daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=25)
            self.thread = None

    def enabled(self) -> builtins.list[str]:
        instances = self.instances()
        replacements = {
            item["replaces_plugin"]: item for item in instances if item["replaces_plugin"]
        }
        local = [
            name for name in self.services.config.enabled_collections() if name not in replacements
        ]
        # Migrated instances occupy their original metadata precedence position.
        ordered = [
            replacements[name]["id"] if name in replacements else name
            for name in self.services.config.enabled_collections()
            if name not in replacements or replacements[name]["enabled"]
        ]
        return ordered + [
            item["id"]
            for item in instances
            if item["enabled"] and item["id"] not in ordered and item["id"] not in local
        ]

    def source(self, instance: str) -> RemoteCollection | None:
        return next(
            (RemoteCollection(self, item) for item in self.instances() if item["id"] == instance),
            None,
        )

    def set_enabled(self, instance: str, enabled: bool, confirmed: bool = False) -> dict:
        if not enabled and not confirmed:
            raise ValueError(
                "Confirm disabling this library and removing its ownership contribution"
            )
        with self.services.operation_lock, self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute(
                "SELECT 1 FROM collection_instances WHERE id=?", (instance,)
            ).fetchone():
                raise ValueError("Unknown collection instance")
            conn.execute(
                "UPDATE collection_instances SET enabled=? WHERE id=?", (enabled, instance)
            )
            if not enabled:
                conn.execute("DELETE FROM owned_copies WHERE collection=?", (instance,))
                conn.execute(
                    "UPDATE listening_entries SET active=0 WHERE collection=?", (instance,)
                )
                conn.execute("DELETE FROM collection_credits WHERE collection=?", (instance,))
                conn.execute(
                    "UPDATE collection_observation_state SET active=0 WHERE collection=?",
                    (instance,),
                )
                self.db.owned.apply(conn, self.enabled())
        return self.list()
