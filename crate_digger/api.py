import asyncio
import json
import os
import re
import threading
from collections import deque
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import quote

import yaml
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ValidationError
from sse_starlette.sse import EventSourceResponse

from crate_digger.api_models import (
    CompleteEvent,
    CurationProgressEvent,
    CurationSummaryEvent,
    DecisionPayload,
    EnrichProgressEvent,
    ErrorEvent,
    ExtractProgressEvent,
    ExtractSummaryEvent,
    ReportSnapshotEvent,
    SectionStartEvent,
    SuccessEvent,
    TableOutputEvent,
    TidalLookupProgressEvent,
)
from crate_digger.cli import _pipeline
from crate_digger.config import AppConfig, build_effective_config
from crate_digger.db import Database
from crate_digger.events import WorkflowObserver
from crate_digger.extractors.tracklists_1001 import TracklistsBlockedError
from crate_digger.loaders.tidal import TidalLoader
from crate_digger.normalise import ARTIST_SPLIT_RE, safe_split_artists
from crate_digger.reporting import investigation_rows, reviewed_rows
from crate_digger.taste import profile_effects
from crate_digger.track_utils import extract_title_credits
from crate_digger.workflow import DigOptions, WorkflowRunner

app = FastAPI(title="DJ Crate Digger API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Adjust for dev vs prod as needed
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class DigRequest(BaseModel):
    plan_id: int


class TasteProfileRequest(BaseModel):
    familiarity: int = 50
    selector_trust: int = 50
    exposure: int = 50
    freshness: int = 50


class ReviewRequest(BaseModel):
    state: Literal["positive", "negative", "dismissed", "auto_expired", "pending"]


class DiscoveryPlanRequest(BaseModel):
    profile: TasteProfileRequest | None = None
    extract_anchors: int = 10
    extract_backfill: int = 5
    sets_per_anchor: int = 1
    selectors: list[str] = []


class EntityCreateRequest(BaseModel):
    name: str
    roles: list[Literal["producer", "selector"]]


class RolePreferenceRequest(BaseModel):
    preference: Literal["block", "less", "more", "favorite"]


class AsyncQueueObserver(WorkflowObserver):
    def __init__(self, manager: "DigManager", loop: asyncio.AbstractEventLoop):
        self.manager = manager
        self.loop = loop
        self.extract_total = 0

    def _push(self, event: BaseModel) -> None:
        if self.loop.is_running():
            self.loop.call_soon_threadsafe(self.manager.publish, event.model_dump())

    def on_section_start(self, number: int, title: str) -> None:
        self._push(SectionStartEvent(number=number, title=title))

    def on_success(self, message: str) -> None:
        self._push(SuccessEvent(message=message))

    def on_table_output(
        self, rows: list[dict[str, Any]], title: str, subtitle: str | None = None
    ) -> None:
        self._push(TableOutputEvent(rows=rows, title=title, subtitle=subtitle))

    def on_extract_progress(self, event: str, payload: dict[str, Any]) -> None:
        stats = payload.get("stats")
        current = getattr(stats, "searched_artists", 0) if stats else 0
        artist = str(payload.get("artist", ""))

        if event == "extraction_start":
            self.extract_total = int(payload.get("total_eligible", 0))

        status = ""
        if event == "artist_start":
            status = "Searching..."
        elif event == "set_loaded":
            status = f"Loaded {payload.get('title', 'Unknown')} ({payload.get('tracks', 0)} tracks)"
        elif event == "set_skipped":
            status = f"Skipped set: {payload.get('reason', 'ineligible')}"
        elif event == "artist_done":
            loaded = int(payload.get("loaded", 0))
            if loaded:
                status = f"Finished: loaded {loaded} new set{'s' if loaded != 1 else ''}"
            else:
                skipped = ", ".join(
                    f"{payload[key]} {label}"
                    for key, label in (("known", "known"), ("old", "old"), ("undated", "undated"))
                    if payload.get(key)
                )
                status = f"No eligible new sets{f' ({skipped})' if skipped else ''}"
        elif event == "aborted":
            status = f"Aborted: {payload.get('reason')}"
        elif event == "extraction_start":
            status = "Starting..."

        self._push(
            ExtractProgressEvent(
                current=current,
                total=self.extract_total,
                prefix=status,
                artist=artist,
                status=status,
                event=event,
                title=str(payload["title"]) if payload.get("title") else None,
                url=str(payload["url"]) if payload.get("url") else None,
                reason=str(payload["reason"]) if payload.get("reason") else None,
                loaded=int(payload["loaded"]) if payload.get("loaded") is not None else None,
                known=int(payload["known"]) if payload.get("known") is not None else None,
                old=int(payload["old"]) if payload.get("old") is not None else None,
                undated=int(payload["undated"]) if payload.get("undated") is not None else None,
            )
        )

    def on_extract_summary(self, extracted: int, stats: Any) -> None:
        self._push(ExtractSummaryEvent(extracted=extracted, stats=stats.__dict__))

    def on_enrich_progress(self, index: int, total: int, status: str, candidate: str) -> None:
        self._push(
            EnrichProgressEvent(current=index, total=total, status=status, candidate=candidate)
        )

    def on_curation_progress(self, index: int, total: int, status: str, message: str) -> None:
        approved = status == "approved"

        self._push(
            CurationProgressEvent(
                current=index,
                total=total,
                prefix=status,
                candidate=message,
                decision=DecisionPayload(
                    approved=approved, score=0.0, reason=message, tags=[], risk_flags=[]
                ),
            )
        )

    def on_curation_summary(self, results: list[Any]) -> None:
        self._push(CurationSummaryEvent(count=len(results)))

    def on_tidal_lookup_progress(self, event: str, payload: dict[str, Any]) -> None:
        index = payload.get("index", 0)
        total = payload.get("total", 0)
        artist = payload.get("artist", "")
        title = payload.get("title", "")
        candidate = f"{artist} - {title}"
        url = str(payload.get("url", "")) if payload.get("url") else None

        status = event
        if event == "candidate_matched":
            status = "Matched"
        elif event == "candidate_not_found":
            status = "Not Found"

        self._push(
            TidalLookupProgressEvent(
                current=index if isinstance(index, int) else 0,
                total=total if isinstance(total, int) else 0,
                prefix=status,
                candidate=candidate,
                url=url,
                status=status,
            )
        )

    def on_report_snapshot(self, snapshot: dict[str, Any]) -> None:
        self._push(ReportSnapshotEvent(snapshot=snapshot))


class DigManager:
    history_limit = 500

    def __init__(self):
        self.is_running = False
        self.lock = threading.Lock()
        self.history: deque[dict[str, Any]] = deque(maxlen=self.history_limit)
        self.subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def start(self) -> bool:
        with self.lock:
            if self.is_running:
                return False
            self.is_running = True
            self.history.clear()
            return True

    def publish(self, event: dict[str, Any]) -> None:
        with self.lock:
            self.history.append(event)
            subscribers = list(self.subscribers)

        for subscriber in subscribers:
            subscriber.put_nowait(event)

    def finish(self) -> None:
        with self.lock:
            self.is_running = False

    def subscribe(self) -> tuple[list[dict[str, Any]], asyncio.Queue[dict[str, Any]] | None]:
        with self.lock:
            history = list(self.history)
            if not self.is_running:
                return history, None

            subscriber: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            self.subscribers.add(subscriber)
            return history, subscriber

    def unsubscribe(self, subscriber: asyncio.Queue[dict[str, Any]]) -> None:
        with self.lock:
            self.subscribers.discard(subscriber)


dig_manager = DigManager()


def _get_parsed_artists(artist_str: str, title_str: str) -> list[str]:
    unique_artists = set()
    split_re = re.compile(ARTIST_SPLIT_RE.pattern + r"|\s*/\s*", re.I)

    def clean_artist(a: str) -> str:
        a = a.strip()
        return re.sub(
            r"(?i)\s+(remix|vip|bootleg|edit|dub|rework|mashup|flip|refix)$", "", a
        ).strip()

    for part in safe_split_artists(artist_str, split_re):
        cleaned = clean_artist(part)
        if cleaned:
            unique_artists.add(cleaned)

    for credit_artist, _ in extract_title_credits(title_str):
        for part in safe_split_artists(credit_artist, split_re):
            cleaned = clean_artist(part)
            if cleaned:
                unique_artists.add(cleaned)

    return sorted(unique_artists)


def _parse_tracklist_title(title: str) -> tuple[str, str, str]:
    date_match = re.search(r"(\d{4}-\d{2}-\d{2})$", title)
    date = date_match.group(1) if date_match else ""
    content = title[: date_match.start()].rstrip(" -") if date_match else title

    if " @ " in content:
        parts = content.split(" @ ", 1)
        return parts[0], parts[1], date
    elif " - " in content:
        parts = content.split(" - ", 1)
        return parts[0], parts[1], date
    return content, "", date


def _enrich_tracks(rows: list[dict[str, Any]], db: Database) -> list[dict[str, Any]]:
    # Load all entities into a dict to attach URLs without N+1 queries
    entity_map = {}
    with db.connect() as conn:
        for row in conn.execute("SELECT name, tidal_url, image_url FROM entities").fetchall():
            entity_map[row["name"]] = {"url": row["tidal_url"], "image_url": row["image_url"]}

    def _enrich_entity(name: str):
        data = entity_map.get(name)
        if data and data["url"]:
            return {"name": name, "url": data["url"], "image_url": data["image_url"]}
        return {
            "name": name,
            "url": f"https://listen.tidal.com/search/artists?q={quote(name)}",
            "image_url": None,
        }

    results = []
    for base_item in rows:
        # Convert to dict in case it's a sqlite3.Row
        item = dict(base_item)

        # Enrich Artists
        parsed_names = _get_parsed_artists(str(item.get("artist", "")), str(item.get("title", "")))
        item["parsed_artists"] = [_enrich_entity(name) for name in parsed_names]

        # Enrich Tracklists (Selectors)
        tracklists = item.get("tracklists") or []
        parsed_tls = []
        for tl in tracklists:
            raw_selector, venue, date = _parse_tracklist_title(tl["title"])

            selectors = []
            for part in safe_split_artists(raw_selector, ARTIST_SPLIT_RE):
                part = part.strip()
                if part:
                    selectors.append(_enrich_entity(part))

            parsed_tls.append(
                {
                    "selectors": selectors,
                    "venue": venue,
                    "date": date,
                    "url": tl["url"],
                }
            )
        item["parsed_tracklists"] = parsed_tls
        # Remap the candidate ID to match frontend expectations
        item["id"] = item.get("candidate_id", item.get("id"))
        results.append(item)

    return results


@app.get("/api/v1/queue")
async def get_queue(
    skip: int = 0,
    limit: int = 50,
    artists: list[str] = Query(default=[]),
    selectors: list[str] = Query(default=[]),
    genres: list[str] = Query(default=[]),
):
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()

    # Fetch investigation rows to match the CLI snapshot format
    inv_rows = investigation_rows(
        db,
        config,
        limit,
        offset=skip,
        details=True,
        status="approved",
        artists_filter=artists,
        selectors_filter=selectors,
        genres_filter=genres,
    )
    tracks = _enrich_tracks(inv_rows, db)
    db.recommendations.mark_displayed(
        [int(track["id"]) for track in tracks if track.get("id") is not None]
    )

    latest_date = None
    with db.connect() as conn:
        row = conn.execute("SELECT MAX(evaluated_at) as latest FROM evaluations").fetchone()
        if row and row["latest"]:
            latest_date = row["latest"]

    return {"latest_review_date": latest_date, "tracks": tracks}


@app.get("/api/v1/curation/cohorts/{cohort_id}/metrics")
async def get_curation_cohort_metrics(cohort_id: int):
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    metrics = db.recommendations.cohort_metrics(cohort_id)
    if metrics is None:
        raise HTTPException(status_code=404, detail="Curation cohort not found")
    return metrics


@app.get("/api/v1/metadata/selectors")
async def get_selectors_metadata():
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    with db.connect() as conn:
        rows = conn.execute("""
            SELECT e.name, COUNT(ds.discovery_id) as count
            FROM entities e
            JOIN discovery_selectors ds ON e.id = ds.entity_id
            GROUP BY e.id
            ORDER BY count DESC
            LIMIT 100
        """).fetchall()

    return {"selectors": [{"name": r["name"], "count": r["count"]} for r in rows]}


@app.get("/api/v1/metadata/genres")
async def get_genres_metadata():
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    with db.connect() as conn:
        rows = conn.execute("""
            SELECT genre, COUNT(*) as count
            FROM candidate_tracks
            WHERE genre IS NOT NULL AND genre != ''
            GROUP BY genre
            ORDER BY count DESC
            LIMIT 100
        """).fetchall()

    return {"genres": [{"name": r["genre"], "count": r["count"]} for r in rows]}


@app.get("/api/v1/metadata/artists")
async def get_artists_metadata():
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    with db.connect() as conn:
        rows = conn.execute("""
            SELECT artist, COUNT(*) as count
            FROM candidate_tracks
            GROUP BY artist
            ORDER BY count DESC
            LIMIT 150
        """).fetchall()

    return {"artists": [{"name": r["artist"], "count": r["count"]} for r in rows]}


@app.get("/api/v1/entities")
async def get_entities(
    role: Literal["producer", "selector"],
    query: str = "",
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    state: list[Literal["uncalibrated", "promising", "proven", "trusted"]] = Query(default=[]),
    preference: list[Literal["default", "block", "less", "more", "favorite"]] = Query(default=[]),
    lifecycle: Literal["active", "inactive", "all"] = "active",
    anchor_eligible: bool | None = None,
    in_recent_window: bool | None = None,
):
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    return db.entities.page(
        role,
        query=query,
        limit=limit,
        offset=offset,
        states=list(state),
        preferences=list(preference),
        lifecycle=lifecycle,
        anchor_eligible=anchor_eligible,
        in_recent_window=in_recent_window,
    )


@app.post("/api/v1/entities")
async def create_entity(request: EntityCreateRequest):
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    try:
        return db.entities.create(request.name.strip(), list(request.roles))
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get("/api/v1/entities/{entity_id}")
async def get_entity(entity_id: int):
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    entity = db.entities.get(entity_id)
    if not entity:
        raise HTTPException(status_code=404, detail="Entity not found")
    return entity


@app.put("/api/v1/entities/{entity_id}/roles/{role}/preference")
async def set_entity_preference(
    entity_id: int, role: Literal["producer", "selector"], request: RolePreferenceRequest
):
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    try:
        db.entities.set_preference(entity_id, role, request.preference)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"status": "ok"}


