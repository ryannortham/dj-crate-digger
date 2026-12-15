"""Factual, paged views of the stored library; never consult the judge."""

from __future__ import annotations

from collections import defaultdict
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from crate_digger.collection.genres import artist_genre_tags
from crate_digger.discovery.search_plan import cooldown_hours, rank_candidates, search_candidates
from crate_digger.text.timeutil import parse

if TYPE_CHECKING:
    from crate_digger.app.services import Services


def page(items: list[dict], limit: int, offset: int) -> dict:
    if not 1 <= limit <= 200 or offset < 0:
        raise ValueError("limit must be between 1 and 200 and offset must be non-negative")
    return {
        "items": items[offset : offset + limit],
        "total": len(items),
        "limit": limit,
        "offset": offset,
    }


class LibraryReads:
    def __init__(self, services: Services, *, people: bool = False, reader=None):
        self.dj_order: dict[int, int] = {}
        with nullcontext(reader) if reader is not None else services.db.read() as conn:
            settings = services.db.settings.taste(conn)
            from crate_digger.db.affinities import all_adjustments

            self.artist_control_ids = {r["person_id"] for r in all_adjustments(conn)}
            self.artist_control_ids |= {
                r["person_id"] for r in conn.execute("SELECT person_id FROM artist_profiles")
            }
            self.corpus = services._library_cache.catalogue(conn)
            self.genre_tags = (
                artist_genre_tags(
                    conn,
                    self.corpus.identity,
                    self.corpus.credits,
                    services.config.enabled_collections(),
                )
                if people
                else {}
            )
            self.artist_evidence = (
                services._library_cache.artist_evidence(conn, self.corpus) if people else None
            )
            from crate_digger.ranking.artists import candidate

            self.artist_control_ids |= {
                person
                for tid, verdict in self.corpus.review_labels.items()
                if verdict in ("up", "down")
                for people in candidate(self.corpus, tid).values()
                for person in people
            }
            self.reviews = [
                dict(row)
                for row in conn.execute(
                    "SELECT track_id, verdict, reviewed_at FROM reviews "
                    "ORDER BY reviewed_at DESC, track_id DESC"
                )
            ]
            self._load_listening(services, conn, people, settings)
        self._index_people(people)

    def reviewed(
        self,
        verdict: str | None,
        limit: int,
        offset: int,
        tracks: set[int] | None = None,
        *,
        search: str = "",
    ) -> dict:
        if verdict not in (None, "up", "down", "dismiss"):
            raise ValueError("verdict must be up, down or dismiss")
        rows = [
            r
            for r in self.reviews
            if (verdict is None or r["verdict"] == verdict)
            and (tracks is None or self.corpus.identity.representative[r["track_id"]] in tracks)
        ]
        seen, unique = set(), []
        conflicts = {r["track_id"] for r in self.corpus.review_conflicts}
        for row in rows:
            representative = self.corpus.identity.representative[row["track_id"]]
            if representative not in seen or representative in conflicts:
                unique.append(row)
                seen.add(representative)
        if query := search.strip().casefold():
            unique = [
                row
                for row in unique
                if query
                in (
                    f"{self.corpus.tracks[row['track_id']]['artist']} "
                    f"{self.corpus.tracks[row['track_id']]['title']}"
                ).casefold()
            ]
        result = page(unique, limit, offset)
        result["items"] = [
            r
            | {
                "artist": self.corpus.tracks[r["track_id"]]["artist"],
                "title": self.corpus.tracks[r["track_id"]]["title"],
                "owned": self.corpus.owned(r["track_id"]),
                "date_added": self.corpus.date_added(r["track_id"]),
                "facts": self.corpus.facts(r["track_id"]),
                "links": self.corpus.links(r["track_id"]),
            }
            for r in result["items"]
        ]
        result["review_conflicts"] = self.corpus.review_conflicts
        return result

    @staticmethod
    def filter_people(
        rows, artists=None, name_contains=None, genres=None, genre_contains=None, contains=None
    ):
        terms = [term.strip().casefold() for term in name_contains or [] if term.strip()]
        genre_keys = {genre.casefold() for genre in genres or []}
        genre_terms = [term.strip().casefold() for term in genre_contains or [] if term.strip()]
        if artists or terms:
            rows = [
                row
                for row in rows
                if row["person_id"] in (artists or [])
                or any(term in row["name"].casefold() for term in terms)
            ]
        if genre_keys or genre_terms:
            rows = [
                row
                for row in rows
                if genre_keys.intersection(tag.casefold() for tag in row["genre_tags"])
                or any(term in tag.casefold() for term in genre_terms for tag in row["genre_tags"])
            ]
        contains_terms = [term.strip().casefold() for term in contains or [] if term.strip()]
        if contains_terms:
            rows = [
                row
                for row in rows
                if any(
                    term in value.casefold()
                    for term in contains_terms
                    for value in (row["name"], *row["genre_tags"])
                )
            ]
        return rows

    def directory(
        self,
        role: str | None,
        preference: str | None,
        search: str,
        *,
        only_person_id: int | None = None,
    ) -> list[dict]:
        if role not in (None, "dj", "producer", "remixer"):
            raise ValueError("role must be producer, remixer or dj")
        if preference not in (None, "block", "less", "more", "favourite"):
            raise ValueError("Unknown preference")
        corpus = self.corpus
        rows = []
        for person_role in [role] if role else ["dj", "producer", "remixer"]:
            known = set(self.person_tracks[person_role]) | set(corpus.prefs[person_role])
            if person_role == "dj":
                known |= self.selectors | set(self.collection_tracks)
                known |= self.artist_control_ids
            if only_person_id is not None:
                known &= {only_person_id}
            for person_id in known:
                pref = corpus.prefs[person_role].get(person_id)
                name = corpus.people[person_id]
                if preference is not None and pref != preference:
                    continue
                if search.casefold() not in name.casefold():
                    continue
                tracks = self.person_tracks[person_role].get(person_id, set())
                rows.append(
                    {
                        **corpus.person(person_id),
                        "name": name,
                        "affinities": self._affinities(person_id, name),
                        "genre_tags": self.genre_tags.get(person_id, []),
                        "role": person_role,
                        "preference": pref,
                        "preference_scope": corpus.pref_scopes.get((person_id, person_role)),
                        "tracks": len(tracks),
                        "owned_tracks": sum(corpus.owned(t) for t in tracks),
                        "collection_tracks": len(self.collection_tracks.get(person_id, ())),
                        "search_waits": self.search_waits[person_id] if person_role == "dj" else [],
                        "owned_productions": sum(
                            corpus.owned(t)
                            for t in self.person_tracks["producer"].get(person_id, ())
                        ),
                        "owned_remixes": sum(
                            corpus.owned(t)
                            for t in self.person_tracks["remixer"].get(person_id, ())
                        ),
                        "liked_tracks": sum(corpus.reviews.get(t) == "up" for t in tracks),
                        "skipped_tracks": sum(corpus.reviews.get(t) == "dismiss" for t in tracks),
                        "disliked_tracks": sum(corpus.reviews.get(t) == "down" for t in tracks),
                        "reviewed_tracks": sum(t in corpus.reviews for t in tracks),
                        "tracklists": len(self.person_lists[person_role].get(person_id, ())),
                    }
                )
        return sorted(
            rows,
            key=lambda r: (
                (
                    self.dj_order.get(r["person_id"], len(self.dj_order)),
                    r["name"].casefold(),
                    r["person_id"],
                )
                if r["role"] == "dj"
                else (
                    len(self.dj_order) + 1,
                    -r["liked_tracks"],
                    -r["owned_tracks"],
                    -r["tracklists"],
                    r["name"].casefold(),
                    r["person_id"],
                    r["role"],
                )
            ),
        )

    def _affinities(self, person_id, name):
        from crate_digger.app.affinities import detail

        return detail(self.artist_evidence, person_id, name) if self.artist_evidence else None

    def person_role(self, person_id: int, role: str | None) -> str:
        row = next(iter(self.directory(role, None, "", only_person_id=person_id)), None)
        if row is None:
            raise KeyError(f"No {role + ' ' if role else ''}person {person_id}")
        return row["role"]

    def person(self, person_id: int, role: str | None, limit: int, offset: int) -> dict:
        row = next(iter(self.directory(role, None, "", only_person_id=person_id)), None)
        if row is None:
            raise KeyError(f"No {role + ' ' if role else ''}person {person_id}")
        role = row["role"]
        appearances = [self.corpus.appearance(t) for t in self.person_lists[role][person_id]]
        appearances.sort(key=lambda a: (a["recorded_at"] or "", a["tracklist_id"]), reverse=True)
        collection: list[dict] = [
            {
                "track_id": track_id,
                "owned": True,
                "date_added": self.corpus.date_added(track_id),
                "links": self.corpus.links(track_id),
                "last_played": self.last_played.get(track_id),
                **{
                    field: self.corpus.tracks[track_id][field]
                    for field in (
                        "title",
                        "artist",
                        "bpm",
                        "musical_key",
                        "genre",
                        "rating",
                        "play_count",
                    )
                },
            }
            for track_id in self.collection_tracks[person_id]
        ]
        collection.sort(
            key=lambda t: (
                parse(t["last_played"]) or datetime.min.replace(tzinfo=UTC),
                parse(t["date_added"]) or datetime.min.replace(tzinfo=UTC),
                -t["track_id"],
            ),
            reverse=True,
        )
        last_played_track = max(
            (track for track in collection if track["last_played"]),
            key=lambda track: (parse(track["last_played"]), -track["track_id"]),
            default=None,
        )
        return row | {
            "last_played": last_played_track["last_played"] if last_played_track else None,
            "last_played_track": (
                {key: last_played_track[key] for key in ("track_id", "artist", "title")}
                if last_played_track
                else None
            ),
            "collection": page(collection, limit, offset),
            "tracklists": page(appearances, limit, offset),
            "reviews": self.reviewed(None, limit, offset, self.person_tracks[role][person_id]),
        }

    def recommendation_dates(self, conn):
        # Delivery receipts are written independently of catalogue revisions.
        key = conn.execute(
            "SELECT "
            "(SELECT COALESCE(MAX(rowid), 0) FROM recommendation_exposures), "
            "(SELECT COALESCE(MAX(rowid), 0) FROM person_searches), "
            "(SELECT COALESCE(id, 0) FROM runs ORDER BY id DESC LIMIT 1), "
            "(SELECT COALESCE(finished_at, '') FROM runs ORDER BY id DESC LIMIT 1)"
        ).fetchone()
        cached = getattr(self, "_recommendation_dates_cache", None)
        if cached is not None and cached[0] == tuple(key):
            return cached[1]
        dates: dict[int, str] = {}
        for exposure in conn.execute(
            "SELECT track_id, MIN(observed_at) AS recommended_at "
            "FROM ("
            "SELECT track_id, observed_at FROM recommendation_exposures "
            "WHERE stage='delivered' UNION ALL "
            "SELECT rec.value AS track_id, r.finished_at AS observed_at "
            "FROM person_searches s JOIN json_each(s.recommendations) rec "
            "JOIN runs r ON r.id=s.run_id WHERE r.finished_at IS NOT NULL"
            ") GROUP BY track_id"
        ):
            track_id = self.corpus.identity.representative[exposure["track_id"]]
            stamp = exposure["recommended_at"]
            dates[track_id] = min(dates.get(track_id, stamp), stamp)
        self._recommendation_dates_cache = (tuple(key), dates)
        return dates

    def _load_listening(self, services, conn, people, settings):
        self.last_played: dict[int, str] = {}
        if people:
            enabled_collections = set(services.config.enabled_collections())
            for entry in conn.execute(
                "SELECT track_id, collection, played_on FROM listening_entries "
                "WHERE active=1 AND track_id IS NOT NULL AND played_on IS NOT NULL"
            ):
                if entry["collection"] not in enabled_collections:
                    continue
                try:
                    played_at = parse(entry["played_on"])
                except ValueError:
                    continue
                if played_at is None:
                    continue
                track_id = self.corpus.identity.representative[entry["track_id"]]
                previous = parse(self.last_played.get(track_id))
                if previous is None or played_at > previous:
                    self.last_played[track_id] = entry["played_on"]
        self.search_waits: dict[int, list[dict]] = defaultdict(list)
        if people:
            sources = services.tracklist_sources()
            source = next((s for s in sources if "people" in s.capabilities), None)
            candidates = search_candidates(
                conn,
                services.config.fetch,
                settings,
                source.name if source else "",
                include_cooling=True,
                corpus=self.corpus,
            )
            self.dj_order = {p["person_id"]: i for i, p in enumerate(rank_candidates(candidates))}
            self.search_waits = self.current_waits(services, conn)

    @staticmethod
    def current_waits(services, conn):
        waits = defaultdict(list)
        enabled = {s.name: s.label for s in services.tracklist_sources()}
        for check in conn.execute("SELECT * FROM search_target_checks"):
            checked = parse(check["checked_at"])
            if checked is None or check["source"] not in enabled:
                continue
            due = checked + timedelta(hours=cooldown_hours(services.config.fetch, check["outcome"]))
            if due > datetime.now(UTC):
                waits[check["person_id"]].append(
                    {"source": enabled[check["source"]], "until": due.isoformat()}
                )
        return waits

    def _index_people(self, people):
        self.collection_tracks: dict[int, set[int]] = defaultdict(set)
        self.person_tracks: dict[str, dict[int, set[int]]] = {
            "producer": defaultdict(set),
            "remixer": defaultdict(set),
            "dj": defaultdict(set),
        }
        self.person_lists: dict[str, dict[int, set[int]]] = {
            "producer": defaultdict(set),
            "remixer": defaultdict(set),
            "dj": defaultdict(set),
        }
        self.selectors: set[int] = set()
        if people:
            corpus = self.corpus
            for track_id in corpus.credits:
                if track_id != corpus.identity.representative[track_id]:
                    continue
                if corpus.owned(track_id):
                    for person_id, _ in corpus.credits[track_id]:
                        self.collection_tracks[person_id].add(track_id)
                for role, credited_people in corpus.production_roles(track_id).items():
                    for person_id in credited_people:
                        self.person_tracks[role][person_id].add(track_id)
                        self.person_lists[role][person_id].update(corpus.counted(track_id))
            for list_id, curators in corpus.curators.items():
                if corpus.tracklists[list_id]["kind"] != "set":
                    continue
                self.selectors.update(curators)
                if not corpus.appearance(list_id)["counted"]:
                    continue
                for person_id in curators:
                    self.person_lists["dj"][person_id].add(list_id)
                    self.person_tracks["dj"][person_id].update(corpus.list_tracks[list_id])
