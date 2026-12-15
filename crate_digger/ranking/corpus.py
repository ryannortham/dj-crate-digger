"""In-memory view of tracks, sets and preferences used to compute features and facts."""

from __future__ import annotations

import json
import math
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any, cast

from crate_digger.db.identity import TrackIdentity
from crate_digger.db.people import ROLES
from crate_digger.db.settings import TasteSettings
from crate_digger.db.signals import SignalRepository
from crate_digger.db.source_identity import TracklistIdentity
from crate_digger.discovery.source import Signal
from crate_digger.text.recordings import recording_title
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
        self.signals = tuple(signals)
        self.feature_names: tuple[str, ...] = (
            *(signal.feature for signal in self.signals),
            *CODE_FEATURES,
        )
        self.signal_values = SignalRepository().all(conn)
        self.today = today or datetime.now(UTC).date()
        self.tracks = {row["id"]: dict(row) for row in conn.execute("SELECT * FROM tracks")}
        self.identity = TrackIdentity(self.tracks)
        self.collection_matches = {
            t: o for t, o in self.identity.owned.items() if not self.tracks[t]["owned"]
        }
        self.people = {
            row["id"]: row["name"] for row in conn.execute("SELECT id, name FROM people")
        }
        self.people_by_name = {name: pid for pid, name in self.people.items()}
        self.load_presentation(conn)
        self.tracklists: dict[int, dict[str, Any]] = {
            row["id"]: {
                "kind": row["kind"],
                "title": row["title"],
                "event": row["event"],
                "url": row["url"],
                "source": row["source"],
                "feed": row["feed"],
                "recorded_at": row["recorded_at"],
                "genres": json.loads(row["genres"]),
                "date": tracklist_date(row["recorded_at"]),
            }
            for row in conn.execute(
                "SELECT id, kind, title, event, genres, recorded_at, url, source, feed FROM tracklists"
            )
        }
        self.source_identity = TracklistIdentity(
            [dict(id=t, **v) for t, v in self.tracklists.items()]
        )
        self.curators: dict[int, list[int]] = defaultdict(list)
        for row in conn.execute("SELECT tracklist_id, person_id FROM tracklist_curators"):
            self.curators[row["tracklist_id"]].append(row["person_id"])
        self.track_lists: dict[int, list[int]] = defaultdict(list)
        self.list_tracks: dict[int, list[int]] = defaultdict(list)
        for row in conn.execute("SELECT DISTINCT tracklist_id, track_id FROM tracklist_tracks"):
            self.track_lists[row["track_id"]].append(row["tracklist_id"])
            self.list_tracks[row["tracklist_id"]].append(row["track_id"])
        # Union appearances across aliases, once per logical recording and source page.
        source_rep = self.source_identity.representative
        curator_sets = defaultdict(set)
        for t, people in self.curators.items():
            curator_sets[source_rep[t]].update(people)
        self.curators = defaultdict(list, {t: sorted(people) for t, people in curator_sets.items()})
        appearances = defaultdict(set)
        for t, lists in self.track_lists.items():
            appearances[self.identity.representative[t]].update(source_rep[s] for s in lists)
        self.track_lists = defaultdict(
            list, {t: sorted(appearances[self.identity.representative[t]]) for t in self.tracks}
        )
        self.list_tracks = defaultdict(list)
        for t, lists in appearances.items():
            for list_id in sorted(lists):
                self.list_tracks[list_id].append(t)
        self.owned_in_set = {
            sid: [t for t in tids if self.owned(t)] for sid, tids in self.list_tracks.items()
        }
        credits = defaultdict(dict)
        for row in conn.execute(
            "SELECT track_id, person_id, role FROM track_credits UNION ALL "
            "SELECT cc.track_id, cc.person_id, cc.role FROM collection_credits cc "
            "JOIN owned_copies oc ON oc.track_id=cc.track_id AND oc.collection=cc.collection"
        ):
            credits[self.identity.representative[row["track_id"]]].setdefault(
                (row["person_id"], row["role"]), None
            )
        self.credits = {t: list(credits[self.identity.representative[t]]) for t in self.tracks}
        self.owned_by_person: Counter[int] = Counter()
        for representative in self.identity.groups:
            if representative in self.identity.owned:
                self.owned_by_person.update({p for p, _ in self.credits[representative]})
        # Latest observed signal wins across aliases; do not sum global play counts.
        merged_signals = defaultdict(dict)
        for row in conn.execute("SELECT * FROM track_signals ORDER BY observed_at, track_id"):
            merged_signals[self.identity.representative[row["track_id"]]][
                (row["source"], row["name"])
            ] = int(row["value"]) if float(row["value"]).is_integer() else row["value"]
        self.signal_values = {
            t: merged_signals[self.identity.representative[t]] for t in self.tracks
        }
        self.prefs: dict[str, dict[int, str]] = {role: {} for role in ROLES}
        self.pref_scopes = {}
        for row in conn.execute("SELECT person_id, role, preference, scope FROM person_prefs"):
            self.prefs[row["role"]][row["person_id"]] = row["preference"]
            self.pref_scopes[(row["person_id"], row["role"])] = row["scope"]
        self._counted_lists = {
            sid
            for sid in self.tracklists
            if not (djs := self.curators.get(sid))
            or any(self.prefs["dj"].get(dj) != "block" for dj in djs)
        }
        self._counted_sets = {
            sid for sid in self._counted_lists if self.tracklists[sid]["kind"] == "set"
        }
        self._counted_charts = self._counted_lists - self._counted_sets
        self.load_reviews(conn)

    def load_reviews(self, conn):
        review_rows = list(conn.execute("SELECT track_id, verdict FROM reviews"))
        self.review_labels, self.review_conflicts = self.identity.reviews(review_rows)
        self.reviewed_ids = {
            member for row in review_rows for member in self.identity.members(row["track_id"])
        }
        self.reviews = {
            t: self.review_labels[self.identity.representative[t]]
            for t in self.tracks
            if self.identity.representative[t] in self.review_labels
        }

    def owned(self, track_id: int) -> bool:
        return track_id in self.identity.owned

    def date_added(self, track_id: int) -> str | None:
        """Read the collection date from the owned copy of this recording."""
        owned_id = self.identity.owned.get(track_id)
        return self.tracks[owned_id]["date_added"] if owned_id is not None else None

    def candidates(self, track_ids=None) -> list[int]:
        """Unowned, unreviewed tracks seen in at least one counted tracklist, in id order."""
        source = (
            self.tracks if track_ids is None else (tid for tid in track_ids if tid in self.tracks)
        )
        return sorted(
            track_id
            for track_id in source
            if track_id == self.identity.representative[track_id]
            and not self.owned(track_id)
            and track_id not in self.reviewed_ids
            and self.counted(track_id)
        )

    def counted(self, track_id: int) -> list[int]:
        """Tracklists that count as evidence: all except those curated only by blocked DJs."""
        return [sid for sid in self.track_lists.get(track_id, ()) if sid in self._counted_lists]

    def counted_sets(self, track_id: int) -> list[int]:
        """Counted DJ sets; every DJ fact comes from these."""
        return [sid for sid in self.track_lists.get(track_id, ()) if sid in self._counted_sets]

    def counted_charts(self, track_id: int) -> list[int]:
        """Counted charts and playlists."""
        return [sid for sid in self.track_lists.get(track_id, ()) if sid in self._counted_charts]

    def person(self, person_id: int) -> dict:
        return {
            "person_id": person_id,
            "name": self.people[person_id],
            "artwork": self.person_images.get(person_id, []),
        }

    def appearance(self, tracklist_id: int) -> dict:
        tracklist = self.tracklists[tracklist_id]
        representative = self.source_identity.representative[tracklist_id]
        curators = self.curators.get(representative, [])
        return {
            "tracklist_id": tracklist_id,
            "equivalent_ids": self.source_identity.groups[representative],
            "source_urls": [
                self.tracklists[t]["url"] for t in self.source_identity.groups[representative]
            ],
            **{
                key: tracklist[key]
                for key in ("title", "kind", "event", "recorded_at", "url", "source", "feed")
            },
            "curators": [self.people[person] for person in curators],
            "curator_people": [self.person(person) for person in curators],
            "counted": representative in self._counted_lists,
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

    def production_roles(self, track_id: int) -> dict[str, set[int]]:
        credits = self.credits.get(track_id, [])
        versions = {p for p, role in credits if role != "artist"}
        return {
            "producer": {p for p, role in credits if role == "artist"}
            if not versions and not recording_title(self.tracks[track_id]["title"])[1]
            else set(),
            "remixer": versions,
        }

    def production_preference(self, track_id: int, role: str) -> tuple[bool, float, list[dict]]:
        people = self.production_roles(track_id)[role]
        all_people = {p for p, _ in self.credits.get(track_id, [])}
        adjustments = getattr(self.settings, f"{role}_adjustments")
        matches = []
        for person in sorted(all_people):
            scope = self.pref_scopes.get((person, role))
            if person not in people and scope != "all_credits":
                continue
            preference = self.prefs[role].get(person)
            if preference:
                matches.append(
                    {
                        "name": self.people[person],
                        "preference": preference,
                        "role": role,
                        "scope": scope,
                    }
                )
        return (
            any(m["preference"] == "block" for m in matches),
            sum(adjustments.get(m["preference"], 0.0) for m in matches),
            matches,
        )

    def producer(self, track_id: int) -> tuple[bool, float, list[dict]]:
        """Combined production/remix gate, retained for discovery eligibility callers."""
        parts = [self.production_preference(track_id, role) for role in ("producer", "remixer")]
        return (
            any(p[0] for p in parts),
            sum(p[1] for p in parts),
            [m for p in parts for m in p[2]],
        )

    def last_seen(self, track_id: int) -> date | None:
        """The latest date a counted set played the track or a chart or playlist listed it."""
        dates = [d for t in self.counted(track_id) if (d := self.tracklists[t]["date"])]
        return max(dates, default=None)

    def co_played(self, track_id: int) -> Counter[int]:
        """Owned tracks played in the same sets."""
        return Counter(
            other
            for set_id in self.counted_sets(track_id)
            for other in self.owned_in_set.get(set_id, ())
            if other != self.identity.representative[track_id]
        )

    def signal(self, track_id: int, signal: Signal) -> float | None:
        return self.signal_values.get(track_id, {}).get((signal.source, signal.name))

    def related_tracks(self, track_id: int, limit: int = 10) -> list[dict]:
        """Cached song-card metadata for owned recordings played in the same sets."""
        return [
            {
                "track_id": other,
                "artist": self.tracks[other]["artist"],
                "title": self.tracks[other]["title"],
                "owned": True,
                "links": self.links(other),
            }
            for other, _ in sorted(
                self.co_played(track_id).items(), key=lambda item: (-item[1], item[0])
            )[:limit]
        ]

    def links(self, track_id: int) -> list[dict]:
        """Matched links to enabled providers; disabled providers' links stay stored, unshown."""
        urls = {}
        for provider in self.providers:
            options = {
                self.link_urls.get(t, {}).get(provider) for t in self.identity.members(track_id)
            } - {None}
            if len(options) == 1:
                urls[provider] = options.pop()
        result: list[dict[str, Any]] = [
            {
                "provider": name,
                "label": label,
                "url": urls[name],
                "evidence": next(
                    (
                        evidence
                        for t in self.identity.members(track_id)
                        if self.link_urls.get(t, {}).get(name) == urls[name]
                        and (raw := self.link_evidence.get((t, name)))
                        and (evidence := json.loads(raw))
                    ),
                    None,
                ),
            }
            for name, label in self.providers.items()
            if urls.get(name)
        ]
        for link in result:
            candidate = (link["evidence"] or {}).get("candidate", {})
            link["artwork_url"] = candidate.get("artwork_url")
            link["embed_url"] = candidate.get("embed_url")
            link["fallback_artwork"] = [
                image
                for member in self.identity.members(track_id)
                for image in self.supplementary_covers.get(member, [])
            ]
            link["playback_mode"] = self.playback_modes.get(link["provider"])
        return result

    def features(self, track_id: int) -> dict[str, float | None]:
        set_ids = self.counted_sets(track_id)
        # A b2b or radio set with several credited DJs is one line-up, not several DJs.
        line_ups = {frozenset(self.curators.get(set_id, [])) or set_id for set_id in set_ids}
        co_played = self.co_played(track_id)
        own = 1 if self.owned(track_id) else 0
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

    def facts(self, track_id: int, limit: int | None = 10, *, card_only: bool = False) -> dict:
        """Verifiable evidence. Only display responses need links, portraits and layout fields."""
        set_ids = self.counted_sets(track_id)
        dj_counts = Counter(
            self.people[dj] for set_id in set_ids for dj in self.curators.get(set_id, [])
        )
        djs = [name for name, _ in _ranked(dj_counts)[:limit]]
        events = Counter(
            self.tracklists[s]["event"] for s in set_ids if self.tracklists[s]["event"]
        )
        charts = sorted(
            self.counted_charts(track_id),
            key=lambda t: (self.tracklists[t]["date"] or date.min, t),
            reverse=True,
        )
        track = self.tracks[track_id]
        credits = self.credits.get(track_id, [])
        co_played = self.co_played(track_id)
        facts = {
            "artist": track["artist"],
            "title": track["title"],
            "sets": len(set_ids),
            "charts": [self.tracklists[t]["title"] for t in charts[:limit]],
            "chart_count": len(charts),
            "djs": djs,
            "dj_count": len(dj_counts),
            "events": [name for name, _ in _ranked(events)[:limit]],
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
        }
        if card_only:
            return facts | {
                "credits": [{"name": self.people[pid], "role": role} for pid, role in credits]
            }
        genres = Counter(genre for s in set_ids for genre in self.tracklists[s]["genres"])
        latest_sets = [
            self.tracklists[t]["event"] or self.tracklists[t]["title"]
            for t in sorted(
                set_ids, key=lambda t: (self.tracklists[t]["date"] or date.min, t), reverse=True
            )[:3]
        ]
        return facts | {
            "track_id": track_id,
            "identity": self.identity.describe(track_id),
            "credits": [self.person(pid) | {"role": role} for pid, role in credits],
            "signals": [
                {
                    "source": signal.source,
                    "name": signal.name,
                    "label": signal.fact_label,
                    "value": self.signal(track_id, signal),
                }
                for signal in self.signals
            ],
            "last_seen": (last := self.last_seen(track_id)) and last.isoformat(),
            "dj_people": [self.person(self.people_by_name[name]) for name in djs],
            "latest_sets": latest_sets,
            "latest_set": latest_sets[0] if latest_sets else None,
            "genres": [name for name, _ in _ranked(genres)[: 5 if limit is not None else None]],
            "links": self.links(track_id),
        }

    def load_presentation(self, conn):
        """Replace display data without rebuilding recording identity or set membership."""
        # Read matched URLs and evidence together. Decode the evidence only for
        # links being displayed, so one portrait change doesn't parse every song.
        self.link_urls: dict[int, dict[str, str]] = {}
        self.link_evidence: dict[tuple[int, str], str] = {}
        self.supplementary_covers = defaultdict(list)
        self.person_images = defaultdict(list)
        self.playback_modes = {}
        if not self.providers:
            return
        for tid, provider, url, evidence in conn.execute(
            "SELECT track_id, provider, url, evidence FROM track_links WHERE external_id IS NOT NULL"
        ):
            if provider in self.providers:
                self.link_urls.setdefault(tid, {})[provider] = url
                if evidence:
                    self.link_evidence[tid, provider] = evidence
        for row in conn.execute("SELECT * FROM track_artwork WHERE url IS NOT NULL"):
            if row["provider"] in self.providers:
                self.supplementary_covers[row["track_id"]].append(
                    {
                        "provider": row["provider"],
                        "label": self.providers[row["provider"]],
                        "url": row["url"],
                        "external_id": row["external_id"],
                    }
                )
        self._load_person_images(conn)

    def _load_person_images(self, conn):
        from crate_digger.integrations import REGISTRY
        from crate_digger.providers.playback import PlaybackSource
        from crate_digger.providers.provider import PersonSearch

        presenters: dict[str, PersonSearch | None] = {}
        self.playback_modes = {
            name: plugin.playback_mode
            for name in self.providers
            if (plugin := REGISTRY.plugins.get(("provider", name)))
            and issubclass(plugin, PlaybackSource)
        }
        crops = {
            r["url"]: json.loads(r["geometry"])
            for r in (
                conn.execute("SELECT url, geometry FROM portrait_crops WHERE geometry IS NOT NULL")
                if conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='portrait_crops'"
                ).fetchone()
                else []
            )
        }
        for pid, provider, url, external_id in conn.execute(
            "SELECT person_id, provider, url, external_id FROM person_artwork "
            "WHERE external_id IS NOT NULL"
        ):
            if provider not in self.providers:
                continue
            if provider not in presenters:
                plugin = REGISTRY.plugins.get(("provider", provider))
                # URL generation is cache-only and does not need a configured session.
                presenters[provider] = (
                    cast(PersonSearch, plugin(plugin.config_model()))
                    if plugin and issubclass(plugin, PersonSearch)
                    else None
                )
            presenter = presenters[provider]
            self.person_images[pid].append(
                {
                    "provider": provider,
                    "url": url,
                    "crop": crops.get(url),
                    "external_id": external_id,
                    "provider_label": self.providers[provider],
                    "profile_url": presenter.person_url(external_id) if presenter else None,
                }
            )
        order = {name: index for index, name in enumerate(self.providers)}
        for images in self.person_images.values():
            images.sort(key=lambda image: order[image["provider"]])


def _ranked(counter: Counter) -> list[tuple[str, int]]:
    return sorted(counter.items(), key=lambda item: (-item[1], str(item[0]).casefold()))
