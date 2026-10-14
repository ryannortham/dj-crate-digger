"""Fetching sets from pluggable sources, and adding one set by hand."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Protocol

from crate_digger.config import AppConfig
from crate_digger.db import Database
from crate_digger.db.sets import ScrapedSet, SetTrack
from crate_digger.progress import Progress
from crate_digger.search_plan import plan_searches
from crate_digger.timeutil import parse

if TYPE_CHECKING:
    from crate_digger.tracklists_1001 import Discovery

LINE_PREFIX_RE = re.compile(r"^\s*(?:\[?\d{1,2}(?::\d{2}){1,2}\]?|\d{1,3}[.)]|[-*•])\s*")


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


class TracklistsSource:
    """1001tracklists through the carried-over Playwright extractor."""

    name = "1001tracklists"

    def __init__(self, config: AppConfig, headed: bool = False):
        self.config = config.tracklists_1001.model_copy(update={"pause_for_captcha": headed})
        self.playwright = config.playwright.model_copy(
            update={"headless": config.playwright.headless and not headed}
        )

    def search(
        self, names: list[str], known_urls: set[str], progress: Progress | None = None
    ) -> SearchResult:
        from crate_digger.tracklists_1001 import OneThousandOneTracklistsExtractor

        extractor = OneThousandOneTracklistsExtractor(
            self.config, names, self.playwright, known_source_urls=known_urls
        )
        result = extractor.search(progress)
        return SearchResult(
            sets=_group_discoveries(result.discoveries, self.name),
            checks=result.stats.artist_checks,
            blocked=result.stats.blocked,
            reason=result.stats.abort_reason,
        )

    def fetch(self, url: str) -> ScrapedSet:
        from playwright.sync_api import sync_playwright
        from playwright_stealth import Stealth

        from crate_digger.tracklists_1001 import OneThousandOneTracklistsExtractor

        extractor = OneThousandOneTracklistsExtractor(self.config, [], self.playwright)
        with sync_playwright() as playwright:
            browser = extractor._launch_browser(playwright)
            try:
                page = browser.new_page()
                Stealth().apply_stealth_sync(page)
                page.set_default_timeout(int(self.config.page_timeout_seconds * 1000))
                html = extractor._load_tracklist(page, url)
            finally:
                browser.close()
        if not html:
            raise ValueError(f"No tracklist found at {url}")
        discoveries = extractor.parse_tracklist(html, url)
        sets = _group_discoveries(discoveries, self.name)
        if not sets:
            raise ValueError(f"No tracks found at {url}")
        return sets[0]


def _group_discoveries(discoveries: list[Discovery], source: str) -> list[ScrapedSet]:
    sets: dict[str, ScrapedSet] = {}
    for discovery in discoveries:
        context = discovery.context
        scraped = sets.setdefault(
            discovery.source_url,
            ScrapedSet(
                source=source,
                url=discovery.source_url,
                title=str(context.get("tracklist_title") or discovery.source_url),
                tracks=[],
                recorded_at=context.get("recorded_at"),
                genres=list(context.get("genres") or []),
            ),
        )
        scraped.tracks.append(
            SetTrack(
                discovery.artist, discovery.title, context.get("cue", ""), context.get("plays")
            )
        )
    return list(sets.values())


def parse_pasted_tracklist(text: str) -> list[SetTrack]:
    """Parse 'Artist - Title' lines, ignoring numbering, timestamps and other lines."""
    tracks = []
    for line in text.splitlines():
        line = LINE_PREFIX_RE.sub("", line).strip()
        if " - " not in line:
            continue
        artist, title = (part.strip() for part in line.split(" - ", maxsplit=1))
        if artist and title:
            tracks.append(SetTrack(artist, title))
    return tracks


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


def add(
    db: Database,
    *,
    url: str | None = None,
    text: str | None = None,
    title: str | None = None,
    source: Source | None = None,
) -> dict:
    """Store a set from a source URL or a pasted tracklist."""
    if text:
        tracks = parse_pasted_tracklist(text)
        if not tracks:
            raise ValueError("No 'Artist - Title' lines found in the tracklist")
        digest = hashlib.sha256(text.encode()).hexdigest()[:16]
        scraped = ScrapedSet(
            source="manual",
            url=url or f"manual:{digest}",
            title=title or "Manual import",
            tracks=tracks,
        )
    elif url and source:
        scraped = source.fetch(url)
        if title:
            scraped.title = title
    else:
        raise ValueError("Provide a pasted tracklist, or a URL for a supported source")
    with db.connect() as conn:
        set_id = db.sets.save(conn, scraped)
        stored = db.sets.tracks_in_set(conn, set_id)
    return {
        "set_id": set_id,
        "title": scraped.title,
        "tracks": len(stored),
        "owned": sum(1 for track in stored if track["owned"]),
    }