@app.delete("/api/v1/entities/{entity_id}/roles/{role}/preference")
async def clear_entity_preference(entity_id: int, role: Literal["producer", "selector"]):
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    try:
        db.entities.clear_preference(entity_id, role)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return {"status": "ok"}


@app.post("/api/v1/entities/{entity_id}/metadata/tidal")
async def refresh_entity_metadata(entity_id: int):
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    entity = db.entities.get(entity_id)
    if not entity:
        raise HTTPException(status_code=404, detail="Entity not found")
    try:
        url, image = TidalLoader(config.tidal, db).sync_entity_metadata(str(entity["name"]))
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    db.entities.update_entity_metadata(entity_id, url, image)
    return db.entities.get(entity_id)


@app.get("/api/v1/config")
async def read_config():
    config = build_effective_config()
    return config.model_dump()


@app.put("/api/v1/config")
async def update_config(payload: dict[str, Any]):
    config_path = Path(os.environ.get("CRATE_DIGGER_CONFIG", "config.yaml"))
    # Load existing config to keep structure where possible
    existing: dict[str, Any] = {}
    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as f:
            existing = yaml.safe_load(f) or {}

    # Merge payload
    # In a real app we'd deep merge, but since this is local config, a simple overlay works
    # Or just replace sections. Let's do a simple update for top level keys.
    for k, v in payload.items():
        existing[k] = v

    try:
        AppConfig.model_validate(existing)
    except ValidationError as error:
        raise HTTPException(status_code=422, detail=error.errors()) from error

    with config_path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(existing, f, sort_keys=False, default_flow_style=False)

    return {"status": "ok"}


