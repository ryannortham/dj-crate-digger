"""Durable, bounded stage summaries independent of the diagnostic event tail."""

from __future__ import annotations

from typing import Any

STAGES = {
    "collection": "Import collection",
    "import": "Import sets",
    "discovery": "Import sets",
    "recommendations": "Update recommendations",
    "enrichment": "Find listening links and artwork",
    "genres": "Categorise track genres",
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
    "assigned",
    "pending",
    "resolved_locally",
    "model_cached",
    "model_fresh",
    "model_failed",
)
KEPT_ACTIVITY = 20


ACTIVITY_FORMATS = {
    "collection_reading": "Reading your {label} collection",
    "collection_read": "{label}: {tracks:,} tracks read",
    "collection_failed": "{label}: could not read the collection; keeping previous tracks",
    "artist_start": "Searching for sets by {artist}",
    "plan_chosen": "{label}: {count} people in the search plan · looking for {stop_after} with new sets",
    "set_loading": "Loading tracklist details",
    "set_skipped": "Skipped a set: {reason}",
    "search_results": "{artist}: {found:,} tracklists found",
    "artist_done": "{artist}: {loaded} sets loaded, {known} already stored, {old} too old, {undated} undated",
    "feed_read": "{label} · {feed}: {outcome}, {tracks} tracks",
    "assessment_waiting": "{label}: waiting {seconds}s before retrying ({reason})",
    "assessment_retrying": "Retrying {count} unanswered assessments once",
    "link_matched": "{label} · {track}: {outcome} ({done:,} of {total:,} tracks)",
    "person_artwork": "{label} · {name}: photo {outcome}",
    "artwork_phase": "{label}: {detail}",
    "artwork_enriched": "Used {used} of {budget} catalogue requests · {failed} failed · {deferred} deferred",
    "artwork_failed": "Listening links and artwork deferred: {error}",
}


def activity(event: dict) -> str | None:
    """Product-facing facts from already-redacted events; never expose paths or source URLs."""
    kind = event["event"]
    if template := ACTIVITY_FORMATS.get(kind):
        return template.format_map(event)
    if kind in {"set_imported", "set_loaded"}:
        action = "Imported" if kind == "set_imported" else "Stored"
        return f"{action} {event['title']} · {event['tracks']:,} track entries"
    if kind == "judging":
        scope = "reviewed" if event.get("scope") == "reviews" else "candidate"
        return (
            f"Checked {event['done']:,} of {event['total']:,} {scope} tracks "
            f"· {event['requests']:,} new assessment requests"
        )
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
