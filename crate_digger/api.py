import asyncio
import json
import re
import threading
import yaml
from urllib.parse import quote
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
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
    EnrichProgressEvent,
)
from crate_digger.reporting import investigation_rows, reviewed_rows
from crate_digger.extractors.tracklists_1001 import TracklistsBlockedError
from crate_digger.normalise import ARTIST_SPLIT_RE, safe_split_artists
from crate_digger.track_utils import extract_title_credits
from crate_digger.reporting import investigation_rows, reviewed_rows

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

    def on_extract_progress(self, event: str, payload: dict[str, Any]) -> None:
        stats = payload.get("stats")
        current = getattr(stats, "searched_artists", 0) if stats else 0
        artist = str(payload.get("artist", ""))
        
        status = ""
        prefix = artist if artist else event
        if event == "artist_start":
            status = "Searching..."
        elif event == "set_loaded":
            status = f"Loaded {payload.get('title', 'Unknown')} ({payload.get('tracks', 0)} tracks)"
        elif event == "artist_done":
            status = f"Finished (Loaded {payload.get('loaded', 0)} sets)"
        elif event == "aborted":
            status = f"Aborted: {payload.get('reason')}"
        elif event == "extraction_start":
            status = "Starting..."

        self._push(
            ExtractProgressEvent(
                current=current, 
                total=10, 
                prefix=status, 
                artist=artist, 
                status=status
            )
        )

    def on_extract_summary(self, extracted: int, stats: Any) -> None:
        self._push(ExtractSummaryEvent(extracted=extracted, stats=stats.__dict__))

    def on_enrich_progress(self, index: int, total: int, status: str, candidate: str) -> None:
        self._push(
            EnrichProgressEvent(
                current=index,
                total=total,
                status=status,
                candidate=candidate
            )
        )

    def on_curation_progress(
        self, index: int, total: int, status: str, message: str
    ) -> None:
        approved = status == "approved"
        
        self._push(
            CurationProgressEvent(
                current=index,
                total=total,
                prefix=status,
                candidate=message,
                decision=DecisionPayload(
                    approved=approved,
                    score=0.0,
                    reason=message,
                    tags=[],
                    risk_flags=[]
                )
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
    def __init__(self):
        self.queue: asyncio.Queue[dict[str, Any]] | None = None
        self.is_running = False
        self.lock = threading.Lock()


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
    genres: list[str] = Query(default=[])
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
        genres_filter=genres
    )
    tracks = _enrich_tracks(inv_rows, db)
    
    latest_date = None
    with db.connect() as conn:
        row = conn.execute("SELECT MAX(evaluated_at) as latest FROM evaluations").fetchone()
        if row and row["latest"]:
            latest_date = row["latest"]
            
    return {
        "latest_review_date": latest_date,
        "tracks": tracks
    }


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
        
    return {
        "selectors": [{"name": r["name"], "count": r["count"]} for r in rows]
    }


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
        
    return {
        "genres": [{"name": r["genre"], "count": r["count"]} for r in rows]
    }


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
        
    return {
        "artists": [{"name": r["artist"], "count": r["count"]} for r in rows]
    }


@app.get("/api/v1/entities")
async def get_entities():
    config = load_config()
    db = Database(config.database.path)
    db.init()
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
                "data": json.dumps({"type": "error", "message": "No dig running", "code": "NOT_RUNNING"}),
            }
            return

        while True:
            event = await dig_manager.queue.get()
            yield {"data": json.dumps(event)}
            if event["type"] in ("complete", "error"):
                break

    return EventSourceResponse(event_generator())



@app.get("/api/v1/reviewed")
async def get_reviewed(
    skip: int = 0, 
    limit: int = 50,
    artists: list[str] = Query(default=[]),
    selectors: list[str] = Query(default=[]),
    genres: list[str] = Query(default=[])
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
        genres_filter=genres
    )
    tracks = _enrich_tracks(inv_rows, db)
    
    return {
        "tracks": tracks
    }

@app.get("/api/v1/status")
async def get_status():
    config = load_config()
    db = Database(config.database.path)
    db.init()
    return db.status()

