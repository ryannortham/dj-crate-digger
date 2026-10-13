"""Harvesting sets from pluggable sources, anchor selection and manual import."""

from __future__ import annotations

import hashlib
import math
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Protocol

from crate_digger.config import AppConfig, Tracklists1001Config
from crate_digger.db import Database
from crate_digger.db.sets import ScrapedSet, SetTrack
from crate_digger.timeutil import parse

Progress = Callable[[str, dict[str, object]], None]
LINE_PREFIX_RE = re.compile(r"^\s*(?:\[?\d{1,2}(?::\d{2}){1,2}\]?|\d{1,3}[.)]|[-*•])\s*")


@dataclass
class HarvestResult:
    sets: list[ScrapedSet] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    blocked: bool = False
    reason: str = ""


class Source(Protocol):
    name: str

    def harvest(
        self, anchors: list[str], known_urls: set[str], progress: Progress | None = None
    ) -> HarvestResult: ...

    def fetch(self, url: str) -> ScrapedSet: ...


class TracklistsSource:
    """1001tracklists through the carried-over Playwright extractor."""

    name = "1001tracklists"

    def __init__(self, config: AppConfig, interactive: bool = False):
        self.config = config.tracklists_1001.model_copy(update={"pause_for_captcha": interactive})
        self.playwright = config.playwright.model_copy(
            update={"headless": config.playwright.headless and not interactive}
        )

    def harvest(
        self, anchors: list[str], known_urls: set[str], progress: Progress | None = None
    ) -> HarvestResult:
        from crate_digger.extractors.tracklists_1001 import OneThousandOneTracklistsExtractor

        extractor = OneThousandOneTracklistsExtractor(
            self.config, anchors, self.playwright, known_source_urls=known_urls
        )
        result = extractor.extract_with_stats(progress)
        return HarvestResult(
            sets=_group_discoveries(result.discoveries, self.name),
            checks=result.stats.artist_checks or [],
            blocked=result.stats.blocked,
            reason=result.stats.abort_reason,
        )

    def fetch(self, url: str) -> ScrapedSet:
        from playwright.sync_api import sync_playwright
        from playwright_stealth import Stealth

        from crate_digger.extractors.tracklists_1001 import OneThousandOneTracklistsExtractor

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


def _group_discoveries(discoveries: list, source: str) -> list[ScrapedSet]:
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
        scraped.tracks.append(SetTrack(discovery.artist, discovery.title, context.get("cue", "")))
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


def _cooldown_hours(config: Tracklists1001Config, outcome: str | None) -> int:
    return {
        "productive": config.anchor_cooldown_productive_hours,
        "empty": config.anchor_cooldown_empty_hours,
    }.get(outcome or "", config.anchor_cooldown_error_hours)


def select_anchors(
    conn: sqlite3.Connection, config: Tracklists1001Config, limit: int, at: datetime | None = None
) -> list[dict]:
    """Return favourite and 'more' DJs, then top collection artists, skipping cooldowns.

    Collection artists are scored by owned tracks, plays and ratings, with tracks added in
    the last year counting double. Blocked DJs are never searched; 'less' halves the score.
    """
    at = at or datetime.now(UTC)
    recent = (at - timedelta(days=365)).date().isoformat()
    rows = conn.execute(
        """
        SELECT p.id, p.name, p.anchor_checked_at, p.anchor_outcome, pp.preference,
               COALESCE(SUM(
                   (1 + t.play_count * 0.25 + t.rating * 0.2)
                   * (CASE WHEN t.date_added >= ? THEN 1.0 ELSE 0.5 END)
               ), 0) AS collection_score
        FROM people p
        LEFT JOIN person_prefs pp ON pp.person_id = p.id AND pp.role = 'dj'
        LEFT JOIN track_credits tc ON tc.person_id = p.id AND tc.role = 'artist'
        LEFT JOIN tracks t ON t.id = tc.track_id AND t.owned = 1
        GROUP BY p.id
        HAVING (collection_score > 0 OR pp.preference IN ('more', 'favourite'))
           AND COALESCE(pp.preference, '') != 'block'
        """,
        (recent,),
    ).fetchall()
    rank = {"favourite": 2, "more": 1}
    anchors = []
    for row in rows:
        checked = parse(row["anchor_checked_at"])
        hours = _cooldown_hours(config, row["anchor_outcome"])
        if checked and checked + timedelta(hours=hours) > at:
            continue
        score = row["collection_score"] * (0.5 if row["preference"] == "less" else 1.0)
        anchors.append(
            {
                "person_id": row["id"],
                "name": row["name"],
                "preference": row["preference"],
                "score": round(math.log1p(score), 3),
                "_rank": rank.get(row["preference"] or "", 0),
            }
        )
    anchors.sort(key=lambda anchor: (-anchor["_rank"], -anchor["score"], anchor["name"]))
    return [{k: v for k, v in anchor.items() if k != "_rank"} for anchor in anchors[:limit]]


def harvest(
    config: AppConfig,
    db: Database,
    source: Source,
    anchors: list[str] | None = None,
    progress: Progress | None = None,
) -> dict:
    """Search anchors on a source and store every track of each new set."""
    backoff_key = f"backoff:{source.name}"
    with db.connect() as conn:
        until = parse(db.settings.get(conn, backoff_key))
        if until and until > datetime.now(UTC):
            return {"status": "blocked", "reason": f"backing off until {until.isoformat()}"}
        limit = config.tracklists_1001.max_anchor_artists * 3
        chosen = anchors or [
            anchor["name"] for anchor in select_anchors(conn, config.tracklists_1001, limit)
        ]
        known = db.sets.known_urls(conn, source.name)
    if not chosen:
        return {"status": "done", "anchors": [], "sets": 0, "tracks": 0, "reason": "no anchors"}

    result = source.harvest(chosen, known, progress)

    with db.connect() as conn:
        tracks = 0
        for scraped in result.sets:
            db.sets.save(conn, scraped)
            tracks += len(scraped.tracks)
        for check in result.checks:
            person_id = db.people.get_or_create(conn, str(check["artist"]))
            if person_id is not None:
                db.people.record_anchor_check(conn, person_id, str(check["outcome"]))
        if result.blocked:
            backoff = timedelta(hours=config.tracklists_1001.blocked_backoff_hours)
            db.settings.put(conn, backoff_key, (datetime.now(UTC) + backoff).isoformat())
    return {
        "status": "blocked" if result.blocked else "done",
        "anchors": result.checks,
        "sets": len(result.sets),
        "tracks": tracks,
        "reason": result.reason,
    }


def import_set(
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
