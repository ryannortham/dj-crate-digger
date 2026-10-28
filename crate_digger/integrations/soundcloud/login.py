"""Browser approval through SoundCloud's device-pairing endpoints; no NAS callback."""

import re
import time
import uuid
from collections.abc import Callable
from urllib.parse import quote

import httpx

from crate_digger.integrations.soundcloud.web_session import WebSession, response_session
from crate_digger.providers.playback import PlaybackUnavailable

PAIRING_API = "https://api-reg.soundcloud.com"
ACTIVATE = "https://secure.soundcloud.com/activate/"


def login(
    session: WebSession,
    client_id: str,
    notify: Callable[[str], None],
    verify: Callable[[str], None],
) -> dict:
    try:
        with httpx.Client(
            transport=session.transport,
            timeout=session.config.timeout_seconds,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            response = client.post(
                PAIRING_API + "/pairing/codes",
                params={"client_id": client_id},
                json={"device": {"id": str(uuid.uuid4()), "type": "cli", "name": "Crate Digger"}},
            )
            if response.status_code not in (200, 201):
                raise PlaybackUnavailable(
                    "SoundCloud browser sign-in is unavailable. Try again later."
                )
            pairing = response.json()
            code, poll_token = pairing["code"], pairing["poll_token"]
            if (
                not isinstance(code, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", code)
                or not isinstance(poll_token, str)
                or not poll_token
            ):
                raise ValueError
            interval = max(1, min(float(pairing.get("poll_interval_seconds", 3)), 10))
            deadline = time.monotonic() + 600
            notify(
                f"Open {ACTIVATE}{quote(code, safe='')} to sign in to SoundCloud "
                f"and approve Crate Digger (code {code}). Waiting for browser approval."
            )
            gateway_timeouts = 0
            while time.monotonic() < deadline:
                response = client.get(
                    PAIRING_API + "/pairing/codes/" + quote(code, safe=""),
                    params={"client_id": client_id, "poll_token": poll_token},
                )
                if response.status_code == 504:
                    gateway_timeouts += 1
                    if gateway_timeouts >= 5:
                        raise PlaybackUnavailable(
                            "SoundCloud sign-in repeatedly timed out. Try again later."
                        )
                elif response.status_code != 404:
                    if response.status_code != 200:
                        raise PlaybackUnavailable(
                            "SoundCloud could not complete browser sign-in. Try again."
                        )
                    status = response.json().get("status")
                    if status in ("expired", "declined", "cancelled"):
                        raise PlaybackUnavailable(
                            "SoundCloud sign-in expired or was declined. Start sign-in again."
                        )
                    if status == "activated":
                        response = client.post(
                            PAIRING_API + "/pairing/sign-in",
                            params={"client_id": client_id},
                            json={
                                "client_id": client_id,
                                "pairing_code": code,
                                "poll_token": poll_token,
                                "scope": "",
                            },
                        )
                        if not 200 <= response.status_code < 300:
                            raise PlaybackUnavailable(
                                "SoundCloud rejected the browser sign-in. Start again."
                            )
                        tokens = response_session(response)
                        verify(tokens["access_token"])
                        session.save_login(tokens, client_id)
                        return {
                            "logged_in": True,
                            "message": "SoundCloud account connected.",
                            "connection": session.status(),
                        }
                time.sleep(interval)
            raise PlaybackUnavailable(
                "SoundCloud browser sign-in timed out after ten minutes. Start again."
            )
    except PlaybackUnavailable:
        raise
    except Exception:
        raise PlaybackUnavailable(
            "SoundCloud browser sign-in could not complete. Try again later."
        ) from None
