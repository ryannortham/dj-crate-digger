"""Persistent single-owner credentials. No library or vendor access belongs here."""

from __future__ import annotations

import hashlib
import os
import secrets
import time
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from crate_digger.db import Database

HASHER = PasswordHasher()
DUMMY_HASH = HASHER.hash(secrets.token_urlsafe(32))


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password: str) -> str:
    if not 8 <= len(password) <= 1024:
        raise ValueError("Use a password of 8 to 1024 characters")
    return HASHER.hash(password)


def matches(encoded: str, password: str) -> bool:
    try:
        return len(password) <= 1024 and HASHER.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False


class OwnerAuth:
    def __init__(self, db: Database):
        self.db = db

    def owner(self) -> str | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT username FROM auth_owner WHERE id=1").fetchone()
        return row[0] if row else None

    def setup_code(self) -> str:
        code = secrets.token_urlsafe(32)
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM auth_owner").fetchone():
                raise ValueError("Owner already configured; use owner reset-password")
            conn.execute("DELETE FROM auth_setup")
            conn.execute("INSERT INTO auth_setup VALUES(1,?,?)", (digest(code), time.time() + 900))
        return code

    def setup(self, code: str, username: str, password: str) -> None:
        username = self.valid_username(username)
        encoded = password_hash(password)
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT verifier,expires FROM auth_setup WHERE id=1").fetchone()
            if (
                not row
                or row[1] <= time.time()
                or not secrets.compare_digest(row[0], digest(code))
                or conn.execute("SELECT 1 FROM auth_owner").fetchone()
            ):
                raise ValueError("Invalid credentials or setup code")
            conn.execute("INSERT INTO auth_owner VALUES(1,?,?)", (username, encoded))
            conn.execute("DELETE FROM auth_setup")

    @staticmethod
    def valid_username(username: str) -> str:
        username = username.strip()
        if not 1 <= len(username) <= 100:
            raise ValueError("Username must contain 1 to 100 characters")
        return username

    def verify(self, username: str, password: str) -> bool:
        with self.db.read() as conn:
            row = conn.execute("SELECT username,password FROM auth_owner WHERE id=1").fetchone()
        valid = matches(row[1] if row else DUMMY_HASH, password)
        return bool(row and secrets.compare_digest(row[0].encode(), username.encode()) and valid)

    def throttle(self, address: str, account: str) -> bool:
        """Bounded persisted fixed windows; failures cannot permanently lock an account."""
        now = time.time()
        address_key = "address:" + digest(address)
        account_key = "account:" + digest(account.casefold())
        keys = (address_key, account_key)
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM auth_attempts WHERE expires<=?", (now,))
            for key in keys:
                row = conn.execute("SELECT count FROM auth_attempts WHERE key=?", (key,)).fetchone()
                if row and row[0] >= 10:
                    return False
            # Bound storage under rotating account/address sprays without locking out the owner.
            total = conn.execute("SELECT count(*) FROM auth_attempts").fetchone()[0]
            if total >= 10000:
                owner = conn.execute("SELECT username FROM auth_owner WHERE id=1").fetchone()
                owner_key = "account:" + digest(owner[0].casefold()) if owner else account_key
                excess = total - 9998
                conn.execute(
                    "DELETE FROM auth_attempts WHERE key IN ("
                    "SELECT key FROM auth_attempts WHERE key NOT IN (?, ?, ?) "
                    "ORDER BY expires ASC LIMIT ?)",
                    (address_key, account_key, owner_key, excess),
                )
            for key in keys:
                conn.execute(
                    "INSERT INTO auth_attempts VALUES(?,1,?) ON CONFLICT(key) "
                    "DO UPDATE SET count=count+1",
                    (key, now + 300),
                )
        return True

    def session(self, raw: str) -> dict | None:
        if not raw:
            return None
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM auth_sessions WHERE verifier=? AND expires>?",
                (digest(raw), time.time()),
            ).fetchone()
        return dict(row) if row else None

    def login(self, remember: bool, username: str | None = None, password: str = "") -> str:
        raw = secrets.token_urlsafe(32)
        now = time.time()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if username is not None:
                row = conn.execute("SELECT username,password FROM auth_owner WHERE id=1").fetchone()
                valid = matches(row[1] if row else DUMMY_HASH, password)
                if (
                    not row
                    or not secrets.compare_digest(row[0].encode(), username.encode())
                    or not valid
                ):
                    raise ValueError("Invalid credentials or setup code")
            conn.execute("DELETE FROM auth_sessions WHERE expires<=?", (now,))
            conn.execute(
                "INSERT INTO auth_sessions VALUES(?,?,?)",
                (digest(raw), now + (30 * 86400 if remember else 12 * 3600), 0),
            )
        return raw

    def recent(self, raw: str) -> bool:
        session = self.session(raw)
        return bool(session and session["verified_until"] > time.time())

    def confirm(self, raw: str, password: str) -> bool:
        if not self.verify(self.owner() or "", password):
            return False
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE auth_sessions SET verified_until=? WHERE verifier=?",
                (time.time() + 300, digest(raw)),
            )
        return True

    def logout(self, raw: str, all_browsers: bool = False) -> None:
        with self.db.connect() as conn:
            if all_browsers:
                conn.execute("DELETE FROM auth_sessions")
            else:
                conn.execute("DELETE FROM auth_sessions WHERE verifier=?", (digest(raw),))

    def change(self, *, username: str | None = None, password: str | None = None) -> None:
        encoded = password_hash(password) if password is not None else None
        name = self.valid_username(username) if username is not None else None
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("SELECT 1 FROM auth_owner").fetchone():
                raise ValueError("Owner is not configured")
            if name is not None:
                conn.execute("UPDATE auth_owner SET username=? WHERE id=1", (name,))
            if encoded is not None:
                conn.execute("UPDATE auth_owner SET password=? WHERE id=1", (encoded,))
                conn.execute("DELETE FROM auth_sessions")


