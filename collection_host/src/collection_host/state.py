"""Atomic per-user state and certificate identity; never log state contents."""

import hashlib
import json
import os
import secrets
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

DEFAULT_LIMITS = {
    "memory_bytes": 2 * 1024**3,
    "source_bytes": 4 * 1024**3,
    "response_bytes": 256 * 1024**2,
    "tracks": 500000,
    "history": 2000000,
    "seconds": 120,
    "requests": 4,
}


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + "." + secrets.token_hex(8))
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def verifier(credential):
    return hashlib.sha256(credential.encode()).hexdigest()


class StateLock:
    """Synchronise the CLI and running listener without losing revocations."""

    def __init__(self, state):
        self.state = state
        self.thread = threading.RLock()

    def __enter__(self):
        self.thread.acquire()
        self.file = open(self.state.directory / "state.lock", "a+b")
        if os.name == "nt":
            import msvcrt

            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(self.file.fileno(), fcntl.LOCK_EX)
        if self.state.path.exists():
            self.state.data = json.loads(self.state.path.read_text())
        return self

    def __exit__(self, *args):
        if os.name == "nt":
            import msvcrt

            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
        self.file.close()
        self.thread.release()


class State:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name != "nt":
            self.directory.chmod(0o700)
        self.lock = StateLock(self)
        self.path = self.directory / "state.json"
        with self.lock:
            if self.path.exists():
                self.data = json.loads(self.path.read_text())
            else:
                self.data = {"host_id": str(uuid4()), "connections": {}, "pending": None}
                self.save()
            self.config_path = self.directory / "config.json"
            if not self.config_path.exists():
                paths = [Path.home() / "Library/Pioneer/rekordbox"]
                if os.environ.get("APPDATA"):
                    paths.append(Path(os.environ["APPDATA"]) / "Pioneer/rekordbox")
                collections = [
                    {
                        "collection_id": str(uuid4()),
                        "reader": "rekordbox",
                        "label": "rekordbox",
                        "path": str(p),
                    }
                    for p in paths
                    if (p / "master.db").is_file()
                ]
                atomic(
                    self.config_path,
                    json.dumps(
                        {"bind": "127.0.0.1", "port": 9443, "collections": collections}
                    ).encode(),
                )
            self.config = json.loads(self.config_path.read_text())
            self.limits = DEFAULT_LIMITS | self.config.get("limits", {})
            if any(type(v) is not int or v <= 0 for v in self.limits.values()):
                raise ValueError("limits must be positive integers")
            ids = [c["collection_id"] for c in self.config["collections"]]
            for identity in ids:
                UUID(identity)
            if len(ids) != len(set(ids)):
                raise ValueError("duplicate collection identity")
            self.certificate()

    def save(self):
        atomic(self.path, json.dumps(self.data).encode())

    def certificate(self, *, renew=False):
        self.cert = self.directory / "certificate.pem"
        self.key = self.directory / "private-key.pem"
        if not renew and self.cert.exists() and self.key.exists():
            return
        # A partially lost identity must never be silently rotated.
        if not renew and (
            self.cert.exists()
            or self.key.exists()
            or self.data["connections"]
            or self.data.get("pending")
        ):
            raise RuntimeError("TLS identity incomplete; explicit reset and re-pair required")
        private = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, self.data["host_id"])])
        now = datetime.now(UTC)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(subject)
            .public_key(private.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(days=365))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .sign(private, hashes.SHA256())
        )
        atomic(
            self.key,
            private.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            ),
        )
        atomic(self.cert, cert.public_bytes(serialization.Encoding.PEM))

    def renew_certificate(self):
        """Explicit local operation; retain host/library IDs and revoked tombstones."""
        with self.lock:
            for connection in self.data["connections"].values():
                connection["revoked"] = True
            self.data["pending"] = None
            self.save()
            self.certificate(renew=True)

    def authorised(self, credential, revoke=False):
        if not credential or len(credential) > 1024:
            return False
        digest = verifier(credential)
        with self.lock:
            record = self.data["connections"].get(digest)
            if record is None:
                return False
            if revoke:
                record["revoked"] = True
                self.save()
                return True
            return not record["revoked"]
