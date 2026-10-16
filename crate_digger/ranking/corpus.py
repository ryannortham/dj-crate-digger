"""In-memory view of tracks, sets and preferences used to compute features and facts."""

from __future__ import annotations

import json
import math
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime

from crate_digger.db.links import LinkRepository
from crate_digger.db.settings import TasteSettings
from crate_digger.db.signals import SignalRepository
from crate_digger.discovery.source import Signal
from crate_digger.text.set_titles import first_date

# Features computed from stored facts; each source's signals add one feature each before these.
CODE_FEATURES = ("djs", "cooccurrence", "collection_artist", "charts")


def tracklist_date(recorded_at: str | None) -> date | None:
    """The date a set was played or a chart published, as its source recorded it."""
    found = first_date(recorded_at)
    return date.fromisoformat(found) if found else None


class Corpus:
    def __init__(
        self,
        conn: sqlite3.Connection,
        settings: TasteSettings,
        today: date | None = None,
        signals: Sequence[Signal] = (),
        providers: dict[str, str] | None = None,
    ):
        """providers maps each enabled provider's name to its label, in config order."""
        self.settings = settings
        self.providers = dict(providers or {})
        self.link_urls = LinkRepository().matched(conn)
        self.signals = tuple(signals)
        self.feature_names = (*(signal.feature for signal in self.signals), *CODE_FEATURES)
        self.signal_values = SignalRepository().all(conn)
        self.today = today or datetime.now(UTC).date()
        self.tracks = {
            row["id"]: dict(row)
            for row in conn.execute(
                "SELECT id, artist, title, owned, genre, bpm, musical_key, year, date_added "
                "FROM tracks"
            )
        }
        self.people = {
            row["id"]: row["name"] for row in conn.execute("SELECT id, name FROM people")
        }
        self.tracklists = {
            row["id"]: {
                "kind": row["kind"],
                "title": row["title"],
                "event": row["event"],
                "url": row["url"],
                "source": row["source"],
                "recorded_at": row["recorded_at"],
                "genres": json.loads(row["genres"]),
                "date": tracklist_date(row["recorded_at"]),
            }
            for row in conn.execute(
                "SELECT id, kind, title, event, genres, recorded_at, url, source FROM tracklists"
            )
        }
        self.curators: dict[int, list[int]] = defaultdict(list)
        for row in conn.execute("SELECT tracklist_id, person_id FROM tracklist_curators"):
            self.curators[row["tracklist_id"]].append(row["person_id"])
        self.track_lists: dict[int, list[int]] = defaultdict(list)
        self.list_tracks: dict[int, list[int]] = defaultdict(list)
        for row in conn.execute("SELECT DISTINCT tracklist_id, track_id FROM tracklist_tracks"):
            self.track_lists[row["track_id"]].append(row["tracklist_id"])
            self.list_tracks[row["tracklist_id"]].append(row["track_id"])
        self.credits: dict[int, list[tuple[int, str]]] = defaultdict(list)
        self.owned_by_person: Counter[int] = Counter()
        for row in conn.execute("SELECT track_id, person_id, role FROM track_credits"):
            self.credits[row["track_id"]].append((row["person_id"], row["role"]))
            if self.tracks.get(row["track_id"], {}).get("owned"):
                self.owned_by_person[row["person_id"]] += 1
        self.prefs: dict[str, dict[int, str]] = {"producer": {}, "dj": {}}
        for row in conn.execute("SELECT person_id, role, preference FROM person_prefs"):
            self.prefs[row["role"]][row["person_id"]] = row["preference"]
        self.reviews: dict[int, str] = dict(
            conn.execute("SELECT track_id, verdict FROM reviews").fetchall()
        )

    def candidates(self) -> list[int]:
        """Unowned, unreviewed tracks seen in at least one counted tracklist, in id order."""
        return sorted(
            track_id
            for track_id, track in self.tracks.items()
            if not track["owned"] and track_id not in self.reviews and self.counted(track_id)
        )

    def counted(self, track_id: int) -> list[int]:
        """Tracklists that count as evidence: all except those curated only by blocked DJs."""
        return [
            tracklist_id
            for tracklist_id in self.track_lists.get(track_id, [])
            if not (djs := self.curators.get(tracklist_id))
            or any(self.prefs["dj"].get(dj) != "block" for dj in djs)
        ]

    def counted_sets(self, track_id: int) -> list[int]:
        """Counted DJ sets; every DJ fact (DJs, events, line-ups, co-plays) comes from these."""
        return [t for t in self.counted(track_id) if self.tracklists[t]["kind"] == "set"]

    def counted_charts(self, track_id: int) -> list[int]:
        """Counted charts and playlists."""
        return [t for t in self.counted(track_id) if self.tracklists[t]["kind"] != "set"]

    def appearance(self, tracklist_id: int) -> dict:
        tracklist = self.tracklists[tracklist_id]
        curators = self.curators.get(tracklist_id, [])
        return {
            "tracklist_id": tracklist_id,
            **{
                key: tracklist[key]
                for key in ("title", "kind", "event", "recorded_at", "url", "source")
            },
            "curators": [self.people[person] for person in curators],
            "counted": not curators or any(self.prefs["dj"].get(p) != "block" for p in curators),
        }

    def appearances(self, track_id: int) -> list[dict]:
        return [
            self.appearance(t)
            for t in sorted(
                self.track_lists.get(track_id, []),
                key=lambda t: (self.tracklists[t]["date"] or date.min, t),
                reverse=True,
            )
        ]

    def dj(self, track_id: int) -> tuple[float, list[dict]]:
        """Return (score adjustment, matched preferences) for DJs who played the track."""
        adjustments = self.settings.dj_adjustments
        played_by = dict.fromkeys(
            dj for set_id in self.counted_sets(track_id) for dj in self.curators.get(set_id, [])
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

    def last_seen(self, track_id: int) -> date | None:
        """The latest date a counted set played the track or a chart or playlist listed it."""
        dates = [d for t in self.counted(track_id) if (d := self.tracklists[t]["date"])]
        return max(dates, default=None)

    def days_since_seen(self, track_id: int) -> int | None:
        last = self.last_seen(track_id)
        return None if last is None else max((self.today - last).days, 0)

    def co_played(self, track_id: int) -> Counter[int]:
        """Owned tracks played in the same sets."""
        return Counter(
            other
            for set_id in self.counted_sets(track_id)
            for other in self.list_tracks[set_id]
            if other != track_id and self.tracks[other]["owned"]
        )

    def signal(self, track_id: int, signal: Signal) -> float | None:
        return self.signal_values.get(track_id, {}).get((signal.source, signal.name))

    def links(self, track_id: int) -> list[dict]:
        """Matched links to enabled providers; disabled providers' links stay stored, unshown."""
        urls = self.link_urls.get(track_id, {})
        return [
            {"provider": name, "label": label, "url": urls[name]}
            for name, label in self.providers.items()
            if urls.get(name)
        ]

    def features(self, track_id: int) -> dict[str, float | None]:
        set_ids = self.counted_sets(track_id)
        # A b2b or radio set with several credited DJs is one line-up, not several DJs.
        line_ups = {frozenset(self.curators.get(set_id, [])) or set_id for set_id in set_ids}
        co_played = self.co_played(track_id)
        own = 1 if self.tracks[track_id]["owned"] else 0
        people = dict.fromkeys(person for person, _ in self.credits.get(track_id, []))
        collection = sum(max(self.owned_by_person[person] - own, 0) for person in people)
        features: dict[str, float | None] = {
            # Sources' own signals (such as global plays), not our fetched sets, which mostly
            # reflect whom we searched.
            signal.feature: None
            if (value := self.signal(track_id, signal)) is None
            else math.log1p(value)
            for signal in self.signals
        }
        return features | {
            "djs": math.log1p(len(line_ups)),
            "cooccurrence": math.log1p(len(co_played)),
            "collection_artist": math.log1p(collection),
            "charts": math.log1p(len(self.counted_charts(track_id))),
        }

    def facts(self, track_id: int, limit: int = 10) -> dict:
        """Verifiable facts about where a track was played, for cards and explanations."""
        set_ids = self.counted_sets(track_id)
        dj_counts = Counter(
            self.people[dj] for set_id in set_ids for dj in self.curators.get(set_id, [])
        )
        events = Counter(
            self.tracklists[s]["event"] for s in set_ids if self.tracklists[s]["event"]
        )
        genres = Counter(genre for s in set_ids for genre in self.tracklists[s]["genres"])
        charts = sorted(
            self.counted_charts(track_id),
            key=lambda t: (self.tracklists[t]["date"] or date.min, t),
            reverse=True,
        )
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
            "signals": [
                {
                    "source": signal.source,
                    "name": signal.name,
                    "label": signal.fact_label,
                    "value": self.signal(track_id, signal),
                }
                for signal in self.signals
            ],
            "charts": [self.tracklists[t]["title"] for t in charts[:limit]],
            "chart_count": len(charts),
            "last_seen": (last := self.last_seen(track_id)) and last.isoformat(),
            "djs": [name for name, _ in _ranked(dj_counts)[:limit]],
            "dj_count": len(dj_counts),
            "events": [name for name, _ in _ranked(events)[:limit]],
            "genres": [name for name, _ in _ranked(genres)[:5]],
            "co_played_owned": [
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
            "links": self.links(track_id),
        }


def _ranked(counter: Counter) -> list[tuple[str, int]]:
    return sorted(counter.items(), key=lambda item: (-item[1], str(item[0]).casefold()))
