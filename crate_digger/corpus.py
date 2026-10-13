"""In-memory view of tracks, sets and preferences used to compute features and facts."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import UTC, date, datetime

from crate_digger.db.settings import TasteSettings

CODE_FEATURES = ("popularity", "djs", "cooccurrence", "collection_artist")
ISO_DATE_RE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")


def set_date(recorded_at: str | None, title: str) -> date | None:
    """The set's recording date, falling back to the date at the end of 1001tracklists titles."""
    for text in (recorded_at or "", title):
        if match := ISO_DATE_RE.search(text):
            try:
                return date(*map(int, match.groups()))
            except ValueError:
                continue
    return None


class Corpus:
    def __init__(
        self, conn: sqlite3.Connection, settings: TasteSettings, today: date | None = None
    ):
        self.settings = settings
        self.today = today or datetime.now(UTC).date()
        self.tracks = {
            row["id"]: dict(row)
            for row in conn.execute(
                "SELECT id, artist, title, owned, genre, bpm, musical_key, year, date_added, "
                "tidal_url FROM tracks"
            )
        }
        self.people = {
            row["id"]: row["name"] for row in conn.execute("SELECT id, name FROM people")
        }
        self.sets = {
            row["id"]: {
                "title": row["title"],
                "event": row["event"],
                "genres": json.loads(row["genres"]),
                "complete": bool(row["complete"]),
                "date": set_date(row["recorded_at"], row["title"]),
            }
            for row in conn.execute(
                "SELECT id, title, event, genres, complete, recorded_at FROM sets"
            )
        }
        self.set_djs: dict[int, list[int]] = defaultdict(list)
        for row in conn.execute("SELECT set_id, person_id FROM set_djs"):
            self.set_djs[row["set_id"]].append(row["person_id"])
        self.track_sets: dict[int, list[int]] = defaultdict(list)
        self.set_tracks: dict[int, list[int]] = defaultdict(list)
        for row in conn.execute("SELECT DISTINCT set_id, track_id FROM set_tracks"):
            self.track_sets[row["track_id"]].append(row["set_id"])
            self.set_tracks[row["set_id"]].append(row["track_id"])
        self.credits: dict[int, list[tuple[int, str]]] = defaultdict(list)
        self.owned_by_person: Counter[int] = Counter()
        for row in conn.execute("SELECT track_id, person_id, role FROM track_credits"):
            self.credits[row["track_id"]].append((row["person_id"], row["role"]))
            if self.tracks.get(row["track_id"], {}).get("owned"):
                self.owned_by_person[row["person_id"]] += 1
        self.prefs: dict[str, dict[int, str]] = {"producer": {}, "dj": {}}
        for row in conn.execute("SELECT person_id, role, preference FROM person_prefs"):
            self.prefs[row["role"]][row["person_id"]] = row["preference"]
        self.reviews: dict[int, str] = {}
        self.review_sources: dict[int, str] = {}
        for row in conn.execute("SELECT track_id, verdict, source FROM reviews"):
            self.reviews[row["track_id"]] = row["verdict"]
            self.review_sources[row["track_id"]] = row["source"]

    def candidates(self) -> list[int]:
        """Unowned, unreviewed tracks seen in at least one counted set, in id order."""
        return sorted(
            track_id
            for track_id, track in self.tracks.items()
            if not track["owned"] and track_id not in self.reviews and self.counted_sets(track_id)
        )

    def counted_sets(self, track_id: int) -> list[int]:
        """Sets that count as evidence: all except those played only by blocked DJs."""
        return [
            set_id
            for set_id in self.track_sets.get(track_id, [])
            if not (djs := self.set_djs.get(set_id))
            or any(self.prefs["dj"].get(dj) != "block" for dj in djs)
        ]

    def dj(self, track_id: int) -> tuple[float, list[dict]]:
        """Return (score adjustment, matched preferences) for DJs who played the track."""
        adjustments = self.settings.dj_adjustments
        played_by = dict.fromkeys(
            dj for set_id in self.counted_sets(track_id) for dj in self.set_djs.get(set_id, [])
        )
        matches = [
            {"name": self.people[dj], "preference": preference}
            for dj in played_by
            if (preference := self.prefs["dj"].get(dj)) and preference != "block"
        ]
        return sum(adjustments.get(m["preference"], 0.0) for m in matches), matches

    def producer(self, track_id: int) -> tuple[bool, float, list[dict]]:
        """Return (blocked, score adjustment, matched preferences) for credited producers."""
        adjustments = self.settings.producer_adjustments
        matches = []
        for person_id in dict.fromkeys(person for person, _ in self.credits.get(track_id, [])):
            preference = self.prefs["producer"].get(person_id)
            if preference:
                matches.append({"name": self.people[person_id], "preference": preference})
        blocked = any(match["preference"] == "block" for match in matches)
        adjustment = sum(adjustments.get(match["preference"], 0.0) for match in matches)
        return blocked, adjustment, matches

    def last_played(self, track_id: int) -> date | None:
        dates = [d for s in self.counted_sets(track_id) if (d := self.sets[s]["date"])]
        return max(dates, default=None)

    def days_since_played(self, track_id: int) -> int | None:
        last = self.last_played(track_id)
        return None if last is None else max((self.today - last).days, 0)

    def co_played(self, track_id: int) -> Counter[int] | None:
        """Owned tracks played in the same sets, or None when no set is complete."""
        complete = [s for s in self.counted_sets(track_id) if self.sets[s]["complete"]]
        if not complete:
            return None
        return Counter(
            other
            for set_id in complete
            for other in self.set_tracks[set_id]
            if other != track_id and self.tracks[other]["owned"]
        )

    def features(self, track_id: int) -> dict[str, float | None]:
        set_ids = self.counted_sets(track_id)
        # A b2b or radio set with several credited DJs is one line-up, not several DJs.
        line_ups = {frozenset(self.set_djs.get(set_id, [])) or set_id for set_id in set_ids}
        co_played = self.co_played(track_id)
        own = 1 if self.tracks[track_id]["owned"] else 0
        people = dict.fromkeys(person for person, _ in self.credits.get(track_id, []))
        collection = sum(max(self.owned_by_person[person] - own, 0) for person in people)
        return {
            "popularity": math.log1p(len(set_ids)),
            "djs": math.log1p(len(line_ups)),
            "cooccurrence": None if co_played is None else math.log1p(len(co_played)),
            "collection_artist": math.log1p(collection),
        }

    def facts(self, track_id: int, limit: int = 10) -> dict:
        """Verifiable facts about where a track was played, for cards and explanations."""
        set_ids = self.counted_sets(track_id)
        dj_counts = Counter(
            self.people[dj] for set_id in set_ids for dj in self.set_djs.get(set_id, [])
        )
        events = Counter(self.sets[s]["event"] for s in set_ids if self.sets[s]["event"])
        genres = Counter(genre for s in set_ids for genre in self.sets[s]["genres"])
        co_played = self.co_played(track_id)
        track = self.tracks[track_id]
        credits = [
            {"name": self.people[person], "role": role}
            for person, role in self.credits.get(track_id, [])
        ]
        return {
            "track_id": track_id,
            "artist": track["artist"],
            "title": track["title"],
            "credits": credits,
            "sets": len(set_ids),
            "last_played": (last := self.last_played(track_id)) and last.isoformat(),
            "djs": [name for name, _ in _ranked(dj_counts)[:limit]],
            "dj_count": len(dj_counts),
            "events": [name for name, _ in _ranked(events)[:limit]],
            "genres": [name for name, _ in _ranked(genres)[:5]],
            "co_played_owned": None
            if co_played is None
            else [
                f"{self.tracks[other]['artist']} - {self.tracks[other]['title']}"
                for other, _ in sorted(co_played.items(), key=lambda item: (-item[1], item[0]))[
                    :limit
                ]
            ],
            "metadata": {
                key: track[key]
                for key in ("genre", "bpm", "musical_key", "year")
                if track[key] not in (None, "")
            },
            "tidal_url": track["tidal_url"],
        }


def _ranked(counter: Counter) -> list[tuple[str, int]]:
    return sorted(counter.items(), key=lambda item: (-item[1], str(item[0]).casefold()))
