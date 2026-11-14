"""HTTP API, static review page and MCP endpoint in one ASGI app."""

from __future__ import annotations

import re
import secrets
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

import anyio
from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from crate_digger.app.runner import BusyError, Runner
from crate_digger.app.services import Services
from crate_digger.interfaces.api.run_stream import events as run_events
from crate_digger.interfaces.mcp.server import create_mcp
from crate_digger.providers.playback import PlaybackResponse, PlaybackUnavailable

STATIC = Path(__file__).parent / "static"
PUBLIC_PATHS = {"/", "/health"}


class PlaybackStreamingResponse(StreamingResponse):
    """Close the upstream connection even when sending fails or the listener disconnects."""

    def __init__(self, stream: PlaybackResponse, headers: dict[str, str]):
        super().__init__(stream.chunks, status_code=stream.status, headers=headers)
        self.close_stream = stream.close

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(self.close_stream)


class DisplayBody(BaseModel):
    presentation_id: str
    track_ids: list[int]


class ReviewBody(BaseModel):
    verdict: Literal["up", "down", "dismiss", "clear"]


class PrefBody(BaseModel):
    name: str
    role: Literal["producer", "remixer", "dj"]
    preference: Literal["block", "less", "more", "favourite"]


class AffinityBody(BaseModel):
    role: Literal["producer", "selector"]
    adjustment: float


class AffinityStepBody(BaseModel):
    role: Literal["producer", "selector"]
    direction: Literal[-1, 1]
    operation_id: str | None = None


class FeedBody(BaseModel):
    source: str
    feed: str


class NameBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    variants: list[str] = Field(default_factory=list, max_length=50)
    dry_run: bool = True


class RunBody(BaseModel):
    kind: str
    params: dict[str, Any] = {}


class ConnectionBody(BaseModel):
    field: str
    value: Any


class PeopleAddBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    provider: str | None = None
    external_id: str | None = None
    artwork_url: str | None = None


class DigPrepareBody(BaseModel):
    source: str | None = None
    refresh: bool = False


class DigAddBody(DigPrepareBody):
    name: str
    profile_url: str | None = None
    artwork: list[dict] | None = None


def create_app(services: Services, token: str | None = None) -> FastAPI:
    token = token if token is not None else services.config.api.token.read()
    if not token:
        raise RuntimeError(f"Set an API token in {services.config.api.token.sources()}")
    web_session = secrets.token_urlsafe(32)
    from crate_digger.acquisition.worker import Coordinator
    from crate_digger.interfaces.api.downloads import register as register_downloads

    worker = Coordinator(services)
    services.download_coordinator = worker
    runner = Runner(services, secrets=(token, web_session))
    mcp = create_mcp(services, runner)
    mcp_app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        host="0.0.0.0",  # noqa: S104 - Container listener; request access is checked by middleware.
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
        async with mcp.session_manager.run():
            worker.start()
            services.collection_hosts.start()
            runner.wake_digs()
            try:
                yield
            finally:
                await anyio.to_thread.run_sync(services.collection_hosts.close)
                await anyio.to_thread.run_sync(worker.close)

    app = FastAPI(
        title="Crate Digger", version="2", lifespan=lifespan, docs_url=None, redoc_url=None
    )

    _register_auth(app, token, web_session)
    _register_errors(app)
    _register_pages(app, services, web_session)
    _register_status(app, services)
    _register_integrations(app, services, runner)
    _register_history(app, services)
    _register_queue(app, services)
    _register_people(app, services)
    _register_digs(app, services, runner)
    _register_tracklists(app, services)
    _register_playback(app, services)
    _register_taste(app, services)
    _register_names(app, services)
    _register_genres(app, services)
    _register_runs(app, services, runner)
    register_downloads(app, services, worker)
    from crate_digger.interfaces.api.collection_hosts import register as register_collection_hosts

    register_collection_hosts(app, services)

    app.mount("/", mcp_app)
    return app


