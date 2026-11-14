"""Persist an identical registration until an authenticated acknowledgement arrives."""

import json
import secrets
import urllib.error
import urllib.request
from datetime import UTC, datetime
from urllib.parse import urlsplit

from collection_host.state import verifier
from collection_host.wire import utc


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("registration redirects are forbidden")


def prepare(state, material):
    if type(material.get("schema_version")) is not int or material["schema_version"] != 1:
        raise ValueError("unsupported pairing version")
    if not all(
        isinstance(material.get(k), str) and material[k]
        for k in ("origin", "attempt_id", "token", "expires_at")
    ):
        raise ValueError("incomplete pairing file")
    origin = urlsplit(material["origin"])
    if (
        origin.scheme != "https"
        or not origin.hostname
        or origin.username
        or origin.password
        or origin.query
        or origin.fragment
        or origin.path not in ("", "/")
    ):
        raise ValueError("pairing origin must be an HTTPS origin")
    utc(material["expires_at"])
    if datetime.fromisoformat(material["expires_at"].replace("Z", "+00:00")) <= datetime.now(UTC):
        raise ValueError("pairing expired; request a new file")
    with state.lock:
        pending = state.data["pending"]
        if pending and pending["material"] == material:
            return
        if pending:
            expiry = datetime.fromisoformat(
                pending["material"]["expires_at"].replace("Z", "+00:00")
            )
            if expiry > datetime.now(UTC):
                raise ValueError("another pairing is pending")
        credential = secrets.token_urlsafe(32)
        state.data["pending"] = {
            "material": material,
            "payload": {
                "attempt_id": material["attempt_id"],
                "host_id": state.data["host_id"],
                "certificate_pem": state.cert.read_text(),
                "credential": credential,
                "label": state.config.get("label", "Collection host"),
            },
        }
        state.save()


def register(state, opener=None):
    with state.lock:
        pending = state.data["pending"]
        if not pending:
            return False
        material, payload = pending["material"], pending["payload"]
        expiry = datetime.fromisoformat(material["expires_at"].replace("Z", "+00:00"))
        if expiry <= datetime.now(UTC):
            state.data["pending"] = None
            state.save()
            raise ValueError("pairing expired; request a new file")
        request = urllib.request.Request(
            material["origin"].rstrip("/") + "/api/collection-hosts/register",
            data=json.dumps(payload).encode(),
            headers={
                "Authorization": "Bearer " + material["token"],
                "Content-Type": "application/json",
            },
            method="POST",
        )
        # urllib's default HTTPS handler validates public CA and hostname.
        opener = opener or urllib.request.build_opener(NoRedirect())
        with opener.open(request, timeout=20) as response:
            raw = response.read(65537)
            if len(raw) > 65536:
                raise ValueError("registration response too large")
            ack = json.loads(raw)
        if (
            ack.get("attempt_id") != material["attempt_id"]
            or ack.get("status") != "registered"
            or not ack.get("connection_id")
        ):
            raise ValueError("invalid registration acknowledgement")
        state.data["connections"][verifier(payload["credential"])] = {
            "revoked": False,
            "attempt_id": material["attempt_id"],
        }
        state.data["pending"] = None
        state.save()
        return True
