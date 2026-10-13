"""HTTP API, static review page and MCP endpoint in one ASGI app."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from crate_digger.mcp_server import create_mcp
from crate_digger.services import BusyError, Jobs, Services

STATIC = Path(__file__).parent / "static"
PUBLIC_PATHS = {"/", "/health"}


class ReviewBody(BaseModel):
    verdict: Literal["up", "down", "dismiss", "clear"]


class PrefBody(BaseModel):
    name: str
    role: Literal["producer", "dj"]
    preference: Literal["block", "less", "more", "favourite"]


class TraitBody(BaseModel):
    question: str
    weight: float = 0.0
    exclude_above: float | None = None
    require_above: float | None = None


class JobBody(BaseModel):
    kind: str
    params: dict[str, Any] = {}


def create_app(services: Services, token: str | None = None) -> FastAPI:
    token = token if token is not None else services.config.api.token.read()
    if not token:
        api = services.config.api.token
        raise RuntimeError(f"Set an API token in {api.env} or {api.file} before serving")
    jobs = Jobs(services)
    mcp = create_mcp(services, jobs)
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
        if request.url.path not in PUBLIC_PATHS:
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

    @app.get("/health")
    def health() -> dict:
        with services.db.connect() as conn:
            conn.execute("SELECT 1")
        return {"status": "ok"}

    @app.get("/api/status")
    def status() -> dict:
        return services.status()

    @app.get("/api/queue")
    def queue(size: int | None = None, intent: str | None = None) -> dict:
        return services.queue(size, intent)

    @app.get("/api/tracks/{track_id}")
    def explain(track_id: int) -> dict:
        return services.explain(track_id)

    @app.post("/api/tracks/{track_id}/review")
    def review(track_id: int, body: ReviewBody) -> dict:
        return services.review(track_id, body.verdict)

    @app.get("/api/reviews")
    def reviews() -> list[dict]:
        return services.reviews()

    @app.get("/api/prefs")
    def prefs(role: Literal["producer", "dj"] | None = None) -> list[dict]:
        return services.prefs(role)

    @app.put("/api/prefs")
    def set_pref(body: PrefBody) -> list[dict]:
        return services.set_pref(body.name, body.role, body.preference)

    @app.delete("/api/prefs")
    def clear_pref(name: str, role: Literal["producer", "dj"]) -> list[dict]:
        return services.clear_pref(name, role)

    @app.get("/api/traits")
    def traits() -> list[dict]:
        return services.traits()

    @app.put("/api/traits/{name}")
    def save_trait(name: str, body: TraitBody) -> list[dict]:
        return services.save_trait(name=name, **body.model_dump())

    @app.delete("/api/traits/{name}")
    def remove_trait(name: str) -> list[dict]:
        return services.remove_trait(name)

    @app.get("/api/settings")
    def settings() -> dict:
        return services.settings()

    @app.patch("/api/settings")
    def update_settings(body: dict[str, Any]) -> dict:
        result = services.settings()
        for key, value in body.items():
            result = services.set_setting(key, value)
        return result

    @app.get("/api/jobs")
    def runs(limit: int = 20) -> list[dict]:
        return services.runs(limit)

    @app.post("/api/jobs", status_code=202)
    def start_job(body: JobBody) -> dict:
        if body.kind == "import-v1":
            raise HTTPException(403, "import-v1 is CLI only")
        params = {key: value for key, value in body.params.items() if key != "interactive"}
        return jobs.submit(body.kind, params)

    @app.get("/api/jobs/{run_id}")
    def job_status(run_id: int) -> dict:
        run = jobs.status(run_id)
        if run is None:
            raise HTTPException(404, f"No run {run_id}")
        return run

    app.mount("/", mcp_app)
    return app
