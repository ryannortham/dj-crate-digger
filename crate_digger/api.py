import asyncio
import json
import re
import threading
from collections import deque
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import yaml
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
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
from crate_digger.config import load_config
from crate_digger.db import Database
from crate_digger.events import WorkflowObserver
from crate_digger.extractors.tracklists_1001 import TracklistsBlockedError
from crate_digger.loaders.tidal import TidalLoader
from crate_digger.normalise import ARTIST_SPLIT_RE, safe_split_artists
from crate_digger.reporting import investigation_rows, reviewed_rows
from crate_digger.taste import plan_anchors, profile_effects, rank_entries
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
    selectors: list[str] = []


class TasteProfileRequest(BaseModel):
    familiarity: int = 50
    selector_trust: int = 50
    exposure: int = 50
    freshness: int = 50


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

    def on_curation_summary(self, results: dict[int, Any]) -> None:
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
    config = load_config()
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

    latest_date = None
    with db.connect() as conn:
        row = conn.execute("SELECT MAX(evaluated_at) as latest FROM evaluations").fetchone()
        if row and row["latest"]:
            latest_date = row["latest"]

    return {"latest_review_date": latest_date, "tracks": tracks}


@app.get("/api/v1/metadata/selectors")
async def get_selectors_metadata():
    config = load_config()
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
    config = load_config()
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
    config = load_config()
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
async def get_entities(role: Literal["producer", "selector"] | None = None, query: str = ""):
    config = load_config()
    db = Database(config.database.path)
    db.init()
    if role:
        return {"entities": db.entities.list(role, query=query)}
    with db.connect() as conn:
        rows = conn.execute("""
            WITH producer_feedback AS (
                SELECT ca.entity_id, SUM(f.direction) as net
                FROM feedback_events f
                JOIN candidate_artists ca ON f.candidate_id = ca.candidate_id
                GROUP BY ca.entity_id
            ),
            selector_feedback AS (
                SELECT ds.entity_id, SUM(f.direction) as net
                FROM feedback_events f
                JOIN discoveries d ON f.candidate_id = d.candidate_id
                JOIN discovery_selectors ds ON d.id = ds.discovery_id
                GROUP BY ds.entity_id
            )
            SELECT e.id, e.name, 
                   COALESCE(pf.net, 0) as producer_feedback, 
                   COALESCE(sf.net, 0) as selector_feedback,
                   COALESCE(pf.net, 0) + COALESCE(sf.net, 0) as net_feedback
            FROM entities e
            LEFT JOIN producer_feedback pf ON e.id = pf.entity_id
            LEFT JOIN selector_feedback sf ON e.id = sf.entity_id
            ORDER BY net_feedback DESC, e.id DESC
            LIMIT 100
        """).fetchall()

    # Format role depending on where feedback came from
    results = []
    for r in rows:
        d = dict(r)
        roles = []
        if d["producer_feedback"] != 0:
            roles.append("Producer")
        if d["selector_feedback"] != 0:
            roles.append("Selector")
        d["role"] = " & ".join(roles) if roles else "Unknown"
        results.append(d)
    return results


@app.post("/api/v1/entities")
async def create_entity(request: EntityCreateRequest):
    config = load_config()
    db = Database(config.database.path)
    db.init()
    try:
        return db.entities.create(request.name.strip(), request.roles)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.get("/api/v1/entities/{entity_id}")
async def get_entity(entity_id: int):
    config = load_config()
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
    config = load_config()
    db = Database(config.database.path)
    db.init()
    try:
        db.entities.set_preference(entity_id, role, request.preference)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"status": "ok"}


@app.delete("/api/v1/entities/{entity_id}/roles/{role}/preference")
async def clear_entity_preference(entity_id: int, role: Literal["producer", "selector"]):
    config = load_config()
    db = Database(config.database.path)
    db.init()
    try:
        db.entities.clear_preference(entity_id, role)
    except ValueError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return {"status": "ok"}


@app.post("/api/v1/entities/{entity_id}/metadata/tidal")
async def refresh_entity_metadata(entity_id: int):
    config = load_config()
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
    config = load_config()
    return config.model_dump()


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


@app.delete("/api/v1/candidates/{candidate_id}/feedback")
async def remove_feedback(candidate_id: int):
    config = load_config()
    db = Database(config.database.path)
    db.init()
    db.feedback.clear_feedback(candidate_id)
    return {"status": "ok", "candidate_id": candidate_id}


