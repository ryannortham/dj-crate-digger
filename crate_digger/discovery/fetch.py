"""Fetching sets from pluggable sources."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

from crate_digger.app.config import AppConfig
from crate_digger.app.progress import Progress
from crate_digger.db import Database
from crate_digger.db.sets import ScrapedSet
from crate_digger.discovery.search_plan import plan_searches
from crate_digger.text.timeutil import parse


@dataclass
class SearchResult:
    sets: list[ScrapedSet] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    blocked: bool = False
    reason: str = ""


class Source(Protocol):
    name: str

    def search(
        self, names: list[str], known_urls: set[str], progress: Progress | None = None
    ) -> SearchResult: ...

    def fetch(self, url: str) -> ScrapedSet: ...


def fetch(
    config: AppConfig,
    db: Database,
    source: Source,
    artists: list[str] | None = None,
    progress: Progress | None = None,
    dry_run: bool = False,
) -> dict:
    """Search a source for each anchor in the plan and store every track of each new set.

    A dry run returns the plan (whom to search, in order, and why) without searching.
    """
    backoff_key = f"backoff:{source.name}"
    with db.connect() as conn:
        until = parse(db.settings.get(conn, backoff_key))
        backing_off = bool(until and until > datetime.now(UTC))
        if artists:
            plan = [{"name": name, "pool": "requested"} for name in artists]
        else:
            limit = config.tracklists_1001.max_anchor_artists * 3
            settings = db.settings.taste(conn)
            plan = plan_searches(conn, config.tracklists_1001, settings, limit)
        known = db.sets.known_urls(conn, source.name)
    stop_after = config.tracklists_1001.max_anchor_artists
    if dry_run:
        return {
            "dry_run": True,
            "blocked_until": until.isoformat() if backing_off and until else None,
            "stop_after": stop_after,
            "plan": plan,
        }
    if backing_off and until:
        return {"status": "blocked", "reason": f"backing off until {until.isoformat()}"}
    names = [entry["name"] for entry in plan]
    if not names:
        return {
            "status": "done",
            "searched": [],
            "sets": 0,
            "tracks": 0,
            "reason": "nobody to search",
        }

    if progress:
        progress("plan_chosen", {"count": len(names), "stop_after": stop_after})
    result = source.search(names, known, progress)

    with db.connect() as conn:
        tracks = unidentified = 0
        for scraped in result.sets:
            set_id = db.sets.save(conn, scraped)
            stored = len(db.sets.tracks_in_set(conn, set_id))
            tracks += stored
            unidentified += len(scraped.tracks) - stored
        for check in result.checks:
            person_id = db.people.get_or_create(conn, str(check["artist"]))
            if person_id is not None:
                db.people.record_anchor_check(conn, person_id, str(check["outcome"]))
        if result.blocked:
            backoff = timedelta(hours=config.tracklists_1001.blocked_backoff_hours)
            db.settings.put(conn, backoff_key, (datetime.now(UTC) + backoff).isoformat())
    return {
        "status": "blocked" if result.blocked else "done",
        "searched": result.checks,
        "sets": len(result.sets),
        "tracks": tracks,
        "unidentified_tracks": unidentified,
        "reason": result.reason,
    }
