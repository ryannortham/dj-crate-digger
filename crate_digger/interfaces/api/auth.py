"""Owner-only browser operations and shared API/MCP authentication enforcement."""

from __future__ import annotations

import hmac
import secrets
import time
from collections.abc import Callable
from urllib.parse import urlsplit

import anyio
from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.types import ASGIApp, Receive, Scope, Send

from crate_digger.app.auth import InstanceKey, OwnerAuth, digest
from crate_digger.app.config import ApiConfig

COOKIE = "crate-digger-session"
REVOCATION_INTERVAL = 10
PUBLIC = {"/", "/health", "/api/auth/state", "/api/auth/login", "/api/auth/setup"}
CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' https://resources.tidal.com https://geo-media.beatport.com "
    "https://i1.sndcdn.com https://i2.sndcdn.com; "
    "media-src 'self' blob:; "
    "connect-src 'self'; "
    "worker-src 'self' blob:; "
    "font-src 'self'; "
    "manifest-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'; "
    "form-action 'self'"
)
SECURITY_HEADERS = (
    (b"content-security-policy", CSP.encode()),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"permissions-policy", b"geolocation=(), microphone=(), camera=()"),
)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                existing = {name.lower() for name, _ in message.get("headers", [])}
                extra = [(name, value) for name, value in SECURITY_HEADERS if name not in existing]
                if extra:
                    message["headers"] = list(message.get("headers", [])) + extra
            await send(message)

        await self.app(scope, receive, send_with_headers)


def bootstrap_csrf(key: InstanceKey) -> str:
    value = f"{int(time.time())}.{secrets.token_urlsafe(24)}"
    signature = hmac.digest(key.reveal().encode(), value.encode(), "sha256").hex()
    return value + "." + signature


def valid_bootstrap_csrf(key: InstanceKey, token: str) -> bool:
    try:
        issued, nonce, signature = token.split(".")
        if not 0 <= time.time() - int(issued) < 900 or not nonce:
            return False
    except (ValueError, TypeError):
        return False
    expected = hmac.digest(key.reveal().encode(), f"{issued}.{nonce}".encode(), "sha256").hex()
    return secrets.compare_digest(expected.encode(), signature.encode())


def validate_origin(config: ApiConfig) -> None:
    origin = urlsplit(config.public_origin)
    if (
        origin.path
        or origin.query
        or origin.fragment
        or not origin.hostname
        or origin.username
        or origin.password
    ):
        raise ValueError("api.public_origin must be an origin without a path")
    if config.development:
        if origin.scheme != "http" or origin.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Development authentication requires an explicit HTTP loopback origin")
    elif origin.scheme != "https":
        raise ValueError("Production authentication requires an HTTPS public origin")


def require_browser_owner(request: Request, *, recent_password: bool = False) -> str:
    """Host-management seam: integration/enrolment credentials never grant owner authority."""
    raw = getattr(request.state, "owner_session", "")
    auth = request.app.state.owner_auth
    if not raw or not auth.session(raw):
        raise HTTPException(401, "Browser owner authentication required")
    if recent_password and not auth.recent(raw):
        raise HTTPException(403, "Verify your current password")
    return raw


class AuthMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        auth: OwnerAuth,
        key: InstanceKey,
        config: ApiConfig,
        enrolment_verifier: Callable[[Request], bool] | None = None,
    ):
        self.app, self.auth, self.key, self.config = app, auth, key, config
        self.enrolment_verifier = enrolment_verifier

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        path = request.url.path
        public = path in PUBLIC or path.startswith("/assets/")
        raw = request.cookies.get(COOKIE, "")
        browser = path.startswith("/api/") and await anyio.to_thread.run_sync(
            self.auth.session, raw
        )
        bearer = request.headers.get("authorization", "")
        integration = bool(bearer) and await anyio.to_thread.run_sync(self.key.verify, bearer)
        enrolment = (
            path == "/api/collection-hosts/register"
            and request.method == "POST"
            and self.enrolment_verifier is not None
            and self.enrolment_verifier(request)
        )
        scope.setdefault("state", {})["owner_session"] = raw if browser and not integration else ""
        error = None
        if not public and (
            not (browser or integration or enrolment)
            or (not enrolment and await anyio.to_thread.run_sync(self.auth.owner) is None)
        ):
            error = (401, "Unauthorised")
        if (
            browser
            and not integration
            and (
                request.headers.get("origin", self.config.public_origin)
                != self.config.public_origin
                or request.headers.get("sec-fetch-site", "same-origin")
                not in {"same-origin", "none"}
            )
        ):
            error = (403, "Invalid browser origin")
        # Bootstrap endpoints also require origin + CSRF, never bearer exemption.
        bootstrap = path in {"/api/auth/login", "/api/auth/setup"}
        if request.method not in {"GET", "HEAD", "OPTIONS"} and (
            bootstrap or (browser and not integration)
        ):
            supplied = request.headers.get("x-csrf-token", "")
            valid_csrf = (
                secrets.compare_digest(digest("csrf:" + raw).encode(), supplied.encode())
                if browser
                else valid_bootstrap_csrf(self.key, supplied)
            )
            if request.headers.get("origin") != self.config.public_origin or not valid_csrf:
                error = (403, "Invalid origin or CSRF token")
        if error:
            await JSONResponse(
                {"detail": error[1]}, error[0], headers={"Cache-Control": "no-store"}
            )(scope, receive, send)
            return
        if public or enrolment:
            await self.app(scope, receive, send)
            return

        await self._serve_authenticated(
            scope,
            receive,
            send,
            self.key.verify if integration else self.auth.session,
            bearer if integration else raw,
        )

    async def _serve_authenticated(self, scope, receive, send, verify, credential) -> None:
        started = False
        complete = False
        revoked = False
        send_lock = anyio.Lock()

        async def tracked_send(message):
            nonlocal started, complete
            async with send_lock:
                if revoked:
                    return
                if message["type"] == "http.response.start":
                    started = True
                    message["headers"] = [
                        (name, value)
                        for name, value in message.get("headers", [])
                        if name.lower() != b"cache-control"
                    ] + [(b"cache-control", b"no-store")]
                elif message["type"] == "http.response.body" and not message.get(
                    "more_body", False
                ):
                    complete = True
                await send(message)

        async def finish_revoked() -> None:
            nonlocal complete
            with anyio.CancelScope(shield=True):
                async with send_lock:
                    if complete:
                        return
                    if started:
                        await send({"type": "http.response.body", "body": b"", "more_body": False})
                    else:
                        await JSONResponse({"detail": "Unauthorised"}, 401)(scope, receive, send)
                    complete = True

        # A separate clock cancels even an idle SSE/upstream read, not only emitted chunks.
        async with anyio.create_task_group() as group:

            async def monitor() -> None:
                nonlocal revoked, complete
                while True:
                    await anyio.sleep(REVOCATION_INTERVAL)
                    valid = await anyio.to_thread.run_sync(verify, credential)
                    if not valid:
                        revoked = True
                        group.cancel_scope.cancel()
                        # Close the downstream response before waiting for a shielded sync
                        # upstream iterator or its cleanup to return.
                        await finish_revoked()
                        return

            group.start_soon(monitor)
            try:
                await self.app(scope, receive, tracked_send)
            finally:
                group.cancel_scope.cancel()
        if started and not complete:
            await send({"type": "http.response.body", "body": b"", "more_body": False})


class LoginBody(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=1024)
    remember: bool = False


class SetupBody(LoginBody):
    code: str = Field(max_length=200)


class PasswordBody(BaseModel):
    password: str = Field(max_length=1024)


class ChangeBody(BaseModel):
    username: str | None = Field(default=None, max_length=100)
    password: str | None = Field(default=None, max_length=1024)