@app.post("/api/v1/dig")
async def start_dig(request: DigRequest) -> dict[str, Any]:
    if not dig_manager.start():
        return {"status": "Already running"}

    loop = asyncio.get_running_loop()

    def run_workflow():
        observer = None
        try:
            config = load_config()
            pipeline = _pipeline(None, dry_run=request.dry_run)
            observer = AsyncQueueObserver(dig_manager, loop)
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
            elif loop.is_running():
                loop.call_soon_threadsafe(dig_manager.publish, error_event.model_dump())
        finally:
            loop.call_soon_threadsafe(dig_manager.finish)

    # Execute workflow in a background thread to prevent blocking the event loop
    threading.Thread(target=run_workflow, daemon=True).start()
    return {"status": "Started"}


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
    config = load_config()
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
    config = load_config()
    db = Database(config.database.path)
    db.init()
    return db.status()


def _infer_influence(search_mod: float, curation_mod: float) -> str:
    if search_mod <= -100 or curation_mod <= -5:
        return "banned"
    if search_mod < 0 or curation_mod < 0:
        return "suppressed"
    if search_mod >= 100 or curation_mod >= 10:
        return "max"
    if search_mod >= 10 or curation_mod >= 2:
        return "boosted"
    return "neutral"


def _calc_artist_score(base_search: float, base_curation: float, config: Any) -> float:
    # Mimic rule engine: base producer score bounded to 100, then apply additive nudge
    score = min(max(base_search, 0.0), 100.0)
    nudge = base_curation * config.curation.rules.nudge_step_points
    return min(max(score + nudge, 0.0), 100.0)


def _calc_selector_score(base_search: float, base_curation: float, config: Any) -> float:
    # Represent the actual priority score used for digging in the UI
    score = min(max(base_search, 0.0), 100.0)
    nudge = base_curation * config.curation.rules.nudge_step_points
    return min(max(score + nudge, 0.0), 100.0)


