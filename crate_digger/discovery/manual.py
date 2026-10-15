"""Adding one set by hand, from a source URL or a pasted tracklist."""

from __future__ import annotations

import hashlib
import re

from crate_digger.db import Database
from crate_digger.db.sets import ScrapedSet, SetTrack
from crate_digger.discovery.fetch import Source

LINE_PREFIX_RE = re.compile(r"^\s*(?:\[?\d{1,2}(?::\d{2}){1,2}\]?|\d{1,3}[.)]|[-*•])\s*")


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
