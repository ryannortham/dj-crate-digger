from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from crate_digger.db.people import PeopleRepository
from crate_digger.text.normalise import canonical_key, extract_title_credits, safe_split_artists
from crate_digger.text.timeutil import now

METADATA = (
    "genre",
    "bpm",
    "musical_key",
    "year",
    "date_added",
    "play_count",
    "rating",
    "location",
    "plays",
)


def parse_credits(artist: str, title: str, duos: Sequence[str] = ()) -> list[tuple[str, str]]:
    """Return (name, role) pairs from the artist field and remix-style title credits."""
    split = lambda text: safe_split_artists(text, duos=duos)  # noqa: E731
    credits = [(name.strip(), "artist") for name in split(artist) if name.strip()]
    for name, kind in extract_title_credits(title):
        credits.extend((part.strip(), kind) for part in split(name) if part.strip())
    return list(dict.fromkeys(credits))


class TrackRepository:
    def __init__(self, people: PeopleRepository, duos: Sequence[str] = ()):
        self.people = people
        self.duos = tuple(duos)

    def key(self, artist: str, title: str) -> str:
        return canonical_key(artist, title, duos=self.duos)[2]

    def find(self, conn: sqlite3.Connection, artist: str, title: str) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT * FROM tracks WHERE canonical_key = ?", (self.key(artist, title),)
        ).fetchone()

    def get(self, conn: sqlite3.Connection, track_id: int) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()

    def upsert(
        self,
        conn: sqlite3.Connection,
        artist: str,
        title: str,
        *,
        owned: bool | None = None,
        **metadata: object,
    ) -> int:
        """Insert or update a track by canonical key; None metadata values are left unchanged."""
        unknown = set(metadata) - set(METADATA)
        if unknown:
            raise ValueError(f"unknown track fields: {sorted(unknown)}")
        values = {name: value for name, value in metadata.items() if value is not None}
        if owned is not None:
            values["owned"] = int(owned)
        timestamp = now()
        existing = self.find(conn, artist, title)
        if existing:
            if values:
                assignments = ", ".join(f"{name} = ?" for name in values)
                conn.execute(
                    f"UPDATE tracks SET {assignments}, updated_at = ? WHERE id = ?",
                    (*values.values(), timestamp, existing["id"]),
                )
            return int(existing["id"])
        columns = ["artist", "title", "canonical_key", "created_at", "updated_at", *values]
        cursor = conn.execute(
            f"INSERT INTO tracks ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
            (artist, title, self.key(artist, title), timestamp, timestamp, *values.values()),
        )
        track_id = int(cursor.lastrowid or 0)
        for name, role in parse_credits(artist, title, self.duos):
            person_id = self.people.get_or_create(conn, name)
            if person_id is not None:
                conn.execute(
                    "INSERT OR IGNORE INTO track_credits (track_id, person_id, role) VALUES (?, ?, ?)",
                    (track_id, person_id, role),
                )
        return track_id

    def credits(self, conn: sqlite3.Connection, track_id: int) -> list[dict]:
        rows = conn.execute(
            """
            SELECT p.id AS person_id, p.name, tc.role FROM track_credits tc
            JOIN people p ON p.id = tc.person_id WHERE tc.track_id = ?
            ORDER BY tc.role = 'artist' DESC, p.name
            """,
            (track_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def set_tidal(
        self, conn: sqlite3.Connection, track_id: int, tidal_id: str | None, url: str | None
    ) -> None:
        conn.execute(
            "UPDATE tracks SET tidal_id = ?, tidal_url = ?, tidal_checked_at = ? WHERE id = ?",
            (tidal_id, url, now(), track_id),
        )
