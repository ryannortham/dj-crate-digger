import asyncio
import json
import threading
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from crate_digger.config import get_config
from crate_digger.db import Database
from crate_digger.events import WorkflowObserver
from crate_digger.pipeline import _pipeline
from crate_digger.workflow import DigOptions, WorkflowRunner

app = FastAPI(title="DJ Crate Digger API")


class DigRequest(BaseModel):
    dry_run: bool = False
    skip_extract: bool = False
    skip_curate: bool = False
    curate_limit: int | None = None
    candidate_preview: int = 20
    report_limit: int | None = None
    extract_anchors: int = 10
    extract_backfill: int = 5
    sets_per_anchor: int = 1
    no_save_reports: bool = False
    skip_tidal_lookup: bool = False
    force_tidal: bool = False
    no_html: bool = True  # We probably don't need HTML generation for the API by default


class AsyncQueueObserver(WorkflowObserver):
    def __init__(self, queue: asyncio.Queue[dict[str, Any]], loop: asyncio.AbstractEventLoop):
        self.queue = queue
        self.loop = loop

    def _push(self, event: dict[str, Any]) -> None:
        if self.loop.is_running():
            self.loop.call_soon_threadsafe(self.queue.put_nowait, event)

    def on_section_start(self, number: int, title: str) -> None:
        self._push({"type": "section_start", "number": number, "title": title})

    def on_success(self, message: str) -> None:
        self._push({"type": "success", "message": message})

    def on_table_output(
        self, rows: list[dict[str, Any]], title: str, subtitle: str | None = None
    ) -> None:
        self._push({"type": "table_output", "rows": rows, "title": title, "subtitle": subtitle})

    def on_extract_progress(
        self, current: int, total: int, prefix: str, artist: str, status: str
    ) -> None:
        self._push(
            {
                "type": "extract_progress",
                "current": current,
                "total": total,
                "prefix": prefix,
                "artist": artist,
                "status": status,
            }
        )

    def on_extract_summary(self, extracted: int, stats: Any) -> None:
        self._push({"type": "extract_summary", "extracted": extracted, "stats": stats.__dict__})

    def on_curation_progress(
        self, current: int, total: int, prefix: str, candidate: str, decision: Any
    ) -> None:
        self._push(
            {
                "type": "curation_progress",
                "current": current,
                "total": total,
                "prefix": prefix,
                "candidate": candidate,
                "decision": {
                    "approved": decision.approved,
                    "score": decision.score,
                    "reason": decision.reason,
                    "tags": decision.tags,
                    "risk_flags": decision.risk_flags,
                },
            }
        )

    def on_curation_summary(self, results: dict[int, Any]) -> None:
        self._push({"type": "curation_summary", "count": len(results)})

    def on_tidal_lookup_progress(
        self, current: int, total: int, prefix: str, candidate: str, url: str | None, status: str
    ) -> None:
        self._push(
            {
                "type": "tidal_lookup_progress",
                "current": current,
                "total": total,
                "prefix": prefix,
                "candidate": candidate,
                "url": url,
                "status": status,
            }
        )

    def on_report_snapshot(self, snapshot: dict[str, Any]) -> None:
        self._push({"type": "report_snapshot", "snapshot": snapshot})


class DigManager:
    def __init__(self):
        self.queue: asyncio.Queue[dict[str, Any]] | None = None
        self.is_running = False
        self.lock = threading.Lock()


dig_manager = DigManager()


@app.post("/api/v1/candidates/{candidate_id}/feedback")
async def add_feedback(candidate_id: int, request: dict[str, Any]):
    config = get_config()
    db = Database(config.database.path)
    direction = request.get("direction", 1)
    if direction not in (1, 0, -1):
        raise HTTPException(status_code=400, detail="Direction must be 1, 0, or -1")
    db.init()
    db.feedback.record_feedback(candidate_id, direction)
    return {"status": "ok", "candidate_id": candidate_id, "direction": direction}


@app.post("/api/v1/dig")
async def start_dig(request: DigRequest) -> dict[str, Any]:
    with dig_manager.lock:
        if dig_manager.is_running:
            return {"status": "Already running"}
        dig_manager.is_running = True
        dig_manager.queue = asyncio.Queue()

    loop = asyncio.get_running_loop()

    def run_workflow():
        observer = None
        try:
            config = get_config()
            pipeline = _pipeline(config)
            observer = AsyncQueueObserver(dig_manager.queue, loop)
            runner = WorkflowRunner(config, pipeline, observer)

            options = DigOptions(**request.model_dump())
            summary = runner.run_dig(options)

            observer._push({"type": "complete", "summary": summary})
        except Exception as e:
            if observer:
                observer._push({"type": "error", "message": str(e)})
            else:
                # Fallback if it failed before observer creation
                if dig_manager.queue and loop.is_running():
                    loop.call_soon_threadsafe(
                        dig_manager.queue.put_nowait, {"type": "error", "message": str(e)}
                    )
        finally:
            with dig_manager.lock:
                dig_manager.is_running = False

    # Execute workflow in a background thread to prevent blocking the event loop
    threading.Thread(target=run_workflow, daemon=True).start()
    return {"status": "Started"}


@app.get("/api/v1/dig/stream")
async def dig_stream():
    async def event_generator():
        if dig_manager.queue is None:
            yield {"event": "error", "data": json.dumps({"message": "No dig running"})}
            return

        while True:
            event = await dig_manager.queue.get()
            yield {"event": event["type"], "data": json.dumps(event)}
            if event["type"] in ("complete", "error"):
                break

    return EventSourceResponse(event_generator())


@app.get("/api/v1/status")
async def get_status():
    config = get_config()
    db = Database(config.database.path)
    return db.status()


@app.get("/api/v1/reports")
async def list_reports(limit: int = 50):
    config = get_config()
    db = Database(config.database.path)
    return db.reports.report_snapshot_rows(limit=limit)


@app.get("/api/v1/reports/{report_id}")
async def get_report(report_id: int):
    config = get_config()
    db = Database(config.database.path)
    snapshot = db.reports.report_snapshot(report_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Report not found")
    return snapshot