def register(
    app: FastAPI,
    auth: OwnerAuth,
    key: InstanceKey,
    config: ApiConfig,
    enrolment_verifier: Callable[[Request], bool] | None = None,
) -> None:
    validate_origin(config)

    @app.exception_handler(RequestValidationError)
    async def invalid_credentials(request: Request, error: RequestValidationError):
        if (
            request.url.path.startswith("/api/auth/")
            or request.url.path == "/api/collection-hosts/register"
        ):
            return JSONResponse(
                {"detail": "Check the credential fields"},
                422,
                headers={"Cache-Control": "no-store"},
            )
        return await request_validation_exception_handler(request, error)

    app.state.owner_auth = auth
    app.state.instance_key = key
    app.add_middleware(
        AuthMiddleware, auth=auth, key=key, config=config, enrolment_verifier=enrolment_verifier
    )
    app.add_middleware(SecurityHeadersMiddleware)

    def result(body: dict) -> JSONResponse:
        return JSONResponse(body, headers={"Cache-Control": "no-store"})

    def signed_in(remember: bool, username: str, password: str) -> JSONResponse:
        try:
            raw = auth.login(remember, username, password)
        except ValueError as error:
            raise HTTPException(401, "Invalid credentials or setup code") from error
        session = auth.session(raw)
        if not session:
            raise HTTPException(401, "Session revoked")
        response = result(
            {
                "authenticated": True,
                "username": auth.owner(),
                "csrf": digest("csrf:" + raw),
                "expires": session["expires"],
            }
        )
        response.set_cookie(
            COOKIE,
            raw,
            httponly=True,
            secure=not config.development,
            samesite="lax",
            max_age=30 * 86400 if remember else None,
        )
        return response

    def attempt(request: Request, username: str) -> None:
        # Uvicorn accepts forwarded client addresses only from explicitly configured proxies.
        address = request.client.host if request.client else "unknown"
        if not auth.throttle(address, username):
            raise HTTPException(429, "Try again in five minutes", headers={"Retry-After": "300"})

    @app.get("/api/auth/state")
    def state(request: Request):
        raw = request.cookies.get(COOKIE, "")
        session = auth.session(raw)
        authenticated = bool(session)
        csrf = digest("csrf:" + raw) if authenticated else bootstrap_csrf(key)
        owner = auth.owner()
        response = result(
            {
                "configured": owner is not None,
                "authenticated": authenticated,
                "expires": session["expires"] if session else None,
                "username": owner if authenticated else None,
                "csrf": csrf,
                "legacy_key_ignored": key.legacy_ignored if authenticated else False,
            }
        )
        return response

    @app.post("/api/auth/login")
    def login(body: LoginBody, request: Request):
        attempt(request, body.username)
        return signed_in(body.remember, body.username, body.password)

    @app.post("/api/auth/setup")
    def setup(body: SetupBody, request: Request):
        attempt(request, body.username)
        try:
            auth.setup(body.code, body.username, body.password)
        except ValueError as error:
            raise HTTPException(400, "Invalid credentials or setup code") from error
        return signed_in(body.remember, body.username, body.password)

    _register_security(app, auth, key, config, result, attempt)


def _register_security(app, auth, key, config: ApiConfig, result, attempt) -> None:
    @app.post("/api/auth/verify")
    def verify(body: PasswordBody, request: Request):
        raw = require_browser_owner(request)
        attempt(request, auth.owner() or "")
        if not auth.confirm(raw, body.password):
            raise HTTPException(401, "Invalid credentials or setup code")
        return result({"verified": True})

    @app.patch("/api/auth/owner")
    def change(body: ChangeBody, request: Request):
        require_browser_owner(request, recent_password=True)
        auth.change(username=body.username, password=body.password)
        return result({"changed": True, "signed_out": body.password is not None})

    @app.post("/api/auth/key/reveal")
    def reveal(request: Request):
        require_browser_owner(request, recent_password=True)
        return result({"key": key.reveal()})

    @app.post("/api/auth/key/rotate")
    def rotate(request: Request):
        require_browser_owner(request, recent_password=True)
        return result({"key": key.rotate()})

    @app.post("/api/auth/logout")
    def logout(request: Request):
        auth.logout(require_browser_owner(request))
        response = result({"signed_out": True})
        response.delete_cookie(COOKIE, httponly=True, secure=not config.development, samesite="lax")
        return response

    @app.post("/api/auth/logout-all")
    def logout_all(request: Request):
        auth.logout(require_browser_owner(request), all_browsers=True)
        response = result({"signed_out": True})
        response.delete_cookie(COOKIE, httponly=True, secure=not config.development, samesite="lax")
        return response