def _register_auth(app: FastAPI, token: str, web_session: str) -> None:
    @app.middleware("http")
    async def require_token(request: Request, call_next: Any) -> Any:
        public = (
            request.url.path in PUBLIC_PATHS
            or request.url.path.startswith("/assets/")
            or (request.method == "POST" and request.url.path == "/api/collection-hosts/register")
        )
        if not public:
            supplied = request.headers.get("authorization", "")
            # The web app is available to anyone who can reach this server.
            # A custom header plus a strict cookie prevents cross-site form requests.
            browser = (
                request.url.path.startswith("/api/")
                and (
                    request.headers.get("x-crate-digger-web") == "1"
                    or (
                        request.method in {"GET", "HEAD"}
                        and re.fullmatch(r"/api/tracks/\d+/playback", request.url.path)
                        and request.headers.get("sec-fetch-dest") in {"audio", "empty"}
                        and request.headers.get("sec-fetch-site") == "same-origin"
                    )
                )
                and request.headers.get("sec-fetch-site", "same-origin") == "same-origin"
                and request.headers.get("origin", str(request.base_url).rstrip("/"))
                == str(request.base_url).rstrip("/")
                and secrets.compare_digest(
                    request.cookies.get("crate-digger-session", "").encode(),
                    web_session.encode(),
                )
            )
            if not browser and not secrets.compare_digest(
                supplied.encode(), f"Bearer {token}".encode()
            ):
                return JSONResponse({"detail": "unauthorised"}, status_code=401)
        return await call_next(request)


def _register_errors(app: FastAPI) -> None:
    from crate_digger.acquisition.service import DownloadConflict, DownloadUnavailable

    @app.exception_handler(DownloadUnavailable)
    async def downloads_unavailable(_: Request, error: DownloadUnavailable):
        return JSONResponse({"detail": str(error), "status": "blocked"}, status_code=409)

    @app.exception_handler(DownloadConflict)
    async def download_conflict(_: Request, error: DownloadConflict):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.exception_handler(KeyError)
    async def not_found(_: Request, error: KeyError) -> JSONResponse:
        return JSONResponse({"detail": str(error.args[0] if error.args else error)}, 404)

    @app.exception_handler(ValueError)
    async def invalid(_: Request, error: ValueError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 422)

    @app.exception_handler(BusyError)
    async def busy(_: Request, error: BusyError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 409)

    @app.exception_handler(PlaybackUnavailable)
    async def playback_unavailable(_: Request, error: PlaybackUnavailable) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 502, headers={"Cache-Control": "no-store"})


def _register_pages(app: FastAPI, services: Services, web_session: str) -> None:
    def browser_page(request: Request) -> FileResponse:
        response = FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})
        response.set_cookie(
            "crate-digger-session",
            web_session,
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="strict",
        )
        return response

    @app.get("/", include_in_schema=False)
    def page(request: Request) -> FileResponse:
        return browser_page(request)

    app.mount("/assets", StaticFiles(directory=STATIC / "assets", check_dir=False), name="assets")

    @app.get("/health")
    def health() -> dict:
        with services.db.read() as conn:
            conn.execute("SELECT 1 FROM settings LIMIT 1")
        return {"status": "ok"}


def _register_status(app: FastAPI, services: Services) -> None:
    @app.get("/api/status")
    def status() -> dict:
        return services.status()

    @app.get("/api/diagnostics")
    def diagnostics_show() -> dict:
        return services.diagnostics_show()

    @app.get("/api/assessments")
    def assessments_show() -> dict:
        return services.assessments_show()

    @app.get("/api/identity/repair")
    def identity_repair() -> dict:
        return services.identity_repair(dry_run=True)

    @app.get("/api/artwork")
    def artwork_show(
        track_ids: Annotated[list[int] | None, Query()] = None,
        person_ids: Annotated[list[int] | None, Query()] = None,
    ) -> dict:
        return services.artwork_show(track_ids, person_ids)


def _register_integrations(app: FastAPI, services: Services, runner: Runner) -> None:
    @app.get("/api/integrations")
    def integrations_list() -> list[dict]:
        return services.integrations_list()

    @app.get("/api/integrations/{kind}/{name}/folders")
    def integrations_folders(kind: str, name: str, field: str, path: str | None = None) -> dict:
        return services.integrations_folders(kind, name, field, path)

    @app.patch("/api/integrations/{kind}/{name}")
    def integrations_configure(kind: str, name: str, body: ConnectionBody) -> dict:
        return services.integrations_configure(kind, name, body.field, body.value)

    @app.post("/api/integrations/{kind}/{name}/check")
    def integrations_check(kind: str, name: str) -> dict:
        run = runner.run("integrations-check", {"kind": kind, "name": name})
        return run["result"] or {"status": "failed", "message": run["error"]}


