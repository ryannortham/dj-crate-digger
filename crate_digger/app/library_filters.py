"""Bounded, revisioned cache for local library filtering before pagination."""

from __future__ import annotations

import hashlib
import json
import zlib
from contextlib import contextmanager
from copy import copy, deepcopy
from datetime import UTC, date, datetime
from threading import Lock, RLock
from typing import TYPE_CHECKING, NamedTuple

from crate_digger.app.reads import LibraryReads
from crate_digger.providers import artwork
from crate_digger.ranking import taste
from crate_digger.ranking.corpus import Corpus
from crate_digger.ranking.library import LibraryRanker
from crate_digger.ranking.scorer import freshness

if TYPE_CHECKING:
    from crate_digger.app.services import Services


class LibraryVersion(NamedTuple):
    evidence: tuple
    presentation: int
    reviews: int

    @property
    def artist_inputs(self):
        return self.evidence, self.reviews


class PreparedPage(NamedTuple):
    version: LibraryVersion
    identities: dict[int, dict]
    first_track: dict | None


class LibraryCache:
    def __init__(self, services: Services):
        self.services = services
        self.lock = RLock()
        self.key: tuple | None = None
        self.snapshots: dict[str, tuple[dict, dict[int, tuple[set[int], str]]]] = {}

        self._prepared_page: PreparedPage | None = None
        self._directory_lock = Lock()
        self._directories = {}
        self._directory_key: LibraryVersion | None = None
        self._people: LibraryReads | None = None
        self._catalogue_lock = Lock()
        self._catalogue_key: LibraryVersion | None = None
        self._catalogue = None
        self._artist_evidence = None
        self._ranker: LibraryRanker | None = None
        self._ranker_version: LibraryVersion | None = None

    def revision(self, conn=None):
        if conn is None:
            with self.services.db.read() as reader:
                return self.revision(reader)
        value, reviews, presentation = conn.execute(
            "SELECT value, reviews, presentation FROM library_revision"
        ).fetchone()
        return LibraryVersion(
            (
                value - reviews - presentation,
                datetime.now(UTC).date(),
                self.services.config.model_dump_json(),
                taste.ASSESSMENT_POLICY,
            ),
            presentation,
            reviews,
        )

    def _ranking_signature(self, key: LibraryVersion):
        revision, _day, config, policy = key.evidence
        return self._signature(("ranking", revision, config, policy))

    def _queue_signature(self, key: LibraryVersion):
        return self._signature((self._ranking_signature(key), key.presentation, key.reviews))

    def catalogue(self, conn):
        """Share factual data from a read transaction. Published objects stay immutable."""
        if not conn.in_transaction:
            with self.services.db.read() as reader:
                return self.catalogue(reader)
        if conn.total_changes:
            # A later rollback would let another writer reuse this revision number.
            return self._load_catalogue(conn)
        key = self.revision(conn)
        with self._catalogue_lock:
            previous = self._catalogue_key
            if self._catalogue is None or previous is None or previous.evidence != key.evidence:
                corpus = self._load_catalogue(conn)
            elif previous != key:
                corpus = copy(self._catalogue)
                if previous.presentation != key.presentation:
                    corpus.load_presentation(conn)
                if previous.reviews != key.reviews:
                    corpus.load_reviews(conn)
            else:
                return self._catalogue
            self._catalogue_key, self._catalogue = key, corpus
            return corpus

    def artist_evidence(self, conn, corpus):
        from crate_digger.app import affinities

        if conn.total_changes:
            return affinities.evidence(conn, corpus, display=True)
        key = self.revision(conn).artist_inputs
        with self._catalogue_lock:
            if self._artist_evidence is None or self._artist_evidence[0] != key:
                evidence = affinities.evidence(conn, corpus, display=True)
                self._artist_evidence = key, evidence
            return self._artist_evidence[1]

    def _load_catalogue(self, conn):
        return Corpus(
            conn,
            self.services.db.settings.taste(conn),
            signals=self.services.signals(),
            providers={p.name: p.label for p in self.services.providers()},
        )

    def _people_index(self, conn):
        if conn.total_changes:
            return LibraryReads(self.services, people=True, reader=conn)
        key = self.revision(conn)
        previous = self._directory_key
        if self._people is None or previous is None or previous.artist_inputs != key.artist_inputs:
            self._people = LibraryReads(self.services, people=True, reader=conn)
            self._directories.clear()
        elif previous.presentation != key.presentation:
            # Retain the role indexes and ordering. Readers of the previous
            # snapshot must keep seeing their original portraits and links.
            reads = copy(self._people)
            reads.corpus = self.catalogue(conn)
            self._directories = {
                role: [row | reads.corpus.person(row["person_id"]) for row in rows]
                for role, rows in self._directories.items()
            }
            self._people = reads
        self._directory_key = key
        return self._people

    def people(self, conn):
        with self._directory_lock:
            return self._people_index(conn)

    def directory(self, role):
        # Directory order depends on collection support and preferences. Search cooldowns
        # change independently and are applied to the requested page when it is served.
        with self.services.db.read() as conn, self._directory_lock:
            reads = self._people_index(conn)
            if role not in self._directories:
                self._directories[role] = reads.directory(role, None, "")
            return self._directories[role]

    def _ranking(self):
        # Read model, inputs and saved index at the same SQLite snapshot.
        with self.services.db.read() as conn:
            key = self.revision(conn)
            previous = self._ranker_version
            if self._ranker is None or previous is None or previous.evidence != key.evidence:
                ranker = LibraryRanker(
                    self.services.db,
                    self.services.judge(offline=True),
                    signals=self.services.signals(),
                    corpus=self.catalogue(conn),
                    reader=conn,
                )
                saved = conn.execute(
                    "SELECT ranking FROM prepared_queue WHERE evidence=?",
                    (self._ranking_signature(key),),
                ).fetchone()
                if saved and (checkpoint := self._unpack(saved[0])) is not None:
                    ranker.restore(checkpoint)
                self._ranker = ranker
            elif previous.reviews != key.reviews:
                self._ranker.refresh_reviews(self.catalogue(conn))
            elif previous.presentation != key.presentation:
                self._ranker.corpus = self.catalogue(conn)
            self._ranker_version = key
            return self._ranker

    @staticmethod
    def _unpack(data):
        # A damaged derived index can always be rebuilt from the source tables.
        try:
            return json.loads(zlib.decompress(data))
        except (zlib.error, ValueError):
            return None

    @contextmanager
    def ranking(self):
        """Keep local scoring consistent while serving a single library request."""
        with self.lock:
            yield self._ranking()

    def track(self, track_id):
        from crate_digger.genres.catalogue import detail, detail_for_members

        page = self._prepared_page
        if page and page.first_track and page.first_track["track_id"] == track_id:
            with self.services.db.read() as conn:
                if page.version == self.revision(conn):
                    members = page.identities[track_id]["equivalent_ids"]
                    return deepcopy(page.first_track) | {
                        "primary_genre": detail_for_members(self.services, conn, members)
                    }
        with self.ranking() as ranker:
            result = ranker.breakdown(track_id)
            result["primary_genre"] = detail(self.services, track_id, ranker.corpus.identity)
            return deepcopy(result)

    def delivery_identities(self, conn, items):
        page = self._prepared_page
        ids = {item["track_id"] for item in items}
        if page and page.version == self.revision(conn) and ids <= page.identities.keys():
            return {tid: page.identities[tid] for tid in ids}
        identity = self.catalogue(conn).identity
        return {tid: identity.describe(tid) for tid in ids}

    @staticmethod
    def _signature(key):
        # Bump the format when changing ranking, filter semantics, or the saved row shape.
        material = json.dumps(["library-queue-v1", key], default=str).encode()
        return hashlib.sha256(material).hexdigest()

    def checkpoint_current(self):
        """Save only a ranking this process already built and which is still current."""
        with self.lock:
            if (
                self._ranker is not None
                and "queue" in self.snapshots
                and self.key == self.revision()
            ):
                self.prepare()

    def prepare(self):
        """Checkpoint the current queue on a maintenance path. Ordinary reads stay read-only."""
        with self.lock:
            key = self.revision()
            signature = self._queue_signature(key)
            prepared = self._prepared_queue(key)
            if prepared is not None and self._prepared_page is not None:
                if self.key != key:
                    self.snapshots.clear()
                    self.key = key
                self.snapshots["queue"] = prepared
                return
            result, index = self.snapshot("queue")
            ranker = self._ranking()
            ids = [row["track_id"] for row in result["items"]]
            identities = {tid: ranker.corpus.identity.describe(tid) for tid in ids}
            first = ranker.breakdown(ids[0]) if ids else None
            payload = zlib.compress(
                json.dumps(
                    [
                        result,
                        [[tid, sorted(people), terms] for tid, (people, terms) in index.items()],
                        list(identities.items()),
                        first,
                        key.evidence[1].isoformat(),
                    ],
                    separators=(",", ":"),
                ).encode(),
                level=1,
            )
            ranking = zlib.compress(
                json.dumps(ranker.export_index(), separators=(",", ":")).encode(),
                level=1,
            )
            with self.services.db.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                if self.revision(conn) == key:
                    conn.execute(
                        "INSERT OR REPLACE INTO prepared_queue VALUES (1,?,?,?,?)",
                        (signature, payload, self._ranking_signature(key), ranking),
                    )
                    self._prepared_page = PreparedPage(key, identities, first)

    def _prepared_queue(self, key):
        with self.services.db.read() as conn:
            row = conn.execute(
                "SELECT payload FROM prepared_queue WHERE signature IN (?, ?)",
                (self._queue_signature(key), self._signature(key)),
            ).fetchone()
            if row is None or (payload := self._unpack(row[0])) is None:
                return None
            result, index, *details = payload
            if len(details) == 3 and details.pop() != key.evidence[1].isoformat():
                # Freshness only orders recommendations. All evidence, preferences,
                # verdicts and presentation fields still match this checkpoint.
                self._refresh_order(
                    result["items"],
                    details[1],
                    self.services.db.settings.taste(conn),
                    key.evidence[1],
                )
        # Earlier checkpoints contain the queue and filters only.
        self._prepared_page = None
        if len(details) == 2:
            identities, first = details
            if first:
                for conflict in first["review_conflicts"]:
                    conflict["reviews"] = {int(t): v for t, v in conflict["reviews"].items()}
            self._prepared_page = PreparedPage(key, dict(identities), first)
        return result, {tid: (set(people), terms) for tid, people, terms in index}

    @staticmethod
    def _refresh_order(items, first, settings, today):
        for row in [*items, first] if first else items:
            if seen := row["facts"]["last_seen"]:
                age, boost = freshness(settings, today, date.fromisoformat(seen))
                row["contributions"]["freshness"] = boost
                row["score"] = round(sum(row["contributions"].values()), 4)
                if row is first:
                    row["values"]["days_since_seen"] = age
        items.sort(key=lambda row: (-row["score"], row["track_id"]))
        for rank, row in enumerate(items, 1):
            row["rank"] = rank

    def snapshot(self, view: str):
        with self.lock:
            key = self.revision()
            if key != self.key:
                self.snapshots.clear()
                self.key = key
            if view in self.snapshots:
                return self.snapshots[view]
            if view == "queue":
                if (prepared := self._prepared_queue(key)) is not None:
                    self.snapshots[view] = prepared
                    return prepared
                ranker = self._ranking()
                corpus = ranker.corpus
                result = self.services._queue_list(offline=True, ranker=ranker)
            else:
                reads = LibraryReads(self.services)
                result = reads.reviewed(None, 200, 0)
                while len(result["items"]) < result["total"]:
                    result["items"].extend(reads.reviewed(None, 200, len(result["items"]))["items"])
                corpus = reads.corpus
                result = self.services._genre_labels(result, corpus.identity)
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
        page = self._filter(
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
        if view == "queue" and page["items"]:
            with self.services.db.read() as conn:
                identities = self.delivery_identities(conn, page["items"])
                artwork.queue_cooldowns(conn, self.services.providers(), page["items"], identities)
        return page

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
        if view == "queue":
            # Clients can continue at their offset while this filtered ordering holds.
            ids = [row["track_id"] for row in rows]
            output["order_key"] = hashlib.sha256(json.dumps(ids).encode()).hexdigest()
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
