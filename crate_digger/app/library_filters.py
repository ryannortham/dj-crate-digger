"""Bounded, revisioned cache for local library filtering before pagination."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, date, datetime
from threading import Lock
from typing import TYPE_CHECKING

from crate_digger.app.reads import LibraryReads
from crate_digger.ranking import taste
from crate_digger.ranking.corpus import Corpus

if TYPE_CHECKING:
    from crate_digger.app.services import Services


class LibraryCache:
    def __init__(self, services: Services):
        self.services = services
        self.lock = Lock()
        self.key: tuple | None = None
        self.snapshots: dict[str, tuple[dict, dict[int, tuple[set[int], str]]]] = {}

    def revision(self):
        with self.services.db.read() as conn:
            revision = conn.execute("SELECT value FROM library_revision WHERE id=1").fetchone()[0]
        return (
            revision,
            datetime.now(UTC).date(),
            self.services.config.model_dump_json(),
            taste.ASSESSMENT_POLICY,
        )

    def snapshot(self, view: str):
        with self.lock:
            key = self.revision()
            if key != self.key:
                self.snapshots.clear()
                self.key = key
            if view in self.snapshots:
                return self.snapshots[view]
            if view == "queue":
                result = self.services._queue_list(offline=True)
            else:
                reads = LibraryReads(self.services)
                result = reads.reviewed(None, 200, 0)
                while len(result["items"]) < result["total"]:
                    result["items"].extend(reads.reviewed(None, 200, len(result["items"]))["items"])
                result = self.services._genre_labels(result)
            with self.services.db.read() as conn:
                corpus = Corpus(conn, self.services.db.settings.taste(conn))
            index = self._index_items(result["items"], corpus)
            snapshot = result, index
            # A concurrent review/enrichment must never publish an obsolete cache entry.
            if self.revision() == key:
                self.snapshots[view] = snapshot
            return snapshot

    def read(
        self,
        view: str,
        limit: int | None,
        offset: int,
        *,
        search: str = "",
        artists: list[int] | None = None,
        genres: list[int] | None = None,
        contains: list[str] | None = None,
        verdicts: list[str] | None = None,
        filter_options: bool = False,
    ) -> dict:
        result, index = self.snapshot(view)
        return self._filter(
            result,
            index,
            view,
            limit,
            offset,
            search=search,
            artists=artists,
            genres=genres,
            contains=contains,
            verdicts=verdicts,
            filter_options=filter_options,
        )

    @staticmethod
    def _index_items(items, corpus):
        index = {}
        for row in items:
            facts = row.get("facts", {})
            tid = corpus.identity.representative[row["track_id"]]
            sets = corpus.counted_sets(tid)
            ids = {p for p, _ in corpus.credits.get(tid, [])}
            ids.update(p for sid in sets for p in corpus.curators.get(sid, []))
            people = [{"person_id": p, "name": corpus.people[p]} for p in ids]
            row["_filter_people"] = people
            text = [
                row["artist"],
                row["title"],
                (row.get("primary_genre") or {}).get("label", ""),
                *(g for sid in sets for g in corpus.tracklists[sid]["genres"]),
                *facts.get("latest_sets", []),
                *(
                    corpus.tracklists[sid]["title"]
                    for sid in sorted(
                        sets,
                        key=lambda sid: (corpus.tracklists[sid]["date"] or date.min, sid),
                        reverse=True,
                    )[:3]
                ),
                *(person["name"] for person in people),
                str(corpus.tracks[tid].get("genre") or ""),
            ]
            index[row["track_id"]] = (
                {p["person_id"] for p in people},
                "\n".join(text).casefold(),
            )
        return index

    def filter_tracks(
        self,
        items,
        corpus,
        *,
        search="",
        artists=None,
        genres=None,
        contains=None,
        filter_options=False,
    ):
        """Apply library matching to caller-supplied cached tracks without judging."""
        return self._filter(
            {"items": items},
            self._index_items(items, corpus),
            "reviewed",
            None,
            0,
            search=search,
            artists=artists,
            genres=genres,
            contains=contains,
            filter_options=filter_options,
        )

    def _filter(
        self,
        result,
        index,
        view,
        limit,
        offset,
        *,
        search="",
        artists=None,
        genres=None,
        contains=None,
        verdicts=None,
        filter_options=False,
    ):
        if offset < 0 or (
            limit is not None and (limit < 1 or (view == "reviewed" and limit > 200))
        ):
            raise ValueError("Invalid pagination")
        if any(v not in ("up", "down", "dismiss") for v in verdicts or []):
            raise ValueError("Unknown review status")
        if any(g < 0 for g in genres or []):
            raise ValueError("Choose an active genre")
        if genres:
            with self.services.db.read() as conn:
                vocabulary = self.services.db.genres.vocabulary(conn)
                if any(g and str(g) not in vocabulary for g in genres):
                    raise ValueError("Choose an active genre")
        artist_ids = set(artists or [])
        genre_ids = set(genres or [])
        terms = [term.strip().casefold() for term in contains or [] if term.strip()]
        legacy = search.strip().casefold()
        rows = [
            row
            for row in result["items"]
            if (not artist_ids or artist_ids.intersection(index[row["track_id"]][0]))
            and (not genre_ids or (row.get("primary_genre") or {}).get("id", 0) in genre_ids)
            and (not verdicts or row.get("verdict") in verdicts)
            and (not terms or any(term in index[row["track_id"]][1] for term in terms))
            and (not legacy or legacy in f"{row['artist']} {row['title']}".casefold())
        ]
        end = offset + limit if limit is not None else None
        output = result | {
            "items": rows[offset:end],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }
        if filter_options:
            people = {}
            buckets = {}
            for row in result["items"]:
                for person in row["_filter_people"]:
                    people[person["person_id"]] = {
                        "id": person["person_id"],
                        "name": person["name"],
                    }
                if genre := row.get("primary_genre"):
                    buckets[genre["id"]] = {"id": genre["id"], "name": genre["label"]}
            output["filter_options"] = {
                "artists": sorted(people.values(), key=lambda p: p["name"].casefold()),
                "genres": sorted(buckets.values(), key=lambda g: g["name"].casefold()),
            }
        output = deepcopy(output)
        for row in output["items"]:
            row.pop("_filter_people", None)
        return output
