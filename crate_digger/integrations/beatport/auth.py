"""Application and account OAuth tokens, serialised across workers and processes."""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import time
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

API = "https://api.beatport.com/v4"
ACCOUNT_TOKEN_URL = API + "/auth/o/token/"
REDIRECT_URI = API + "/auth/o/post-message/"
TOKEN_URL = "https://account.beatport.com/o/token/"  # noqa: S105 - Public OAuth endpoint URL, not a credential.


class BeatportError(RuntimeError):
    """Safe operational error, without response bodies, credentials or signed URLs."""


def read_session(path: Path) -> dict:
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        return saved if isinstance(saved, dict) else {}
    except (OSError, ValueError):
        return {}


def write_session(path: Path, saved: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            json.dump(saved, file)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


@contextmanager
def session_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600), "a") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(file, fcntl.LOCK_UN)


class ApplicationSession:
    def __init__(self, config, transport: httpx.BaseTransport | None = None):
        self.config = config
        self.transport = transport

    def identity(self) -> str:
        if self.config.auth_mode == "account":
            values = [self.config.username.read(), self.config.password.read()]
            if not all(values):
                raise BeatportError("Save your Beatport username and password for account login.")
            values = ["account", *values, self.config.client_id.read()]
        else:
            values = [self.config.client_id.read(), self.config.client_secret.read()]
            if not all(values):
                raise BeatportError(
                    "For application mode, Beatport must issue a client ID and secret. "
                    "A website login is insufficient in this mode; choose account mode "
                    "to use your Beatport username and password."
                )
        return hashlib.sha256(json.dumps(values).encode()).hexdigest()

    def token(self, rejected: str | None = None, *, reconnect: bool = False) -> str:
        identity = self.identity()
        path = self.config.session_path
        with session_lock(path):
            saved = read_session(path)
            if saved.get("application") != identity:
                saved = {}
            token = saved.get("access_token")
            if (
                not reconnect
                and isinstance(token, str)
                and token
                and token != rejected
                and isinstance(saved.get("expires_at"), (int, float))
                and saved["expires_at"] > time() + 30
            ):
                return token
            refresh = saved.get("refresh_token") if not reconnect else None
            if reconnect or rejected:
                saved.pop("access_token", None)
                saved.pop("verified", None)
                write_session(path, saved)
            account = self.config.auth_mode == "account"
            client_id = saved.get("oauth_client_id") if account else self.config.client_id.read()
            data = {
                "client_id": client_id,
                "grant_type": "refresh_token" if refresh else "client_credentials",
            }
            if not account:
                data["client_secret"] = self.config.client_secret.read()
            if refresh:
                data["refresh_token"] = refresh
                # A refresh token is single use. Persist its consumption before the request,
                # including a timeout where the server may already have rotated it.
                saved.pop("refresh_token", None)
                saved.pop("access_token", None)
                write_session(path, saved)
            try:
                with httpx.Client(
                    transport=self.transport,
                    timeout=self.config.timeout_seconds,
                    follow_redirects=False,
                    trust_env=False,
                ) as client:
                    if account and not refresh:
                        client_id, code = self._account_code(client)
                        data = {
                            "client_id": client_id,
                            "code": code,
                            "grant_type": "authorization_code",
                            "redirect_uri": REDIRECT_URI,
                        }
                    response = client.post(ACCOUNT_TOKEN_URL if account else TOKEN_URL, data=data)
                if response.status_code != 200:
                    raise BeatportError(
                        "Beatport rejected the connection. Check the selected login mode, "
                        "credentials and permissions, then reconnect."
                        if response.status_code in (400, 401, 403)
                        else "Beatport token service is unavailable or rate limited. Try again later."
                    )
                payload = response.json()
                token = payload.get("access_token")
                lifetime = min(float(payload["expires_in"]), 600)
                if (
                    not isinstance(token, str)
                    or not token
                    or lifetime <= 0
                    or not math.isfinite(lifetime)
                    or payload.get("token_type", "Bearer").lower() != "bearer"
                ):
                    raise ValueError
            except BeatportError:
                raise
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                raise BeatportError(
                    "Beatport could not establish an application session. Reconnect and retry."
                ) from None
            saved = {
                "oauth_client_id": client_id,
                "application": identity,
                "access_token": token,
                "expires_at": time() + lifetime,
                "scope": str(payload.get("scope") or ""),
                "verified": saved.get("verified", {}),
                "checked_at": saved.get("checked_at"),
            }
            if isinstance(payload.get("refresh_token"), str) and payload["refresh_token"]:
                saved["refresh_token"] = payload["refresh_token"]
            write_session(path, saved)
            return token

    def _account_code(self, client: httpx.Client) -> tuple[str, str]:
        """Use the public docs OAuth client, with credentials sent only to Beatport."""
        client_id = self.config.client_id.read()
        if not client_id:
            page = client.get(API + "/docs/")
            if page.status_code != 200:
                raise BeatportError("Beatport developer login is unavailable. Retry later.")
            # Never follow script links to another origin or execute returned JavaScript.
            scripts = re.findall(r"""<script\b[^>]*\bsrc=["']([^"']+)""", page.text)
            for src in scripts[:10]:
                url = urljoin(str(page.url), src)
                parsed = urlsplit(url)
                if (
                    parsed.scheme != "https"
                    or parsed.netloc != "api.beatport.com"
                    or not parsed.path.endswith(".js")
                ):
                    continue
                script = client.get(url)
                if script.status_code != 200:
                    continue
                match = re.search(
                    r"""\bAPI_CLIENT_ID\s*:\s*["']([A-Za-z0-9_-]+)["']""", script.text
                )
                if match:
                    client_id = match[1]
                    break
            if not client_id:
                raise BeatportError(
                    "Beatport's public developer client could not be found. "
                    "Its login flow may have changed."
                )
        response = client.post(
            API + "/auth/login/",
            json={"username": self.config.username.read(), "password": self.config.password.read()},
        )
        if response.status_code != 200:
            raise BeatportError("Beatport account login failed. Check your credentials and retry.")
        payload = response.json()
        if not isinstance(payload, dict) or not payload.get("username"):
            raise BeatportError("Beatport account login failed. Check your credentials and retry.")
        response = client.get(
            API + "/auth/o/authorize/",
            params={"response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT_URI},
        )
        location = urlsplit(urljoin(API + "/", response.headers.get("location", "")))
        expected = urlsplit(REDIRECT_URI)
        if response.status_code not in (302, 303) or (
            location.scheme,
            location.netloc,
            location.path,
        ) != (expected.scheme, expected.netloc, expected.path):
            raise BeatportError(
                "Beatport did not authorise the developer login. Reconnect or try again later."
            )
        codes = parse_qs(location.query).get("code", [])
        if len(codes) != 1 or not codes[0]:
            raise BeatportError("Beatport did not return an authorisation code. Reconnect.")
        return client_id, codes[0]

    def verified(self, capabilities: dict[str, str]) -> None:
        with session_lock(self.config.session_path):
            saved = read_session(self.config.session_path)
            if saved.get("application") != self.identity():
                return
            saved["verified"] = capabilities
            saved["checked_at"] = time()
            write_session(self.config.session_path, saved)
