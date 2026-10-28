"""Durable, bounded stage summaries independent of the diagnostic event tail."""

from __future__ import annotations

from typing import Any

STAGES = {
    "collection": "Import collection",
    "import": "Import sets",
    "discovery": "Import sets",
    "recommendations": "Update recommendations",
    "enrichment": "Find listening links and artwork",
}
SUMMARY_FIELDS = (
    "done",
    "total",
    "unit",
    "scope",
    "detail",
    "warning",
    "tracks",
    "sets",
    "withheld",
    "retained",
    "deferred",
    "refresh",
    "track_links",
    "track_images",
    "artist_images",
)
KEPT_ACTIVITY = 20


def activity(event: dict) -> str | None:
    """Product-facing facts from already-redacted events; never expose paths or source URLs."""
    kind = event["event"]

    def count(value):
        return f"{value:,}"

    if kind == "collection_reading":
        return f"Reading your {event['label']} collection"
    if kind == "collection_read":
        return f"{event['label']}: {count(event['tracks'])} tracks read"
    if kind == "collection_failed":
        return f"{event['label']}: could not read the collection; keeping previous tracks"
    if kind in {"set_imported", "set_loaded"}:
        action = "Imported" if kind == "set_imported" else "Stored"
        return f"{action} {event['title']} · {count(event['tracks'])} track entries"
    if kind == "artist_start":
        return f"Searching for sets by {event['artist']}"
    if kind == "plan_chosen":
        return (
            f"{event['label']}: {event['count']} people in the search plan "
            f"· looking for {event['stop_after']} with new sets"
        )
    if kind == "set_loading":
        return "Loading tracklist details"
    if kind == "set_skipped":
        return f"Skipped a set: {event['reason']}"
    if kind == "search_results":
        return f"{event['artist']}: {count(event['found'])} tracklists found"
    if kind == "artist_done":
        return (
            f"{event['artist']}: {event['loaded']} sets loaded, {event['known']} already stored, "
            f"{event['old']} too old, {event['undated']} undated"
        )
    if kind == "feed_read":
        return f"{event['label']} · {event['feed']}: {event['outcome']}, {event['tracks']} tracks"
    if kind == "judging":
        scope = "reviewed" if event.get("scope") == "reviews" else "candidate"
        return (
            f"Checked {count(event['done'])} of {count(event['total'])} {scope} tracks "
            f"· {count(event['requests'])} new assessment requests"
        )
    if kind == "assessment_waiting":
        return f"{event['label']}: waiting {event['seconds']}s before retrying ({event['reason']})"
    if kind == "link_matched":
        return (
            f"{event['label']} · {event['track']}: {event['outcome']} "
            f"({count(event['done'])} of {count(event['total'])} tracks)"
        )
    if kind == "person_artwork":
        return f"{event['label']} · {event['name']}: photo {event['outcome']}"
    if kind == "artwork_phase":
        return f"{event['label']}: {event['detail']}"
    if kind == "artwork_enriched":
        return (
            f"Used {event['used']} of {event['budget']} catalogue requests "
            f"· {event['failed']} failed · {event['deferred']} deferred"
        )
    if kind == "artwork_failed":
        return "Listening links and artwork deferred: " + event["error"]
    if kind == "stage_progress" and event.get("detail"):
        return event["detail"]
    if kind == "blocked":
        return f"{event.get('label', 'Source')}: {event.get('reason', 'Needs attention')}"
    return None


def _record_activity(current: dict, event: dict) -> None:
    try:
        detail = activity(event)
    except (KeyError, TypeError):
        # Older or partial event payloads still advance the stage's normal summary.
        return
    if not detail:
        return
    entries = current.setdefault("activity", [])
    entry = {
        "sequence": event["sequence"],
        "elapsed": event["elapsed"],
        "event": event["event"],
        "scope": event.get("scope"),
        "detail": detail[:1024],
    }
    # One live counter per assessment phase, rather than a row for every percentage update.
    if entries and (
        entries[-1]["detail"] == entry["detail"]
        or (
            entry["event"] == entries[-1]["event"] == "judging"
            and entry["scope"] == entries[-1].get("scope")
        )
    ):
        entries[-1] = entry
    else:
        entries.append(entry)
        current["activity_count"] = current.get("activity_count", 0) + 1
    current["activity"] = entries[-KEPT_ACTIVITY:]


