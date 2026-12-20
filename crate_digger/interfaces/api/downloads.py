"""Authenticated acquisition commands and queue-wide resumable SSE."""

import json
from typing import Annotated

import anyio
from fastapi import Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from crate_digger.db import downloads


class AddBody(BaseModel):
    track_ids: list[int] = Field(min_length=1, max_length=500)
    request_key: str = Field(min_length=1, max_length=200)
    again: bool = False


class MutationBody(BaseModel):
    request_key: str = Field(min_length=1, max_length=200)


def frame(kind, payload):
    return f"id: {payload['cursor']}\nevent: {kind}\ndata: {json.dumps(payload)}\n\n"


async def events(services, worker, request, cursor):
    generation = worker.generation
    with services.db.read() as conn:
        pending = downloads.replay(conn, cursor) if cursor else None
        snapshot = downloads.snapshot(conn)
        snapshot["enabled"] = services.config.acquisition.enabled
    if pending is None:
        yield frame("snapshot", snapshot)
        cursor = snapshot["cursor"]
    else:
        for message in pending:
            yield frame("progress", message)
            cursor = message["cursor"]
        # A caught-up connection still gets a snapshot to initialise the view.
        yield frame("snapshot", snapshot)
        cursor = snapshot["cursor"]
    if not services.config.acquisition.enabled:
        return
    while not worker.stop_event.is_set():
        if await request.is_disconnected():
            return
        with services.db.read() as conn:
            pending = downloads.replay(conn, cursor)
            snapshot = downloads.snapshot(conn) if pending is None else None
        if snapshot is not None:
            yield frame("snapshot", snapshot)
            cursor = snapshot["cursor"]
        elif pending:
            for message in pending:
                yield frame("progress", message)
                cursor = message["cursor"]
        else:
            new_generation = await anyio.to_thread.run_sync(worker.wait, generation, 15)
            if new_generation == generation:
                yield ": heartbeat\n\n"
            generation = new_generation


def register(app, services, worker):
    @app.get("/api/downloads")
    def listing(
        tab: str = "on-deck",
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
        search: str = "",
        artists: Annotated[list[int] | None, Query()] = None,
        genres: Annotated[list[int] | None, Query()] = None,
        contains: Annotated[list[str] | None, Query()] = None,
        outcomes: Annotated[list[str] | None, Query()] = None,
        filter_options: bool = False,
    ):
        return services.downloads_list(
            tab,
            limit,
            offset,
            search,
            artists=artists,
            genres=genres,
            contains=contains,
            outcomes=outcomes,
            filter_options=filter_options,
        )

    @app.post("/api/downloads", status_code=202)
    def add(body: AddBody):
        return services.downloads_add(body.track_ids, body.request_key, body.again)

    @app.get("/api/downloads/events")
    def stream(request: Request, after: str = ""):
        return StreamingResponse(
            events(services, worker, request, request.headers.get("last-event-id", after)),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/downloads/{job_id}")
    def show(job_id: str):
        return services.downloads_show(job_id)

    @app.post("/api/downloads/{job_id}/retry")
    def retry(job_id: str, body: MutationBody):
        return services.downloads_retry(job_id, body.request_key)

    @app.post("/api/downloads/{job_id}/cancel")
    def cancel(job_id: str, body: MutationBody):
        return services.downloads_cancel(job_id, body.request_key)