def _register_queue(app: FastAPI, services: Services) -> None:
    @app.get("/api/queue")
    def queue_list(
        request: Request,
        limit: int = 50,
        offset: int = 0,
        search: str = "",
        genre_id: Annotated[int | None, Query(ge=0)] = None,
        artists: Annotated[list[int] | None, Query()] = None,
        genres: Annotated[list[int] | None, Query()] = None,
        contains: Annotated[list[str] | None, Query()] = None,
        filter_options: bool = False,
    ) -> dict:
        if "intent" in request.query_params:
            raise ValueError("The current recommendations do not accept intent filters")
        if not 1 <= limit <= 200 or offset < 0:
            raise ValueError("limit must be between 1 and 200 and offset must be non-negative")
        result = services.queue_list(
            limit,
            offline=True,
            offset=offset,
            search=search,
            genre_id=genre_id,
            artists=artists,
            genres=genres,
            contains=contains,
            filter_options=filter_options,
        )
        session = request.headers.get("x-presentation-session")
        return services.delivered(result, "web", session=session) if session else result

    @app.get("/api/tracks/reviewed")
    def tracks_reviewed(
        verdict: str | None = None,
        limit: int = 50,
        offset: int = 0,
        search: str = "",
        artists: Annotated[list[int] | None, Query()] = None,
        genres: Annotated[list[int] | None, Query()] = None,
        contains: Annotated[list[str] | None, Query()] = None,
        verdicts: Annotated[list[str] | None, Query()] = None,
        filter_options: bool = False,
    ) -> dict:
        return services.tracks_reviewed(
            verdict,
            limit,
            offset,
            search=search,
            artists=artists,
            genres=genres,
            contains=contains,
            verdicts=verdicts,
            filter_options=filter_options,
        )

    @app.get("/api/tracks/{track_id}")
    def tracks_show(track_id: int) -> dict:
        return services.tracks_show(track_id)

    @app.post("/api/tracks/{track_id}/review")
    def tracks_review(track_id: int, body: ReviewBody) -> dict:
        return services.tracks_review(track_id, body.verdict)


