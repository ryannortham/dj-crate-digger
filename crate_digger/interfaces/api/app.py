"""HTTP API, static review page and MCP endpoint in one ASGI app."""

from __future__ import annotations

import re
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from crate_digger.app.runner import BusyError, Runner
from crate_digger.app.services import Services
from crate_digger.interfaces.mcp.server import create_mcp

STATIC = Path(__file__).parent / "static"
PUBLIC_PATHS = {"/", "/health"}


class DisplayBody(BaseModel):
    presentation_id: str
    track_ids: list[int]


class ReviewBody(BaseModel):
    verdict: Literal["up", "down", "dismiss", "clear"]
    crate_id: int | None = None


class PrefBody(BaseModel):
    name: str
    role: Literal["producer", "dj"]
    preference: Literal["block", "less", "more", "favourite"]


class FeedBody(BaseModel):
    source: str
    feed: str


class TraitBody(BaseModel):
    question: str
    weight: float = 0.0
    exclude_above: float | None = None
    require_above: float | None = None


class RunBody(BaseModel):
    kind: str
    params: dict[str, Any] = {}


def create_app(services: Services, token: str | None = None) -> FastAPI:
    token = token if token is not None else services.config.api.token.read()
    if not token:
        raise RuntimeError(f"Set an API token in {services.config.api.token.sources()}")
    runner = Runner(services, secrets=(token,))
    mcp = create_mcp(services, runner)
    mcp_app = mcp.streamable_http_app(
        streamable_http_path="/mcp", stateless_http=True, json_response=True, host="0.0.0.0"
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with mcp.session_manager.run():
            yield

    app = FastAPI(
        title="Crate Digger", version="2", lifespan=lifespan, docs_url=None, redoc_url=None
    )

    @app.middleware("http")
    async def require_token(request: Request, call_next: Any) -> Any:
        public = (
            request.url.path in PUBLIC_PATHS
            or request.url.path.startswith("/assets/")
            or re.fullmatch(r"/crates/\d+", request.url.path)
        )
        if not public:
            supplied = request.headers.get("authorization", "")
            if not secrets.compare_digest(supplied.encode(), f"Bearer {token}".encode()):
                return JSONResponse({"detail": "unauthorised"}, status_code=401)
        return await call_next(request)

    @app.exception_handler(KeyError)
    async def not_found(_: Request, error: KeyError) -> JSONResponse:
        return JSONResponse({"detail": str(error.args[0] if error.args else error)}, 404)

    @app.exception_handler(ValueError)
    async def invalid(_: Request, error: ValueError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 422)

    @app.exception_handler(BusyError)
    async def busy(_: Request, error: BusyError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 409)

    @app.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/crates/{crate_id:int}", include_in_schema=False)
    def crate_page(crate_id: int) -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/assets", StaticFiles(directory=STATIC / "assets", check_dir=False), name="assets")

    @app.get("/health")
    def health() -> dict:
        with services.db.connect() as conn:
            conn.execute("SELECT 1")
        return {"status": "ok"}

    @app.get("/api/status")
    def status() -> dict:
        return services.status()

    @app.get("/api/diagnostics")
    def diagnostics_show() -> dict:
        return services.diagnostics_show()

    @app.get("/api/integrations")
    def integrations_list() -> list[dict]:
        return services.integrations_list()

    @app.get("/api/queue")
    def queue_list(request: Request, limit: int | None = None) -> dict:
        if "intent" in request.query_params:
            raise ValueError("Create a saved request with the crates-create run via /api/runs")
        result = services.queue_list(limit)
        session = request.headers.get("x-presentation-session")
        return services.delivered(result, "web", session=session) if session else result

    @app.get("/api/identity/repair")
    def identity_repair() -> dict:
        return services.identity_repair(dry_run=True)

    @app.get("/api/tracks/reviewed")
    def tracks_reviewed(verdict: str | None = None, limit: int = 50, offset: int = 0) -> dict:
        return services.tracks_reviewed(verdict, limit, offset)

    @app.get("/api/tracks/history")
    def tracks_history(
        track_id: int | None = None,
        month: str | None = None,
        verdict: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        return services.tracks_history(track_id, month, verdict, limit, offset)

    @app.get("/api/crates")
    def crates_list(kind: str | None = None, limit: int = 50, offset: int = 0) -> dict:
        return services.crates_list(kind, limit, offset)

    @app.get("/api/crates/{crate_id}")
    def crates_show(crate_id: int, request: Request) -> dict:
        result = services.crates_show(crate_id)
        session = request.headers.get("x-presentation-session")
        return services.delivered(result, "web", crate_id, session) if session else result

    @app.get("/api/outcomes/history")
    def outcomes_history(track_id: int | None = None, limit: int = 50, offset: int = 0) -> dict:
        return services.outcomes_history(track_id, limit, offset)

    @app.post("/api/outcomes/display")
    def outcomes_display(body: DisplayBody) -> dict:
        return services.outcomes_display(body.presentation_id, body.track_ids)

    @app.get("/api/people")
    def people_list(
        role: str | None = None,
        preference: str | None = None,
        search: str = "",
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        return services.people_list(role, preference, search, limit, offset)

    @app.get("/api/people/{person_id}")
    def people_show(person_id: int, role: str, limit: int = 50, offset: int = 0) -> dict:
        return services.people_show(person_id, role, limit, offset)

    @app.get("/api/tracklists/fetch")
    def tracklists_fetch(dry_run: bool = True, source: str | None = None) -> dict:
        if not dry_run:
            raise ValueError("Start tracklists-fetch through /api/runs to fetch tracklists")
        return services.tracklists_fetch(source=source, dry_run=True)

    @app.get("/api/tracks/{track_id}")
    def tracks_show(track_id: int) -> dict:
        return services.tracks_show(track_id)

    @app.post("/api/tracks/{track_id}/review")
    def tracks_review(track_id: int, body: ReviewBody) -> dict:
        return services.tracks_review(track_id, body.verdict, body.crate_id)

    @app.get("/api/tracklists")
    def tracklists_list(limit: int = 20) -> list[dict]:
        return services.tracklists_list(limit)

    @app.get("/api/feeds")
    def feeds_list(source: str | None = None, available: bool = False) -> dict:
        return services.feeds_list(source, available)

    @app.put("/api/feeds")
    def feeds_follow(body: FeedBody) -> dict:
        return services.feeds_follow(body.source, body.feed)

    @app.delete("/api/feeds")
    def feeds_unfollow(source: str, feed: str) -> dict:
        return services.feeds_unfollow(source, feed)

    @app.get("/api/prefs")
    def prefs_list(role: Literal["producer", "dj"] | None = None) -> list[dict]:
        return services.prefs_list(role)

    @app.put("/api/prefs")
    def prefs_set(body: PrefBody) -> list[dict]:
        return services.prefs_set(body.name, body.role, body.preference)

    @app.delete("/api/prefs")
    def prefs_remove(name: str, role: Literal["producer", "dj"]) -> list[dict]:
        return services.prefs_remove(name, role)

    @app.get("/api/traits")
    def traits_list() -> list[dict]:
        return services.traits_list()

    @app.put("/api/traits/{name}")
    def traits_set(name: str, body: TraitBody) -> list[dict]:
        return services.traits_set(name=name, **body.model_dump())

    @app.delete("/api/traits/{name}")
    def traits_remove(name: str) -> list[dict]:
        return services.traits_remove(name)

    @app.get("/api/settings")
    def settings_list() -> dict:
        return services.settings_list()

    @app.patch("/api/settings")
    def settings_set(body: dict[str, Any]) -> dict:
        result = services.settings_list()
        for key, value in body.items():
            result = services.settings_set(key, value)
        return result

    @app.get("/api/runs")
    def runs_list(limit: int = 20) -> list[dict]:
        return services.runs_list(limit)

    @app.post("/api/runs", status_code=202)
    def runs_start(body: RunBody) -> dict:
        # A headed browser waits for someone at this machine, so only the CLI may ask for one.
        params = {key: value for key, value in body.params.items() if key != "headed"}
        return runner.submit(body.kind, params)

    @app.get("/api/runs/{run_id}")
    def runs_show(run_id: int) -> dict:
        return runner.show(run_id)

    app.mount("/", mcp_app)
    return app
