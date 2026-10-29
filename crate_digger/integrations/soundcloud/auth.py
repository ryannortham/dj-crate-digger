"""SoundCloud application tokens, reused and refreshed across playback requests."""

import fcntl
import hashlib
import json
import math
import os
from tempfile import NamedTemporaryFile
from time import time

import httpx

from crate_digger.providers.playback import PlaybackUnavailable

TOKEN_URL = "https://secure.soundcloud.com/oauth/token"  # noqa: S105 - Public OAuth endpoint URL, not a credential.


class ApplicationSession:
    def __init__(self, config, transport=None):
        self.config = config
        self.transport = transport

    def identity(self) -> str:
        credentials = (self.config.client_id.read(), self.config.client_secret.read())
        if not all(credentials):
            raise PlaybackUnavailable(
                "Save a registered SoundCloud application's client ID and secret in Settings "
                "to enable playback. External listening links work without them."
            )
        return hashlib.sha256(json.dumps(credentials).encode()).hexdigest()

    def token(self, rejected: str | None = None) -> str:
        identity = self.identity()
        path = self.config.session_path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with os.fdopen(
                os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600), "a"
            ) as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                try:
                    saved = json.loads(path.read_text())
                    if not isinstance(saved, dict) or saved.get("application") != identity:
                        saved = {}
                except (OSError, ValueError):
                    saved = {}
                token = saved.get("access_token")
                if (
                    isinstance(token, str)
                    and token
                    and token != rejected
                    and isinstance(saved.get("expires_at"), (int, float))
                    and saved["expires_at"] > time() + 30
                ):
                    return token
                refresh = saved.get("refresh_token")
                data = {"grant_type": "client_credentials"}
                auth: httpx.Auth | None = httpx.BasicAuth(
                    self.config.client_id.read(), self.config.client_secret.read()
                )
                if refresh:
                    data = {
                        "grant_type": "refresh_token",
                        "refresh_token": refresh,
                        "client_id": self.config.client_id.read(),
                        "client_secret": self.config.client_secret.read(),
                    }
                    auth = None
                # Refresh tokens are single use, including requests that time out after rotation.
                self._save({"application": identity})
                with httpx.Client(
                    auth=auth,
                    transport=self.transport,
                    timeout=self.config.timeout_seconds,
                    follow_redirects=False,
                    trust_env=False,
                ) as client:
                    response = client.post(TOKEN_URL, data=data)
                if response.status_code != 200:
                    raise PlaybackUnavailable(
                        "SoundCloud rejected the application connection. Check its credentials "
                        "and permissions, or retry later if rate limited."
                    )
                payload = response.json()
                token = payload["access_token"]
                lifetime = float(payload["expires_in"])
                if (
                    not isinstance(token, str)
                    or not token
                    or not math.isfinite(lifetime)
                    or lifetime <= 0
                ):
                    raise ValueError
                self._save(
                    {
                        "application": identity,
                        "access_token": token,
                        "expires_at": time() + lifetime,
                        "refresh_token": payload.get("refresh_token"),
                    }
                )
                return token
        except PlaybackUnavailable:
            raise
        except (OSError, httpx.HTTPError, ValueError, KeyError, TypeError):
            raise PlaybackUnavailable(
                "SoundCloud could not establish an application session. Check the connection "
                "and session file permissions, then retry."
            ) from None

    def _save(self, data: dict) -> None:
        path = self.config.session_path
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
                temporary = file.name
                json.dump(data, file)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, path)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
