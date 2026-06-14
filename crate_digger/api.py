import asyncio
import json
import threading
import yaml
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from crate_digger.config import load_config, AppConfig
from crate_digger.db import Database
from crate_digger.events import WorkflowObserver
from crate_digger.pipeline import Pipeline
from crate_digger.cli import _pipeline
from crate_digger.workflow import DigOptions, WorkflowRunner
from crate_digger.api_models import (
    SectionStartEvent,
    SuccessEvent,
    TableOutputEvent,
    ExtractProgressEvent,
    ExtractSummaryEvent,
    DecisionPayload,
    CurationProgressEvent,
    CurationSummaryEvent,
    TidalLookupProgressEvent,
    ReportSnapshotEvent,
    CompleteEvent,
    ErrorEvent,
)
from crate_digger.extractors.tracklists_1001 import TracklistsBlockedError

app = FastAPI(title="DJ Crate Digger API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Adjust for dev vs prod as needed
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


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

    def _push(self, event: BaseModel) -> None:
        if self.loop.is_running():
            self.loop.call_soon_threadsafe(self.queue.put_nowait, event.model_dump())

    def on_section_start(self, number: int, title: str) -> None:
        self._push(SectionStartEvent(number=number, title=title))

    def on_success(self, message: str) -> None:
        self._push(SuccessEvent(message=message))

    def on_table_output(
        self, rows: list[dict[str, Any]], title: str, subtitle: str | None = None
    ) -> None:
        self._push(TableOutputEvent(rows=rows, title=title, subtitle=subtitle))

    def on_extract_progress(
        self, current: int, total: int, prefix: str, artist: str, status: str
    ) -> None:
        self._push(
            ExtractProgressEvent(
                current=current, total=total, prefix=prefix, artist=artist, status=status
            )
        )

    def on_extract_summary(self, extracted: int, stats: Any) -> None:
        self._push(ExtractSummaryEvent(extracted=extracted, stats=stats.__dict__))

    def on_curation_progress(
        self, current: int, total: int, prefix: str, candidate: str, decision: Any
    ) -> None:
        self._push(
            CurationProgressEvent(
                current=current,
                total=total,
                prefix=prefix,
                candidate=candidate,
                decision=DecisionPayload(
                    approved=decision.approved,
                    score=decision.score,
                    reason=decision.reason,
                    tags=decision.tags,
                    risk_flags=decision.risk_flags,
                ),
            )
        )

    def on_curation_summary(self, results: dict[int, Any]) -> None:
        self._push(CurationSummaryEvent(count=len(results)))

    def on_tidal_lookup_progress(
        self, current: int, total: int, prefix: str, candidate: str, url: str | None, status: str
    ) -> None:
        self._push(
            TidalLookupProgressEvent(
                current=current,
                total=total,
                prefix=prefix,
                candidate=candidate,
                url=url,
                status=status,
            )
        )

    def on_report_snapshot(self, snapshot: dict[str, Any]) -> None:
        self._push(ReportSnapshotEvent(snapshot=snapshot))


class DigManager:
    def __init__(self):
        self.queue: asyncio.Queue[dict[str, Any]] | None = None
        self.is_running = False
        self.lock = threading.Lock()


dig_manager = DigManager()


@app.get("/api/v1/queue")
async def get_queue():
    config = load_config()
    db = Database(config.database.path)
    db.init()
    # Fetch current queue from candidates table
    rows = db.candidates.candidate_report_rows(
        status="approved",
        limit=config.reports.investigation_limit,
        decay_rate=config.reports.queue_decay_points_per_day,
    )
    return [dict(r) for r in rows]


@app.get("/api/v1/entities")
async def get_entities():
    config = load_config()
    db = Database(config.database.path)
    db.init()
    with db.connect() as conn:
        rows = conn.execute("""
            SELECT id, name, role, net_feedback, tidal_url, image_url, created_at, updated_at
            FROM entities
            ORDER BY net_feedback DESC, name ASC
        """).fetchall()
    return [dict(r) for r in rows]


@app.get("/api/v1/config")
async def read_config():
    config_path = Path("config.yaml")
    if not config_path.exists():
        return {}
    with config_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


@app.put("/api/v1/config")
async def update_config(payload: dict[str, Any]):
    config_path = Path("config.yaml")
    # Load existing config to keep structure where possible
    existing = {}
    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as f:
            existing = yaml.safe_load(f) or {}

    # Merge payload
    # In a real app we'd deep merge, but since this is local config, a simple overlay works
    # Or just replace sections. Let's do a simple update for top level keys.
    for k, v in payload.items():
        existing[k] = v

    with config_path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(existing, f, sort_keys=False, default_flow_style=False)

    return {"status": "ok"}


@app.post("/api/v1/candidates/{candidate_id}/feedback")
async def add_feedback(candidate_id: int, request: dict[str, Any]):
    config = load_config()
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
            config = load_config()
            pipeline = _pipeline(None, dry_run=request.dry_run)
            observer = AsyncQueueObserver(dig_manager.queue, loop)
            runner = WorkflowRunner(config, pipeline, observer)

            options = DigOptions(**request.model_dump())
            summary = runner.run_dig(options)

            observer._push(CompleteEvent(summary=summary))
        except Exception as e:
            error_event = ErrorEvent(message=str(e), code="INTERNAL_ERROR", details={})
            if isinstance(e, TracklistsBlockedError):
                error_event.code = "CAPTCHA_REQUIRED"
                error_event.details = {
                    "instruction": "Please manually solve the CAPTCHA in the browser window."
                }

            if observer:
                observer._push(error_event)
            else:
                if dig_manager.queue and loop.is_running():
                    loop.call_soon_threadsafe(
                        dig_manager.queue.put_nowait, error_event.model_dump()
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
            yield {
                "event": "error",
                "data": json.dumps({"message": "No dig running", "code": "NOT_RUNNING"}),
            }
            return

        while True:
            event = await dig_manager.queue.get()
            yield {"event": event["type"], "data": json.dumps(event)}
            if event["type"] in ("complete", "error"):
                break

    return EventSourceResponse(event_generator())


@app.get("/api/v1/status")
async def get_status():
    config = load_config()
    db = Database(config.database.path)
    db.init()
    return db.status()


@app.get("/api/v1/reports")
async def list_reports(limit: int = 50):
    config = load_config()
    db = Database(config.database.path)
    db.init()
    return db.reports.report_snapshot_rows(limit=limit)


@app.get("/api/v1/reports/{report_id}")
async def get_report(report_id: int):
    config = load_config()
    db = Database(config.database.path)
    db.init()
    snapshot = db.reports.report_snapshot(report_id)
    if not snapshot:
        raise HTTPException(status_code=404, detail="Report not found")
    return snapshot
