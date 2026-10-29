from __future__ import annotations

import re
import sqlite3
from collections.abc import Sequence

from crate_digger.db.people import PeopleRepository
from crate_digger.text.normalise import (
    artist_name_pattern,
    extract_title_credits,
    safe_split_artists,
)
from crate_digger.text.recordings import recording_key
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
)


def parse_credits(artist: str, title: str, duos: Sequence[str] = ()) -> list[tuple[str, str]]:
    """Return (name, role) pairs from the artist field and remix-style title credits."""
    split = lambda text: safe_split_artists(text, duos=duos)  # noqa: E731
    # Known region suffixes are disambiguators; retain unknown short qualifiers as names.
    regions = {
        "us",
        "uk",
        "gb",
        "au",
        "oz",
        "fr",
        "nl",
        "es",
        "it",
        "ita",
        "de",
        "be",
        "br",
        "ca",
        "za",
        "nz",
    }

    def qualifier(match):
        value = match.group(1).strip()
        if value.casefold() in regions:
            return ""
        return ", " + value if len(value) > 3 else match.group(0)

    # Protect complete names before interpreting bracket qualifiers as extra credits.
    protected = {}
    for name in sorted(set(duos), key=len, reverse=True):
        if not name.strip():
            continue

        def protect(match):
            token = f"__NAME{len(protected)}__"
            protected[token] = match.group()
            return token

        artist = re.sub(artist_name_pattern(name), protect, artist, flags=re.I)
    artist = re.sub(r"[\[(]([^\])]+)[\])]", qualifier, artist)
    for token, name in protected.items():
        artist = artist.replace(token, name)
    credits = [(name.strip(), "artist") for name in split(artist) if name.strip()]
    for name, kind in extract_title_credits(title):
        credits.extend((part.strip(), kind) for part in split(name) if part.strip())
    return list(dict.fromkeys(credits))


class TrackRepository:
    def __init__(self, people: PeopleRepository):
        self.people = people

    def preserved(self, conn) -> tuple[str, ...]:
        from crate_digger.db.names import protected_names

        return protected_names(conn)

    def parse(self, conn, artist, title):
        from crate_digger.db.names import resolve

        return list(
            dict.fromkeys(
                (resolve(conn, name), role)
                for name, role in parse_credits(artist, title, self.preserved(conn))
            )
        )

    def key(self, conn: sqlite3.Connection, artist: str, title: str) -> str:
        return recording_key(artist, title, self.preserved(conn))

    def find(self, conn: sqlite3.Connection, artist: str, title: str) -> sqlite3.Row | None:
        key = self.key(conn, artist, title)
        row = conn.execute("SELECT * FROM tracks WHERE canonical_key = ?", (key,)).fetchone()
        if row:
            return row
        # Old keys stay usable before the explicit repair; do not trust their lossy version
        # normalisation. A future input must never merge into a different recording.
        return next(
            (
                r
                for r in conn.execute(
                    "SELECT * FROM tracks WHERE canonical_key NOT LIKE '[%' "
                    "OR artist = ? COLLATE NOCASE ORDER BY id",
                    (artist,),
                )
                if self.key(conn, r["artist"], r["title"]) == key
            ),
            None,
        )

    def get(self, conn: sqlite3.Connection, track_id: int) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()

    def upsert(
        self,
        conn: sqlite3.Connection,
        artist: str,
        title: str,
        *,
        owned: bool | None = None,
        observation_source: str = "input",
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
            self.observe(conn, existing["id"], observation_source, artist, title)
            for name, role in self.parse(conn, artist, title):
                person_id = self.people.get_or_create(conn, name)
                if person_id is not None:
                    conn.execute(
                        "INSERT OR IGNORE INTO track_credits VALUES (?, ?, ?)",
                        (existing["id"], person_id, role),
                    )
            if values:
                assignments = ", ".join(f"{name} = ?" for name in values)
                conn.execute(
                    f"UPDATE tracks SET {assignments}, updated_at = ? WHERE id = ?",  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.
                    (*values.values(), timestamp, existing["id"]),
                )
            return int(existing["id"])
        columns = ["artist", "title", "canonical_key", "created_at", "updated_at", *values]
        cursor = conn.execute(
            f"INSERT INTO tracks ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.
            (artist, title, self.key(conn, artist, title), timestamp, timestamp, *values.values()),
        )
        track_id = int(cursor.lastrowid or 0)
        self.observe(conn, track_id, observation_source, artist, title)
        for name, role in self.parse(conn, artist, title):
            person_id = self.people.get_or_create(conn, name)
            if person_id is not None:
                conn.execute(
                    "INSERT OR IGNORE INTO track_credits (track_id, person_id, role) VALUES (?, ?, ?)",
                    (track_id, person_id, role),
                )
        return track_id

    @staticmethod
    def observe(conn, track_id: int, source: str, artist: str, title: str) -> None:
        conn.execute(
            "INSERT OR IGNORE INTO track_observations (track_id, source, artist, title) "
            "VALUES (?, ?, ?, ?)",
            (track_id, source, artist, title),
        )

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