@app.get("/api/v1/rankings")
async def get_rankings():
    config = load_config()
    db = Database(config.database.path)
    db.init()
    with db.connect() as conn:
        artist_rows = conn.execute("""
            WITH manual AS (
                SELECT canonical_name, search_modifier, curation_modifier
                FROM manual_scores
                WHERE is_selector = 0
            ),
            feedback AS (
                SELECT ca.entity_id, e.canonical_name, SUM(f.direction) as net
                FROM feedback_events f
                JOIN candidate_artists ca ON f.candidate_id = ca.candidate_id
                JOIN entities e ON ca.entity_id = e.id
                GROUP BY e.canonical_name
            )
            SELECT * FROM (
                SELECT 
                    COALESCE(a.display_artist, m.canonical_name) as name,
                    COALESCE(a.canonical_artist, m.canonical_name) as canonical_name,
                    COALESCE(a.priority_score, 0.0) as base_search_score,
                    COALESCE(m.search_modifier, 0.0) as search_modifier,
                    COALESCE(f.net, 0) as base_curation_score,
                    COALESCE(m.curation_modifier, 0.0) as curation_modifier,
                    e.tidal_url as url,
                    e.image_url
                FROM artist_scores a
                LEFT JOIN manual m ON a.canonical_artist = m.canonical_name
                LEFT JOIN feedback f ON a.canonical_artist = f.canonical_name
                LEFT JOIN entities e ON a.canonical_artist = e.canonical_name
                UNION
                SELECT 
                    m.canonical_name as name,
                    m.canonical_name as canonical_name,
                    0.0 as base_search_score,
                    m.search_modifier,
                    COALESCE(f.net, 0) as base_curation_score,
                    m.curation_modifier,
                    e.tidal_url as url,
                    e.image_url
                FROM manual m
                LEFT JOIN feedback f ON m.canonical_name = f.canonical_name
                LEFT JOIN entities e ON m.canonical_name = e.canonical_name
                WHERE m.canonical_name NOT IN (SELECT canonical_artist FROM artist_scores)
            )
            ORDER BY (base_search_score + search_modifier) DESC, (base_curation_score + curation_modifier) DESC
        """).fetchall()

        selector_rows = conn.execute("""
            WITH manual AS (
                SELECT canonical_name, search_modifier, curation_modifier
                FROM manual_scores
                WHERE is_selector = 1
            ),
            feedback AS (
                SELECT ds.entity_id, e.canonical_name, SUM(f.direction) as net
                FROM feedback_events f
                JOIN discoveries d ON f.candidate_id = d.candidate_id
                JOIN discovery_selectors ds ON d.id = ds.discovery_id
                JOIN entities e ON ds.entity_id = e.id
                GROUP BY e.canonical_name
            ),
            entity_selectors AS (
                SELECT DISTINCT e.name as display_name, e.canonical_name, e.tidal_url, e.image_url
                FROM entities e
                JOIN discovery_selectors ds ON e.id = ds.entity_id
            )
            SELECT * FROM (
                SELECT 
                    COALESCE(es.display_name, m.canonical_name) as name,
                    COALESCE(es.canonical_name, m.canonical_name) as canonical_name,
                    COALESCE(ss.priority_score, 0.0) as base_search_score,
                    COALESCE(m.search_modifier, 0.0) as search_modifier,
                    COALESCE(f.net, 0) as base_curation_score,
                    COALESCE(m.curation_modifier, 0.0) as curation_modifier,
                    es.tidal_url as url,
                    es.image_url
                FROM entity_selectors es
                LEFT JOIN selector_scores ss ON es.canonical_name = ss.canonical_selector
                LEFT JOIN manual m ON es.canonical_name = m.canonical_name
                LEFT JOIN feedback f ON es.canonical_name = f.canonical_name
                UNION
                SELECT 
                    m.canonical_name as name,
                    m.canonical_name as canonical_name,
                    0.0 as base_search_score,
                    m.search_modifier,
                    COALESCE(f.net, 0) as base_curation_score,
                    m.curation_modifier,
                    e.tidal_url as url,
                    e.image_url
                FROM manual m
                LEFT JOIN feedback f ON m.canonical_name = f.canonical_name
                LEFT JOIN entities e ON m.canonical_name = e.canonical_name
                WHERE m.canonical_name NOT IN (SELECT canonical_name FROM entity_selectors)
            )
            ORDER BY (base_search_score + search_modifier) DESC, (base_curation_score + curation_modifier) DESC
        """).fetchall()

    artists = []
    for r in artist_rows:
        base_score = float(r["base_search_score"] + r["search_modifier"])
        feedback = float(r["base_curation_score"] + r["curation_modifier"])
        artists.append(
            {
                "name": r["name"],
                "canonical_name": r["canonical_name"],
                "url": r["url"],
                "image_url": r["image_url"],
                "system_score": _calc_artist_score(
                    base_score,
                    feedback,
                    config,
                ),
                "base_score": base_score,
                "feedback": feedback,
                "why": (
                    f"{int(r['base_search_score'])} library affinity"
                    + (f", {feedback:+.0f} review signal" if feedback else "")
                ),
                "influence": _infer_influence(
                    float(r["search_modifier"]), float(r["curation_modifier"])
                ),
            }
        )

    selectors = []
    for r in selector_rows:
        base_score = float(r["base_search_score"] + r["search_modifier"])
        feedback = float(r["base_curation_score"] + r["curation_modifier"])
        selectors.append(
            {
                "name": r["name"],
                "canonical_name": r["canonical_name"],
                "url": r["url"],
                "image_url": r["image_url"],
                "system_score": _calc_selector_score(
                    base_score,
                    feedback,
                    config
                ),
                "base_score": base_score,
                "feedback": feedback,
                "why": (
                    f"{int(r['base_search_score'])} discovery affinity"
                    + (f", {feedback:+.0f} review signal" if feedback else "")
                ),
                "influence": _infer_influence(
                    float(r["search_modifier"]), float(r["curation_modifier"])
                ),
            }
        )

    return {"artists": artists, "selectors": selectors}


def _validated_taste_profile(profile: TasteProfileRequest) -> dict[str, int]:
    values = profile.model_dump()
    from crate_digger.taste import nearest_taste_stop

    return {name: nearest_taste_stop(max(0, min(100, int(value)))) for name, value in values.items()}


@app.get("/api/v1/taste/profile")
async def get_taste_profile():
    return load_config().taste_profile.model_dump()


@app.get("/api/v1/dig/plan")
async def get_dig_plan():
    config = load_config()
    db = Database(config.database.path)
    db.init()
    limit = 10
    backfill = 5
    source_names, cooled_down = db.library.eligible_anchor_artists(
        "1001tracklists",
        {
            "productive": config.tracklists_1001.anchor_cooldown_productive_hours,
            "empty": config.tracklists_1001.anchor_cooldown_empty_hours,
            "error": config.tracklists_1001.anchor_cooldown_error_hours,
            "aborted": config.tracklists_1001.anchor_cooldown_error_hours,
        },
        limit=limit,
        backfill_cap=backfill,
        respect_cooldown=config.tracklists_1001.respect_anchor_cooldown,
        min_priority_score=config.tracklists_1001.min_anchor_priority,
        familiarity=config.taste_profile.familiarity,
        selector_trust=config.taste_profile.selector_trust,
    )
    candidates = {candidate.name: candidate for candidate in db.library.anchor_candidates()}
    return {
        "sources": [
            {
                "name": name,
                "role": candidates[name].entity_type,
                "kind": "planned",
                "reason": candidates[name].reason,
            }
            for name in source_names
        ],
        "cooled_down_sources": cooled_down,
    }


