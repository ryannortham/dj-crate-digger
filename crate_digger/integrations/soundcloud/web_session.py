"""Durable SoundCloud device sessions and bounded web-session renewal."""

import base64
import fcntl
import hashlib
import json
import math
import os
import secrets
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import time

import httpx

from crate_digger.providers.playback import PlaybackUnavailable

REFRESH_URL = "https://soundcloud.com/n/api/refresh-token"
SIGN_IN = "Sign in to SoundCloud from Settings → Connections, or run integrations login soundcloud."


def read_session(path: Path) -> dict:
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def write_session(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump(value, file)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


@contextmanager
def session_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def response_session(response: httpx.Response) -> dict:
    """Pairing/renewal may supply session JSON, auth cookies, or both."""
    try:
        payload = response.json() if response.content else {}
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    session = payload.get("session", payload)
    if not isinstance(session, dict):
        session = {}
    result = {}
    # Ignore unrelated cookies. Never forward a general browser cookie jar.
    cookies = {cookie.name: cookie.value for cookie in response.cookies.jar}
    for name, cookie in (("access_token", "oauth_token"), ("refresh_token", "oauth_refresh_token")):
        value = session.get(name) or payload.get(name) or cookies.get(cookie)
        if isinstance(value, str) and value and "\r" not in value and "\n" not in value:
            result[name] = value
    if not result.get("access_token"):
        raise PlaybackUnavailable("SoundCloud did not return an account session. " + SIGN_IN)
    lifetime = session.get("expires_in", payload.get("expires_in"))
    if lifetime is not None:
        lifetime = float(lifetime)
        if not math.isfinite(lifetime) or lifetime <= 0:
            raise PlaybackUnavailable("SoundCloud returned an invalid session lifetime.")
        result["expires_at"] = time() + lifetime
    else:
        # JWT expiry only schedules renewal; remote validation establishes authentication.
        try:
            part = str(result["access_token"]).split(".")[1]
            expiry = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))["exp"]
            if isinstance(expiry, (int, float)) and math.isfinite(expiry):
                result["expires_at"] = expiry
        except (ValueError, KeyError, IndexError, TypeError, UnicodeError):
            pass
    return result


class WebSession:
    def __init__(self, config, transport=None):
        self.config = config
        self.transport = transport

    def seed(self) -> str:
        return hashlib.sha256(self.config.account_token.read().encode()).hexdigest()

    def saved(self) -> dict:
        saved = read_session(self.config.session_path)
        if saved.get("mode") != "account" or saved.get("seed") != self.seed():
            return {}
        if not isinstance(saved.get("session_id"), str) or not saved["session_id"]:
            return {}
        for key in ("access_token", "refresh_token"):
            value = saved.get(key)
            if value is not None and (not isinstance(value, str) or not value):
                return {}
        expiry = saved.get("expires_at")
        if expiry is not None and (
            not isinstance(expiry, (int, float)) or not math.isfinite(expiry)
        ):
            return {}
        return saved

    def save_login(self, tokens: dict, client_id: str) -> None:
        from crate_digger.app import login_control

        with session_lock(self.config.session_path), login_control.commit():
            write_session(
                self.config.session_path,
                {
                    **tokens,
                    "mode": "account",
                    "seed": self.seed(),
                    "session_id": secrets.token_urlsafe(24),
                    "client_id": client_id,
                    "verified_at": time(),
                },
            )

    def identity(self) -> str:
        saved = self.saved()
        if saved.get("session_id"):
            # Segment leases survive access-token rotation but not a deliberate new login.
            return hashlib.sha256(("account-session:" + saved["session_id"]).encode()).hexdigest()
        legacy = self.config.account_token.read()
        if legacy:
            return hashlib.sha256(("account:" + legacy).encode()).hexdigest()
        raise PlaybackUnavailable(SIGN_IN)

    def token(
        self, rejected: str | None = None, verify: Callable[[str], None] | None = None
    ) -> str:
        try:
            with session_lock(self.config.session_path):
                saved = self.saved()
                if not saved:
                    legacy = self.config.account_token.read()
                    if legacy and legacy != rejected:
                        return legacy
                    raise PlaybackUnavailable(SIGN_IN)
                token = saved.get("access_token")
                expiry = saved.get("expires_at")
                if (
                    token
                    and token != rejected
                    and not saved.get("needs_login")
                    and (expiry is None or expiry > time() + 30)
                ):
                    return token
                refresh = saved.get("refresh_token")
                if not refresh:
                    saved["needs_login"] = True
                    write_session(self.config.session_path, saved)
                    raise PlaybackUnavailable(
                        "SoundCloud requires a new account sign-in. " + SIGN_IN
                    )
                # A timeout may follow a successful rotation. Never reuse the old refresh token.
                saved.pop("refresh_token", None)
                saved.pop("access_token", None)
                saved["needs_login"] = True
                write_session(self.config.session_path, saved)
                with httpx.Client(
                    transport=self.transport,
                    timeout=self.config.timeout_seconds,
                    follow_redirects=False,
                    trust_env=False,
                    cookies={"oauth_token": token or "", "oauth_refresh_token": refresh},
                ) as client:
                    response = client.post(
                        REFRESH_URL,
                        headers={
                            "Origin": "https://soundcloud.com",
                            "Referer": "https://soundcloud.com/",
                        },
                    )
                if response.status_code != 200:
                    raise PlaybackUnavailable(
                        "SoundCloud could not renew the account session. " + SIGN_IN
                    )
                tokens = response_session(response)
                if tokens["access_token"] == rejected:
                    raise PlaybackUnavailable(
                        "SoundCloud did not renew the rejected session. " + SIGN_IN
                    )
                if verify:
                    verify(tokens["access_token"])
                saved.pop("expires_at", None)
                saved.update(tokens, needs_login=False, renewed_at=time(), verified_at=time())
                write_session(self.config.session_path, saved)
                return tokens["access_token"]
        except PlaybackUnavailable:
            raise
        except Exception:
            raise PlaybackUnavailable(
                "SoundCloud session renewal is unavailable. " + SIGN_IN
            ) from None

    def reject(self, token: str) -> None:
        with session_lock(self.config.session_path):
            saved = self.saved()
            if saved.get("access_token") == token:
                saved["needs_login"] = True
                write_session(self.config.session_path, saved)

    def status(self) -> dict:
        saved = self.saved()
        expiry = saved.get("expires_at")
        connected = bool(saved.get("access_token") and not saved.get("needs_login"))
        renewable = bool(saved.get("refresh_token"))
        expired = isinstance(expiry, (int, float)) and expiry <= time()
        connected = connected and (not expired or renewable)
        return {
            "connected": connected,
            "features": [
                {"label": "Account sign-in", "status": "verified" if connected else "unverified"},
                {
                    "label": "Automatic session renewal",
                    "status": "verified"
                    if saved.get("renewed_at") and connected and renewable
                    else "unverified"
                    if renewable or not saved
                    else "unsupported",
                    "detail": "Renews automatically when required."
                    if renewable
                    else "Available renewal options are checked after sign-in."
                    if not saved
                    else "SoundCloud did not supply renewal credentials. The saved session is reused until SoundCloud requires a new sign-in.",
                },
            ],
        }
