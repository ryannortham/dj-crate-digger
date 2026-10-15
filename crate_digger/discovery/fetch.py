"""Fetching tracklists from every enabled set source, each with its own plan and backoff."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from crate_digger.app.progress import Progress
from crate_digger.db import Database
from crate_digger.discovery.search_plan import plan_searches
from crate_digger.discovery.source import FetchConfig, SetSource
from crate_digger.text.timeutil import parse


def fetch(
    db: Database,
    config: FetchConfig,
    sources: list[SetSource],
    artists: list[str] | None = None,
    progress: Progress | None = None,
    dry_run: bool = False,
) -> dict:
    """Run each source in turn; one blocked source does not stop the others.

    The run is blocked when any source is. A dry run returns each source's plan (whom to
    search, in order, and why) without searching.
    """
    results = {
        source.name: fetch_source(db, config, source, artists, progress, dry_run)
        for source in sources
    }
    if dry_run:
        return {"dry_run": True, "sources": results}
    return {
        "status": "blocked" if any(r["status"] == "blocked" for r in results.values()) else "done",
        "sources": results,
        "sets": sum(r.get("sets", 0) for r in results.values()),
        "tracks": sum(r.get("tracks", 0) for r in results.values()),
    }


def fetch_source(
    db: Database,
    config: FetchConfig,
    source: SetSource,
    artists: list[str] | None = None,
    progress: Progress | None = None,
    dry_run: bool = False,
) -> dict:
    """Search one source for each anchor in its plan and store every track of each new set."""
    backoff_key = f"backoff:{source.name}"
    stop_after = config.max_anchor_artists
    with db.connect() as conn:
        until = parse(db.settings.get(conn, backoff_key))
        backing_off = bool(until and until > datetime.now(UTC))
        if artists:
            plan = [{"name": name, "pool": "requested"} for name in artists]
        else:
            settings = db.settings.taste(conn)
            plan = plan_searches(conn, config, settings, stop_after * 3, source.name)
        known = db.sets.known_urls(conn, source.name)
    label = {"label": source.label}
    if dry_run:
        return label | {
            "blocked_until": until.isoformat() if backing_off and until else None,
            "stop_after": stop_after,
            "plan": plan,
        }
    if backing_off and until:
        reason = f"backing off until {until.isoformat()}"
        if progress:
            progress("source_backoff", label | {"until": until.isoformat()})
        return label | {"status": "blocked", "reason": reason}
    names = [entry["name"] for entry in plan]
    if not names:
        return label | {
            "status": "done",
            "searched": [],
            "sets": 0,
            "tracks": 0,
            "reason": "nobody to search",
        }

    if progress:
        progress("plan_chosen", label | {"count": len(names), "stop_after": stop_after})
    result = source.search(names, known, stop_after, progress)

    with db.connect() as conn:
        tracks = unidentified = 0
        for tracklist in result.tracklists:
            set_id = db.sets.save(conn, tracklist)
            stored = len(db.sets.tracks_in_set(conn, set_id))
            tracks += stored
            unidentified += len(tracklist.entries) - stored
        for check in result.checks:
            person_id = db.people.get_or_create(conn, str(check["artist"]))
            if person_id is not None:
                db.people.record_anchor_check(conn, person_id, source.name, str(check["outcome"]))
        if result.blocked:
            backoff = timedelta(hours=config.blocked_backoff_hours)
            db.settings.put(conn, backoff_key, (datetime.now(UTC) + backoff).isoformat())
    return label | {
        "status": "blocked" if result.blocked else "done",
        "searched": result.checks,
        "sets": len(result.tracklists),
        "tracks": tracks,
        "unidentified_tracks": unidentified,
        "reason": result.reason,
    }