def _register_history(app: FastAPI, services: Services) -> None:
    @app.get("/api/tracks/history")
    def tracks_history(
        track_id: int | None = None,
        month: str | None = None,
        verdict: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        return services.tracks_history(track_id, month, verdict, limit, offset)

    @app.get("/api/outcomes/history")
    def outcomes_history(track_id: int | None = None, limit: int = 50, offset: int = 0) -> dict:
        return services.outcomes_history(track_id, limit, offset)

    @app.post("/api/outcomes/display")
    def outcomes_display(body: DisplayBody) -> dict:
        return services.outcomes_display(body.presentation_id, body.track_ids)


def _register_people(app: FastAPI, services: Services) -> None:
    @app.post("/api/people", status_code=201)
    def people_add(body: PeopleAddBody) -> dict:
        return services.people_add(**body.model_dump())

    @app.get("/api/people")
    def people_list(
        role: str | None = None,
        preference: str | None = None,
        search: str = "",
        limit: int = 50,
        offset: int = 0,
        artists: Annotated[list[int] | None, Query()] = None,
        name_contains: Annotated[list[str] | None, Query()] = None,
        genres: Annotated[list[str] | None, Query()] = None,
        genre_contains: Annotated[list[str] | None, Query()] = None,
        contains: Annotated[list[str] | None, Query()] = None,
        filter_options: bool = False,
    ) -> dict:
        return services.people_list(
            role,
            preference,
            search,
            limit,
            offset,
            artists=artists,
            name_contains=name_contains,
            genres=genres,
            genre_contains=genre_contains,
            contains=contains,
            filter_options=filter_options,
        )

    @app.get("/api/people/search")
    def people_search(query: str, limit: int = 10, catalogue: bool = True) -> dict:
        return services.people_search(query, limit, catalogue)

    @app.get("/api/people/history")
    def people_history(
        source: str | None = None,
        search: str = "",
        limit: int = 50,
        offset: int = 0,
        artists: Annotated[list[int] | None, Query()] = None,
        genres: Annotated[list[str] | None, Query()] = None,
        contains: Annotated[list[str] | None, Query()] = None,
    ) -> dict:
        return services.people_history(
            source, search, limit, offset, artists=artists, genres=genres, contains=contains
        )

    @app.get("/api/people/{person_id}")
    def people_show(
        person_id: int, role: str | None = None, limit: int = 50, offset: int = 0
    ) -> dict:
        return services.people_show(person_id, role, limit, offset)


def _register_digs(app: FastAPI, services: Services, runner: Runner) -> None:
    @app.get("/api/digs")
    def digs_show(source: str | None = None) -> dict:
        return services.digs_show(source)

    @app.post("/api/digs/prepare", status_code=202)
    def digs_prepare(body: DigPrepareBody) -> dict:
        result = services.digs_prepare(
            body.source, body.refresh, enqueue_only=True, fill_only=not body.refresh
        )
        runner.wake_digs()
        return result

    @app.post("/api/digs/selectors", status_code=202)
    def digs_add(body: DigAddBody) -> dict:
        result = services.digs_add(**body.model_dump())
        runner.wake_digs()
        return result

    @app.delete("/api/digs/selectors/{person_id}")
    def digs_remove(person_id: int, source: str | None = None) -> dict:
        return services.digs_remove(person_id, source)

    @app.post("/api/digs/selectors/{person_id}/review")
    def digs_review(person_id: int, body: ReviewBody, source: str | None = None) -> dict:
        result = services.digs_review(person_id, body.verdict, source)
        runner.wake_digs()
        return result


def _register_tracklists(app: FastAPI, services: Services) -> None:
    @app.get("/api/tracklists/fetch")
    def tracklists_fetch(dry_run: bool = True, source: str | None = None) -> dict:
        if not dry_run:
            raise ValueError("Start tracklists-fetch through /api/runs to fetch tracklists")
        return services.tracklists_fetch(source=source, dry_run=True)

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


def _register_playback(app: FastAPI, services: Services) -> None:
    @app.post("/api/tracks/{track_id}/playback")
    def tracks_playback_prepare(
        track_id: int, provider: str | None = None, exclude: str = ""
    ) -> dict:
        # Validate access and format before attaching a native audio element, which cannot
        # read JSON errors. Only the first byte is requested; no media is stored.
        stream = services.tracks_playback(
            track_id, "bytes=0-0", provider, tuple(exclude.split(","))
        )
        stream.close()
        if stream.status == 416:
            raise PlaybackUnavailable("The provider returned an empty audio stream.")
        return {
            "url": f"/api/tracks/{track_id}/playback?provider={stream.provider}",
            "provider": stream.provider,
            "label": stream.label,
            "mode": stream.mode,
            **({"format": stream.format} if stream.format != "audio" else {}),
            **({"attribution": stream.attribution} if stream.attribution else {}),
        }

    @app.api_route("/api/tracks/{track_id}/playback", methods=["GET", "HEAD"])
    def tracks_playback(
        track_id: int, request: Request, provider: str | None = None, resource: str | None = None
    ) -> Response:
        stream = services.tracks_playback(
            track_id, request.headers.get("range"), provider, resource=resource
        )
        headers = stream.headers | {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        }
        if request.method == "HEAD":
            stream.close()
            return Response(status_code=stream.status, headers=headers)
        return PlaybackStreamingResponse(stream, headers)


def _register_taste(app: FastAPI, services: Services) -> None:
    @app.get("/api/affinities/{person_id}")
    def affinities_show(person_id: int, operation_id: str | None = None) -> dict:
        return services.affinities_show(person_id, operation_id, display=True)

    @app.put("/api/affinities/{person_id}")
    def affinities_set(person_id: int, body: AffinityBody) -> dict:
        return services.affinities_set(person_id, body.role, body.adjustment)

    @app.post("/api/affinities/{person_id}/step")
    def affinities_step(person_id: int, body: AffinityStepBody) -> dict:
        return services.affinities_step(
            person_id, body.role, body.direction, body.operation_id, display=True
        )

    @app.get("/api/prefs")
    def prefs_list(role: Literal["producer", "remixer", "dj"] | None = None) -> list[dict]:
        return services.prefs_list(role)

    @app.put("/api/prefs")
    def prefs_set(body: PrefBody) -> list[dict]:
        return services.prefs_set(body.name, body.role, body.preference)

    @app.delete("/api/prefs")
    def prefs_remove(name: str, role: Literal["producer", "remixer", "dj"]) -> list[dict]:
        return services.prefs_remove(name, role)


def _register_names(app: FastAPI, services: Services) -> None:
    @app.get("/api/names")
    def names_list() -> dict:
        return services.names_list()

    @app.put("/api/names")
    def names_set(body: NameBody) -> dict:
        return services.names_set(body.name, body.variants, body.dry_run)

    @app.delete("/api/names")
    def names_remove(name: str, dry_run: bool = True, variant: str | None = None) -> dict:
        return services.names_remove(name, dry_run, variant)

    @app.get("/api/settings")
    def settings_list() -> dict:
        return services.settings_list()

    @app.patch("/api/settings")
    def settings_set(body: dict[str, Any]) -> dict:
        result = services.settings_list()
        for key, value in body.items():
            result = services.settings_set(key, value)
        return result


def _register_runs(app: FastAPI, services: Services, runner: Runner) -> None:
    @app.get("/api/runs")
    def runs_list(
        limit: Annotated[int, Query(ge=1, le=1000)] = 20,
        before: Annotated[int | None, Query(ge=1)] = None,
        kind: Annotated[
            list[Annotated[str, Field(min_length=1, max_length=128)]] | None, Query()
        ] = None,
        status: Annotated[
            list[Literal["running", "done", "blocked", "failed", "issues"]] | None, Query()
        ] = None,
        integration: Annotated[
            list[Annotated[str, Field(min_length=1, max_length=128)]] | None, Query()
        ] = None,
    ) -> list[dict]:
        statuses: list[str] | None = list(status) if status is not None else None
        return services.runs_list(
            limit, before=before, kind=kind, status=statuses, integration=integration
        )

    @app.post("/api/runs", status_code=202)
    def runs_start(body: RunBody) -> dict:
        # A headed browser waits for someone at this machine, so only the CLI may ask for one.
        params = {key: value for key, value in body.params.items() if key != "headed"}
        return runner.submit(body.kind, params)

    @app.get("/api/runs/{run_id}")
    def runs_show(run_id: int) -> dict:
        return runner.show(run_id)

    @app.post("/api/runs/{run_id}/cancel")
    def runs_cancel(run_id: int) -> dict:
        services.runs_cancel(run_id)
        return runner.show(run_id)

    @app.get("/api/runs/{run_id}/events")
    def runs_events(request: Request, run_id: int, after: Annotated[int, Query(ge=0)] = 0):
        cursor = request.headers.get("last-event-id")
        if cursor is not None:
            if not cursor.isdecimal():
                raise ValueError("Last-Event-ID must be a non-negative sequence number")
            after = max(after, int(cursor))
        initial = runner.show(run_id)
        return StreamingResponse(
            run_events(runner, initial, after, request),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )


class GenreBody(BaseModel):
    resource: str
    values: dict


class TrackGenreBody(BaseModel):
    bucket_id: int | None = None


def _register_genres(app: FastAPI, services: Services) -> None:
    @app.get("/api/genres")
    def genres_list(details: bool = True):
        return services.genres_list(details=details)

    @app.patch("/api/genres")
    def genres_set(body: GenreBody, details: bool = True):
        return services.genres_set(body.resource, body.values, details=details)

    @app.delete("/api/genres")
    def genres_remove(body: GenreBody, details: bool = True):
        return services.genres_remove(body.resource, body.values, details=details)

    @app.post("/api/genres/import")
    def genres_import(profile: dict):
        return services.genres_import(profile)

    @app.patch("/api/tracks/{track_id}/genre")
    def tracks_genre(track_id: int, body: TrackGenreBody):
        return services.tracks_genre(track_id, body.bucket_id)