class InstanceKey:
    """File-authoritative key, serialised across processes; legacy input is imported once."""

    def __init__(self, db: Database, legacy: str | None):
        self.db = db
        self.path = db.path.with_name(db.path.name + ".api-key")
        self.lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock(), db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            migrated = conn.execute("SELECT 1 FROM auth_key_migration").fetchone()
            if not self.path.exists():
                if migrated:
                    raise RuntimeError("App-managed API key is missing; restore its protected file")
                self._write(legacy or secrets.token_urlsafe(48))
            os.chmod(self.path, 0o600)
            conn.execute("INSERT OR IGNORE INTO auth_key_migration VALUES(1)")
        self.legacy_ignored = bool(legacy)

    @staticmethod
    def migrated(path: Path) -> bool:
        if not path.is_file():
            return False
        with Database(path).read() as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='auth_key_migration'"
            ).fetchone():
                return False
            return bool(conn.execute("SELECT 1 FROM auth_key_migration").fetchone())

    def lock(self):
        import fcntl
        from contextlib import contextmanager

        @contextmanager
        def locked():
            fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                os.close(fd)

        return locked()

    def _write(self, value: str) -> None:
        import tempfile

        fd, name = tempfile.mkstemp(prefix=".api-key-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w") as file:
                file.write(value)
                file.flush()
                os.fsync(file.fileno())
            os.replace(name, self.path)
        finally:
            Path(name).unlink(missing_ok=True)

    def reveal(self) -> str:
        with self.lock():
            value = self.path.read_text()
            if not value or value != value.strip():
                raise RuntimeError("App-managed API key is invalid; restore its protected file")
            return value

    def verify(self, supplied: str) -> bool:
        return secrets.compare_digest(supplied.encode(), ("Bearer " + self.reveal()).encode())

    def rotate(self) -> str:
        value = secrets.token_urlsafe(48)
        with self.lock():
            self._write(value)
        return value
