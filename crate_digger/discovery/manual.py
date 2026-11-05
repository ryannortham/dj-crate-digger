"""Adding one set by hand, from a source URL or a pasted tracklist."""

from __future__ import annotations

import hashlib
import re

from crate_digger.db import Database
from crate_digger.discovery.source import TracklistSource
from crate_digger.models.tracklist import Tracklist, TracklistEntry, TrackRef
from crate_digger.text.set_titles import djs_from_title, event_from_title, first_date

LINE_PREFIX_RE = re.compile(r"^\s*(?:\[?\d{1,2}(?::\d{2}){1,2}\]?|\d{1,3}[.)]|[-*•])\s*")


def parse_pasted_tracklist(text: str) -> list[TrackRef]:
    """Parse 'Artist - Title' lines, ignoring numbering, timestamps and other lines."""
    tracks = []
    for line in text.splitlines():
        line = LINE_PREFIX_RE.sub("", line).strip()
        if " - " not in line:
            continue
        artist, title = (part.strip() for part in line.split(" - ", maxsplit=1))
        if artist and title:
            tracks.append(TrackRef(artist, title))
    return tracks


def add(
    db: Database,
    *,
    url: str | None = None,
    text: str | None = None,
    title: str | None = None,
    source: TracklistSource | None = None,
) -> dict:
    """Store a set from a source URL or a pasted tracklist.

    A title given here replaces the source's, and DJs, event and date are read from it as
    'DJ @ Venue, Event 2026-04-09'.
    """
    if text:
        tracks = parse_pasted_tracklist(text)
        if not tracks:
            raise ValueError("No 'Artist - Title' lines found in the tracklist")
        digest = hashlib.sha256(text.encode()).hexdigest()[:16]
        tracklist = Tracklist(
            source="manual",
            url=url or f"manual:{digest}",
            title="",
            entries=[TracklistEntry(i, track) for i, track in enumerate(tracks, start=1)],
        )
        title = title or "Manual import"
    elif url and source:
        tracklist = source.fetch(url)
    else:
        raise ValueError("Provide a pasted tracklist, or a URL for a supported source")
    if title:
        tracklist.title = title
        tracklist.event = event_from_title(title)
        tracklist.recorded_at = first_date(title) or tracklist.recorded_at
    with db.connect() as conn:
        if title:
            tracklist.curators = djs_from_title(title, db.tracks.preserved(conn))
        tracklist_id = db.tracklists.save(conn, tracklist)
        stored = db.tracklists.tracks_in(conn, tracklist_id)
    return {
        "tracklist_id": tracklist_id,
        "title": tracklist.title,
        "tracks": len(stored),
        "owned": sum(1 for track in stored if track["owned"]),
    }
