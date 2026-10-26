"""Durable, bounded stage summaries independent of the diagnostic event tail."""

from __future__ import annotations

from typing import Any

STAGES = {
    "collection": "Update your collection",
    "import": "Import selected sets",
    "discovery": "Find tracklists",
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
)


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
    if key not in STAGES:
        return
    current = next((s for s in progress["stages"] if s["id"] == key), None)
    if current is None:
        current = {"id": key, "name": event.get("name", STAGES.get(key, key)), "status": "pending"}
        progress["stages"].append(current)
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
            detail=f"Checking listening links on {event['label']}",
        )
    elif event["event"] == "person_artwork":
        for field in ("done", "total", "unit", "scope"):
            current.pop(field, None)
        current.update(detail=f"Checking photos on {event['label']}")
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