@app.post("/api/v1/candidates/{candidate_id}/feedback")
async def add_feedback(candidate_id: int, request: dict[str, Any]):
    config = build_effective_config()
    db = Database(config.database.path)
    direction = request.get("direction", 1)
    if direction not in (1, 0, -1):
        raise HTTPException(status_code=400, detail="Direction must be 1, 0, or -1")
    db.init()
    db.feedback.record_feedback(candidate_id, direction)
    return {"status": "ok", "candidate_id": candidate_id, "direction": direction}


@app.delete("/api/v1/candidates/{candidate_id}/feedback")
async def remove_feedback(candidate_id: int):
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    db.feedback.clear_feedback(candidate_id)
    return {"status": "ok", "candidate_id": candidate_id}


@app.put("/api/v1/candidates/{candidate_id}/review")
async def put_review(candidate_id: int, request: ReviewRequest):
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    try:
        return db.feedback.set_review(candidate_id, request.state)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@app.delete("/api/v1/candidates/{candidate_id}/review")
async def delete_review(candidate_id: int):
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    try:
        return db.feedback.set_review(candidate_id, "pending")
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@app.post("/api/v1/dig")
async def start_dig(request: DigRequest) -> dict[str, Any]:
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    plan = db.plans.get(request.plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Discovery plan not found")
    if plan["status"] != "ready":
        raise HTTPException(status_code=409, detail="Discovery plan has already been started")
    if not dig_manager.start():
        return {"status": "Already running"}

    loop = asyncio.get_running_loop()

    def run_workflow():
        observer = None
        try:
            settings = plan["settings"]
            overrides = {**settings, "taste_profile": plan["profile"]}
            config = build_effective_config(overrides=overrides)
            pipeline = _pipeline(config, dry_run=False, with_curator=True)
            observer = AsyncQueueObserver(dig_manager, loop)
            runner = WorkflowRunner(pipeline, observer)

            options = DigOptions(plan_id=request.plan_id, no_html=True)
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
            elif loop.is_running():
                loop.call_soon_threadsafe(dig_manager.publish, error_event.model_dump())
        finally:
            loop.call_soon_threadsafe(dig_manager.finish)

    # Execute workflow in a background thread to prevent blocking the event loop
    threading.Thread(target=run_workflow, daemon=True).start()
    return {"status": "Started", "plan_id": request.plan_id}


@app.get("/api/v1/dig/stream")
async def dig_stream():
    async def event_generator():
        history, subscriber = dig_manager.subscribe()
        for event in history:
            yield {"data": json.dumps(event)}
            if event["type"] in ("complete", "error"):
                if subscriber is not None:
                    dig_manager.unsubscribe(subscriber)
                return

        if subscriber is None:
            yield {
                "data": json.dumps(
                    {"type": "error", "message": "No dig running", "code": "NOT_RUNNING"}
                ),
            }
            return

        try:
            while True:
                event = await subscriber.get()
                yield {"data": json.dumps(event)}
                if event["type"] in ("complete", "error"):
                    break
        finally:
            dig_manager.unsubscribe(subscriber)

    return EventSourceResponse(event_generator())


@app.get("/api/v1/reviewed")
async def get_reviewed(
    skip: int = 0,
    limit: int = 50,
    artists: list[str] = Query(default=[]),
    selectors: list[str] = Query(default=[]),
    genres: list[str] = Query(default=[]),
):
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()

    inv_rows = reviewed_rows(
        db,
        config,
        limit,
        offset=skip,
        details=True,
        artists_filter=artists,
        selectors_filter=selectors,
        genres_filter=genres,
    )
    tracks = _enrich_tracks(inv_rows, db)

    return {"tracks": tracks}


@app.get("/api/v1/status")
async def get_status():
    config = build_effective_config()
    db = Database(config.database.path)
    return db.status()


@app.get("/api/v1/runs/{run_id}/events")
async def get_run_events(run_id: int) -> dict[str, Any]:
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    run_record = db.observability.run_record(run_id)
    if run_record is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return {
        "run": run_record,
        "events": db.observability.run_events(run_id),
    }


def _validated_taste_profile(profile: TasteProfileRequest) -> dict[str, int]:
    values = profile.model_dump()
    from crate_digger.taste import nearest_taste_stop

    return {
        name: nearest_taste_stop(max(0, min(100, int(value)))) for name, value in values.items()
    }


@app.get("/api/v1/taste/profile")
async def get_taste_profile():
    return build_effective_config().taste_profile.model_dump()


@app.get("/api/v1/dig/plan")
async def get_dig_plan():
    config = build_effective_config()
    return _pipeline(config).create_discovery_plan(10, 5, 1)


@app.post("/api/v1/discovery-plans")
async def create_discovery_plan(request: DiscoveryPlanRequest):
    profile = (
        _validated_taste_profile(request.profile)
        if request.profile is not None
        else build_effective_config().taste_profile.model_dump()
    )
    config = build_effective_config()
    return _pipeline(config).create_discovery_plan(
        request.extract_anchors,
        request.extract_backfill,
        request.sets_per_anchor,
        profile,
        request.selectors,
    )


@app.get("/api/v1/discovery-plans/{plan_id}")
async def get_discovery_plan(plan_id: int):
    config = build_effective_config()
    db = Database(config.database.path)
    db.init()
    plan = db.plans.get(plan_id)
    if not plan:
        raise HTTPException(status_code=404, detail="Discovery plan not found")
    return plan


@app.post("/api/v1/taste/preview")
async def preview_taste_profile(profile: TasteProfileRequest):
    values = _validated_taste_profile(profile)
    config = build_effective_config()
    plan = _pipeline(config).preview_discovery_plan(10, 5, 1, values)
    sources = cast(list[dict[str, Any]], plan["sources"])
    return {
        **plan,
        "selectors": [source for source in sources if source["role"] == "selector"][:12],
        "eligible_anchors": len(sources),
        "proven_anchors": sum(source["evidence_kind"] == "proven" for source in sources),
        "exploration_anchors": sum(source["evidence_kind"] == "exploration" for source in sources),
        "evidence_states": {
            state: sum(source["evidence_state"] == state for source in sources)
            for state in ("uncalibrated", "promising", "proven", "trusted")
        },
    }


@app.put("/api/v1/taste/profile")
async def save_taste_profile(profile: TasteProfileRequest):
    values = _validated_taste_profile(profile)
    config_path = Path(os.environ.get("CRATE_DIGGER_CONFIG", "config.yaml"))
    existing: dict[str, Any] = {}
    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as handle:
            existing = yaml.safe_load(handle) or {}
    existing["taste_profile"] = values
    with config_path.open("w", encoding="utf-8") as handle:
        yaml.safe_dump(existing, handle, sort_keys=False, default_flow_style=False)
    return {"profile": values, "effects": profile_effects(values)}
