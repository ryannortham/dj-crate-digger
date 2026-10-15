from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field

from crate_digger.db.people import PeopleRepository
from crate_digger.db.tracks import TrackRepository
from crate_digger.text.normalise import (
    is_unknown_track,
    safe_split_artists,
    selector_from_tracklist_title,
)
from crate_digger.text.timeutil import now

DJ_SPLIT_RE = re.compile(r"\s+(?:b2b|b3b|vs\.?|x)\s+|\s*&\s*|\s*,\s*", re.I)
TRAILING_DATE_RE = re.compile(r"\s*\d{4}-\d{2}-\d{2}\s*$")


@dataclass
class SetTrack:
    artist: str
    title: str
    cue: str = ""
    plays: int | None = None


@dataclass
class ScrapedSet:
    source: str
    url: str
    title: str
    tracks: list[SetTrack]
    recorded_at: str | None = None
    genres: list[str] = field(default_factory=list)
    djs: list[str] = field(default_factory=list)


def djs_from_title(title: str, duos: Sequence[str] = ()) -> list[str]:
    selector = selector_from_tracklist_title(title) or ""
    names = safe_split_artists(selector, DJ_SPLIT_RE, duos)
    return [name.strip() for name in names if name.strip()]


def event_from_title(title: str) -> str | None:
    """Return the venue or event part of 'DJ @ Venue, Event, Country 2026-04-09'."""
    if " @ " not in title:
        return None
    event = TRAILING_DATE_RE.sub("", title.split(" @ ", maxsplit=1)[1]).strip(" ,")
    return event or None


class SetRepository:
    def __init__(self, people: PeopleRepository, tracks: TrackRepository):
        self.people = people
        self.tracks = tracks

    def save(self, conn: sqlite3.Connection, scraped: ScrapedSet) -> int:
        """Store a set with every identifiable track, replacing any earlier copy of it."""
        row = conn.execute("SELECT id FROM sets WHERE url = ?", (scraped.url,)).fetchone()
        values = (
            scraped.source,
            scraped.title,
            event_from_title(scraped.title),
            scraped.recorded_at,
            json.dumps(scraped.genres),
            now(),
        )
        if row:
            set_id = int(row["id"])
            conn.execute(
                """
                UPDATE sets SET source = ?, title = ?, event = ?, recorded_at = ?, genres = ?,
                fetched_at = ? WHERE id = ?
                """,
                (*values, set_id),
            )
            conn.execute("DELETE FROM set_tracks WHERE set_id = ?", (set_id,))
            conn.execute("DELETE FROM set_djs WHERE set_id = ?", (set_id,))
        else:
            cursor = conn.execute(
                """
                INSERT INTO sets (source, title, event, recorded_at, genres, fetched_at, url)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (*values, scraped.url),
            )
            set_id = int(cursor.lastrowid or 0)
        for name in scraped.djs or djs_from_title(scraped.title, self.tracks.duos):
            person_id = self.people.get_or_create(conn, name)
            if person_id is not None:
                conn.execute(
                    "INSERT OR IGNORE INTO set_djs (set_id, person_id) VALUES (?, ?)",
                    (set_id, person_id),
                )
        position = 0
        for track in scraped.tracks:
            if is_unknown_track(track.title):
                continue
            position += 1
            track_id = self.tracks.upsert(conn, track.artist, track.title, plays=track.plays)
            conn.execute(
                "INSERT INTO set_tracks (set_id, position, track_id, cue) VALUES (?, ?, ?, ?)",
                (set_id, position, track_id, track.cue or None),
            )
        return set_id

    def known_urls(self, conn: sqlite3.Connection, source: str) -> set[str]:
        rows = conn.execute("SELECT url FROM sets WHERE source = ?", (source,)).fetchall()
        return {row["url"] for row in rows}

    def recent(self, conn: sqlite3.Connection, limit: int = 20) -> list[dict]:
        """Stored sets, most recently fetched first, with track and owned counts."""
        rows = conn.execute(
            """
            SELECT s.id, s.title, s.source, s.url, s.recorded_at, s.fetched_at,
                   COUNT(st.track_id) AS tracks, COALESCE(SUM(t.owned), 0) AS owned
            FROM sets s
            LEFT JOIN set_tracks st ON st.set_id = s.id
            LEFT JOIN tracks t ON t.id = st.track_id
            GROUP BY s.id ORDER BY s.fetched_at DESC, s.id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]

    def tracks_in_set(self, conn: sqlite3.Connection, set_id: int) -> list[dict]:
        rows = conn.execute(
            """
            SELECT st.position, st.cue, t.id, t.artist, t.title, t.owned FROM set_tracks st
            JOIN tracks t ON t.id = st.track_id WHERE st.set_id = ? ORDER BY st.position
            """,
            (set_id,),
        ).fetchall()
        return [dict(row) for row in rows]
