"""Legitimate owner setup/login for existing API and browser fixtures."""

from fastapi.testclient import TestClient as BaseClient

from crate_digger.app.auth import OwnerAuth
from crate_digger.interfaces.api.app import create_app

PASSWORD = "fixture owner password"
ORIGIN = "http://localhost"


def create_owner_app(services, token=None):
    services.config.api.development = True
    services.config.api.public_origin = ORIGIN
    auth = OwnerAuth(services.db)
    if auth.owner() is None:
        auth.setup(auth.setup_code(), "owner", PASSWORD)
    return create_app(services, token)


class OwnerClient(BaseClient):
    """Synthetic browser bridge, signing in through real HTTP routes before library tests."""

    def __enter__(self):
        result = super().__enter__()
        csrf = self.get("/api/auth/state").json()["csrf"]
        response = self.post(
            "/api/auth/login",
            headers={"Origin": ORIGIN, "X-CSRF-Token": csrf},
            json={"username": "owner", "password": PASSWORD},
        )
        assert response.status_code == 200, response.text
        return result

    def request(self, method, url, **kwargs):
        # Playwright uses synthetic hostnames; the backend fixture uses explicit loopback dev.
        headers = dict(kwargs.get("headers") or {})
        if "origin" in headers or "Origin" in headers:
            headers.pop("origin", None)
            headers["Origin"] = ORIGIN
        kwargs["headers"] = headers
        return super().request(method, url, **kwargs)


def login_owner(client):
    csrf = client.get("/api/auth/state").json()["csrf"]
    response = client.post(
        "/api/auth/login",
        headers={"Origin": ORIGIN, "X-CSRF-Token": csrf},
        json={"username": "owner", "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf"]}