def initial(kind: str) -> dict[str, Any]:
    ids = {
        "digs-start": ("collection", "import", "recommendations", "enrichment"),
        "sync": ("collection", "discovery", "recommendations", "enrichment"),
    }.get(kind, ())
    return {
        "version": 1,
        "sequence": 0,
        "state": "queued",
        "stages": [{"id": key, "name": STAGES[key], "status": "pending"} for key in ids],
    }


def advance(progress: dict, event: dict) -> None:
    progress["sequence"] = event["sequence"]
    if event["event"] == "run_started":
        progress["state"] = "running"
    key = event.get("stage_id")
    provider_stage = isinstance(key, str) and key.startswith("enrichment:")
    if key not in STAGES and not provider_stage:
        return
    if provider_stage:
        progress["stages"] = [
            s for s in progress["stages"] if s["id"] != "enrichment" or s["status"] != "pending"
        ]
    current = next((s for s in progress["stages"] if s["id"] == key), None)
    if current is None:
        current = {"id": key, "name": event.get("name", STAGES.get(key, key)), "status": "pending"}
        progress["stages"].append(current)
    _record_activity(current, event)
    current.update(
        {k: event[k] for k in ("track_links", "track_images", "artist_images") if k in event}
    )
    if event["event"] == "stage_started":
        current.update(
            status="running", started_at=event["recorded_at"], started_elapsed=event["elapsed"]
        )
    elif event["event"] == "stage_finished":
        current.update(
            status=event["status"],
            finished_at=event["recorded_at"],
            finished_elapsed=event["elapsed"],
        )
        if event.get("error"):
            current["error"] = event["error"]
    if event["event"] in {"stage_progress", "stage_finished"}:
        current.update({k: event[k] for k in SUMMARY_FIELDS if k in event})
    elif event["event"] == "judging":
        current.update(
            done=event["done"],
            total=event["total"],
            unit="tracks",
            scope=event.get("scope", "candidates"),
            detail="Checking reviewed tracks"
            if event.get("scope") == "reviews"
            else "Checking candidate tracks",
        )
    elif event["event"] == "link_matched":
        current.update(
            done=event["done"],
            total=event["total"],
            unit="tracks",
            scope=event["label"],
            detail=f"Checking {'covers' if provider_stage and key.endswith(':artwork') else 'listening links'} on {event['label']}",
        )
    elif event["event"] in {"person_artwork", "artwork_phase"}:
        for field in ("done", "total", "unit", "scope"):
            current.pop(field, None)
        current.update(detail=event.get("detail") or f"Checking photos on {event['label']}")
    elif event["event"] == "blocked":
        current["error"] = (
            f"{event.get('label', 'Source')}: {event.get('reason', 'Needs attention')}"
        )


def finish(progress: dict, status: str, timestamp: str, error: str | None = None) -> None:
    progress["state"] = status
    for current in progress["stages"]:
        if current["status"] == "running":
            current.update(status=status, finished_at=timestamp)
            if error:
                current["error"] = error
        elif current["status"] == "pending":
            current.update(status="skipped", finished_at=timestamp)


def restore_activity(progress: dict | None, events: list[dict]) -> None:
    """Give older snapshots whatever factual activity remains in their redacted event tail."""
    if progress is None:
        return
    missing = {stage["id"]: stage for stage in progress["stages"] if "activity" not in stage}
    for event in events:
        if current := missing.get(event.get("stage_id")):
            _record_activity(current, event)