@app.post("/api/v1/taste/preview")
async def preview_taste_profile(profile: TasteProfileRequest):
    values = _validated_taste_profile(profile)
    rankings = await get_rankings()
    artists = rank_entries(rankings["artists"], values["familiarity"])
    effects = profile_effects(values)
    config = load_config()
    db = Database(config.database.path)
    db.init()
    candidates = db.library.anchor_candidates()
    # Match the guided web dig defaults rather than the broader extractor config.
    preview_anchor_limit = 10
    planned = plan_anchors(
        candidates,
        values["familiarity"],
        values["selector_trust"],
        preview_anchor_limit,
    )
    selector_candidates = [candidate for candidate in candidates if candidate.entity_type == "selector"]
    selector_plan = plan_anchors(
        selector_candidates,
        familiarity=50,
        selector_trust=values["selector_trust"],
        limit=preview_anchor_limit,
    )
    neutral_selector_plan = plan_anchors(
        selector_candidates,
        familiarity=50,
        selector_trust=50,
        limit=preview_anchor_limit,
    )
    neutral_selector_ranks = {
        anchor.candidate.canonical_name: index
        for index, anchor in enumerate(neutral_selector_plan, start=1)
    }
    selectors = [
        {
            "canonical_name": anchor.candidate.canonical_name,
            "name": anchor.candidate.name,
            "preview_score": anchor.score,
            "rank": index,
            "rank_change": neutral_selector_ranks.get(anchor.candidate.canonical_name, 0) - index,
            "why": anchor.candidate.reason or (
                "Connected selector exploration" if anchor.kind == "exploration" else "Collection evidence"
            ),
            "kind": anchor.kind,
        }
        for index, anchor in enumerate(selector_plan, start=1)
    ]
    anchors = [
        anchor
        for anchor in planned
        if anchor.kind == "exploration" or anchor.score >= effects["min_anchor_priority"]
    ]
    return {
        "profile": values,
        "effects": effects,
        "artists": artists[:12],
        "selectors": selectors[:12],
        "eligible_anchors": len(anchors),
        "proven_anchors": sum(anchor.kind == "proven" for anchor in anchors),
        "exploration_anchors": sum(anchor.kind == "exploration" for anchor in anchors),
    }


@app.put("/api/v1/taste/profile")
async def save_taste_profile(profile: TasteProfileRequest):
    values = _validated_taste_profile(profile)
    config_path = Path("config.yaml")
    existing: dict[str, Any] = {}
    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as handle:
            existing = yaml.safe_load(handle) or {}
    existing["taste_profile"] = values
    with config_path.open("w", encoding="utf-8") as handle:
        yaml.safe_dump(existing, handle, sort_keys=False, default_flow_style=False)
    return {"profile": values, "effects": profile_effects(values)}


class OverrideRequest(BaseModel):
    is_selector: bool
    influence: Literal["banned", "suppressed", "neutral", "boosted", "max"]
    display_name: str | None = None


@app.put("/api/v1/rankings/{canonical_name}")
async def update_ranking(canonical_name: str, request: OverrideRequest):
    search_mod, curation_mod = 0.0, 0.0
    if request.influence == "banned":
        search_mod, curation_mod = -999.0, -10.0
    elif request.influence == "suppressed":
        search_mod, curation_mod = -50.0, -3.0
    elif request.influence == "boosted":
        search_mod, curation_mod = 50.0, 3.0
    elif request.influence == "max":
        search_mod, curation_mod = 150.0, 10.0

    config = load_config()
    db = Database(config.database.path)
    db.init()
    now = __import__("datetime").datetime.now(__import__("datetime").UTC).isoformat()
    display_name = request.display_name or canonical_name
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO manual_scores (name, canonical_name, is_selector, search_modifier, curation_modifier, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(canonical_name, is_selector) DO UPDATE SET
                search_modifier = excluded.search_modifier,
                curation_modifier = excluded.curation_modifier,
                updated_at = excluded.updated_at
        """,
            (
                display_name,
                canonical_name,
                int(request.is_selector),
                search_mod,
                curation_mod,
                now,
                now,
            ),
        )
    return {"status": "ok"}
