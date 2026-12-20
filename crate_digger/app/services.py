"""Core services shared by the CLI, HTTP API and MCP server.

Each public method is named after its CLI path: `tracklists fetch` is `tracklists_fetch`, run
kind `tracklists-fetch` and MCP tool `tracklists_fetch`.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from copy import copy, deepcopy
from typing import Any, cast
from uuid import uuid4

from crate_digger.acquisition.protocols import Downloader
from crate_digger.acquisition.service import check_connection
from crate_digger.app import connections, digs, outcomes, prepared_digs, review_history
from crate_digger.app.config import AppConfig, migrate_composites
from crate_digger.app.diagnostics import inspect as inspect_diagnostics
from crate_digger.app.installation import check_storage
from crate_digger.app.progress import Progress, stage
from crate_digger.app.reads import LibraryReads, page
from crate_digger.app.redaction import Redactor
from crate_digger.collection.source import CollectionSource
from crate_digger.collection.sync import sync as sync_collections
from crate_digger.db import Database, searches
from crate_digger.db import outcomes as observations
from crate_digger.db.identity import TrackIdentity
from crate_digger.db.repair import repair
from crate_digger.discovery import manual
from crate_digger.discovery.fetch import fetch, requested_artists
from crate_digger.discovery.source import Signal, TracklistSource
from crate_digger.integrations import REGISTRY
from crate_digger.judging.backend import JudgeBackend
from crate_digger.judging.judge import Judge
from crate_digger.plugins import Plugin
from crate_digger.providers import artwork, biographies, references
from crate_digger.providers.provider import (
    ArtworkProvider,
    Provider,
    ReferenceResolver,
    TrackArtworkProvider,
)
from crate_digger.ranking.evaluation import evaluate
from crate_digger.ranking.scorer import Model, Ranker, priors


class Services:
    def __init__(self, config: AppConfig, *, migrate: bool = True):
        self.config = config
        if migrate:
            check_storage(config)
        self.download_coordinator: Any = None
        from crate_digger.providers.playback_cache import PlaybackCache

        self.playback_cache = PlaybackCache()
        from crate_digger.app.library_filters import LibraryCache

        self._library_cache = LibraryCache(self)
        self.operation_lock = threading.Lock()
        self._config_lock = threading.Lock()
        self._connection_locks: dict[str, threading.Lock] = {}
        self.db = Database(config.database.path)
        self.db.runs.redactor = Redactor(config)
        if migrate:
            self.db.migrate()
            migrate_composites(config, self.db)
        from crate_digger.app.collection_hosts import HostConnections

        self.collection_hosts = HostConnections(self)

    def identity_repair(self, dry_run: bool = True, progress: Progress | None = None) -> dict:
        """Preview without writes; apply atomically after saving a recoverable SQLite backup."""
        if dry_run:
            conn = sqlite3.connect(f"file:{self.db.path.resolve()}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            try:
                return repair(conn, self.db)
            finally:
                conn.close()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            backup = self.db.path.with_name(
                self.db.path.name + f".before-identity-{uuid4().hex[:8]}"
            )
            with sqlite3.connect(self.db.path) as source, sqlite3.connect(backup) as destination:
                source.backup(destination)
            result = repair(conn, self.db, apply=True)
        if progress:
            progress("identity_repaired", {"backup": str(backup)})
        return result | {"backup": str(backup)}

    def names_list(self) -> dict:
        from crate_digger.db.identity import TrackIdentity
        from crate_digger.db.names import aliases, rules

        with self.db.read() as conn:
            saved = rules(conn)
            mapping = aliases(conn)
            identity = TrackIdentity.load(conn)
            tracks_by_name: dict[str, set[int]] = {}
            for row in conn.execute(
                "SELECT p.name, c.track_id FROM track_credits c JOIN people p ON p.id=c.person_id"
            ):
                name = mapping.get(self.db.people.canonical(row["name"]), row["name"])
                tracks_by_name.setdefault(name, set()).add(identity.representative[row["track_id"]])
            return {
                "items": saved,
                "track_counts": {name: len(tracks) for name, tracks in tracks_by_name.items()},
                "people": [
                    {"name": name}
                    for name in sorted(
                        {
                            r[0]
                            for r in conn.execute(
                                "SELECT name FROM people UNION SELECT artist FROM track_observations"
                            )
                        },
                        key=str.casefold,
                    )
                    if self.db.people.canonical(name) not in mapping and len(name) <= 200
                ],
            }

    def names_set(self, name: str, variants: list[str] | None = None, dry_run: bool = True) -> dict:
        return self._names_change(name, variants or [], dry_run)

    def names_remove(self, name: str, dry_run: bool = True, variant: str | None = None) -> dict:
        return self._names_change(name, [], dry_run, remove=True, variant=variant)

    def _names_change(self, name, variants, dry_run, *, remove=False, variant=None):
        from crate_digger.app.connections import BusyError
        from crate_digger.db.names import change

        if dry_run:
            with self.db.read() as source, sqlite3.connect(":memory:") as preview:
                source.backup(preview)
                preview.row_factory = sqlite3.Row
                return change(preview, self.db, name, variants, remove=remove, variant=variant)
        if not self.operation_lock.acquire(blocking=False):
            raise BusyError("Wait for the current operation to finish before changing artist names")
        try:
            with self.db.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                backup = self.db.path.with_name(
                    self.db.path.name + f".before-names-{uuid4().hex[:8]}"
                )
                with (
                    sqlite3.connect(self.db.path) as source,
                    sqlite3.connect(backup) as destination,
                ):
                    source.backup(destination)
                result = change(conn, self.db, name, variants, remove=remove, variant=variant)
                if result["conflicts"]:
                    raise ValueError(" ".join(result["conflicts"]))
            return result | {"applied": True, "backup": str(backup)}
        finally:
            self.operation_lock.release()

    # Plugins

    def collection_hosts_list(self) -> dict:
        """Stored host status only: no networking, import or credential disclosure."""
        return self.collection_hosts.list()

    def collection_hosts_migrate(
        self, local: str, connection: str, collection: str, dry_run: bool = True
    ) -> dict:
        from crate_digger.app.collection_host_migration import migrate

        return migrate(self.collection_hosts, local, connection, collection, dry_run)

    def collection_hosts_rollback(self, instance: str) -> dict:
        from crate_digger.app.collection_host_migration import rollback

        return rollback(self.collection_hosts, instance)

    def collection_sources(self, only: str | None = None) -> list[CollectionSource]:
        """Enabled collections in config order, or just the one named."""
        enabled = self.collection_hosts.enabled()
        if only is not None and only not in enabled:
            names = ", ".join(enabled) or "none"
            raise ValueError(f"Collection {only!r} is not enabled; enabled: {names}")
        return [self._collection(name) for name in ([only] if only is not None else enabled)]

    def _collection(self, name: str) -> CollectionSource:
        remote = self.collection_hosts.source(name)
        if remote is not None:
            return remote
        plugin = REGISTRY.get("collection", name)
        return plugin(self.config.collections[name])

    def tracklist_sources(
        self, only: str | None = None, headed: bool = False
    ) -> list[TracklistSource]:
        """Enabled tracklist sources in config order, or just the one named."""
        enabled = self.config.enabled_sources()
        if only is not None and only not in enabled:
            names = ", ".join(enabled) or "none"
            raise ValueError(f"Source {only!r} is not enabled; enabled: {names}")
        return [self._source(name, headed) for name in ([only] if only is not None else enabled)]

    def _source(self, name: str, headed: bool = False) -> TracklistSource:
        plugin = REGISTRY.get("source", name)
        config = self.config.sources[name]
        with self.db.read() as conn:
            duos = self.db.tracks.preserved(conn)
        return plugin(config, headed, duos)

    def signals(self) -> list[Signal]:
        """Signals of every registered source, so learned features stay stable."""
        return [signal for plugin in REGISTRY.of_kind("source") for signal in plugin.signals]

    def ranker(self, judge: Judge | None = None) -> Ranker:
        labels = {provider.name: provider.label for provider in self.providers()}
        return Ranker(self.db, judge, signals=self.signals(), providers=labels)

    def ranker_priors(self) -> dict[str, float]:
        return priors(self.signals())

    def providers(self, only: str | None = None) -> list[Provider]:
        """Enabled providers, primary before fallback, retaining config order within a tier."""
        enabled = self.config.enabled_providers()
        if only is not None and only not in enabled:
            names = ", ".join(enabled) or "none"
            raise ValueError(f"Provider {only!r} is not enabled; enabled: {names}")
        providers = [
            cast(Provider, self._plugin("provider", name))
            for name in ([only] if only is not None else enabled)
        ]
        return sorted(
            providers,
            key=lambda p: (p.config.fallback_only, getattr(p, "playback_mode", "full") != "full"),
        )

    def _plugin(self, kind: str, name: str) -> Plugin:
        if kind == "collection":
            return self._collection(name)
        if kind == "source":
            return self._source(name)
        if kind == "provider":
            return REGISTRY.get(kind, name)(self.config.providers[name])
        if kind in ("downloader", "importer"):
            section = self.config.downloaders if kind == "downloader" else self.config.importers
            return REGISTRY.get(kind, name)(section[name])
        return self.judge_backend(name)

    def _enabled(self, kind: str, name: str) -> bool:
        if kind == "judge":
            return name == self.config.judge.backend
        sections = {
            "collection": self.config.collections,
            "source": self.config.sources,
            "provider": self.config.providers,
            "downloader": self.config.downloaders,
            "importer": self.config.importers,
        }
        return sections[kind][name].enabled

    def judge_backend(self, name: str | None = None) -> JudgeBackend:
        name = name or self.config.judge.backend
        plugin = REGISTRY.get("judge", name)
        return plugin(self.config.judge.backends[name])

    # Reads

    def integrations_list(self) -> list[dict]:
        """Every registered plugin, whether it is enabled, its capabilities and setup hints."""
        rows = []
        migrated = {
            item["replaces_plugin"]
            for item in self.collection_hosts.instances()
            if item["replaces_plugin"]
        }
        for (kind, name), plugin in REGISTRY.plugins.items():
            enabled = self._enabled(kind, name)
            instance = self._plugin(kind, name)
            rows.append(
                {
                    "kind": kind,
                    "name": name,
                    "label": plugin.label,
                    "enabled": enabled,
                    "managed_by_host": kind == "collection" and name in migrated,
                    "capabilities": list(plugin.capabilities),
                    "hints": instance.health() if enabled else [],
                    "description": plugin.setup_description,
                    "check_description": plugin.check_description,
                    "fields": connections.fields(self.config, kind, name, plugin),
                    "login_label": plugin.login_label,
                    "login_browser": plugin.login_browser,
                    "connection": instance.connection_status(),
                }
            )
        return rows

    def integrations_folders(
        self, kind: str, name: str, field: str, path: str | None = None
    ) -> dict:
        """Browse backend folders for one exposed directory setting; no configuration changes."""
        return connections.folders(self.config, kind, name, field, path)

    def connection_lock(self, name: str) -> threading.Lock:
        """Serialise sign-in, checks and edits for one integration only."""
        return self._connection_locks.setdefault(name, threading.Lock())

    def integrations_configure(self, kind: str, name: str, field: str, value: Any) -> dict:
        """Save one connection setting, applying it to subsequent operations immediately."""
        connection_lock = self.connection_lock(name)
        if not connection_lock.acquire(blocking=False):
            raise connections.BusyError("This connection is busy. Wait for it to finish.")
        try:
            return self._configure_connection(kind, name, field, value)
        finally:
            connection_lock.release()

    def _configure_connection(self, kind: str, name: str, field: str, value: Any) -> dict:
        # Acquisition has its own coordinator; digs must not block these settings.
        needs_operation_lock = kind not in ("downloader", "importer")
        if needs_operation_lock and not self.operation_lock.acquire(blocking=False):
            raise connections.BusyError(
                "A task is running. Wait for it to finish before changing connections."
            )
        try:
            with self._config_lock:
                self.config = connections.configure(self.config, kind, name, field, value)
                if kind == "downloader" and field == "acquisition.enabled":
                    worker = getattr(self, "download_coordinator", None)
                    if worker and self.config.acquisition.enabled and not worker.started:
                        worker.start()
                    if worker:
                        worker.notify()
                self.db.runs.redactor.secrets.update(Redactor(self.config).secrets)
                return next(
                    row
                    for row in self.integrations_list()
                    if row["kind"] == kind and row["name"] == name
                )
        finally:
            if needs_operation_lock:
                self.operation_lock.release()

    def status(self, *, setup_only=False) -> dict:
        if setup_only:
            with self.db.read() as conn:
                return {"setup": self._setup(conn)}
        integrations = self.integrations_list()
        with self.db.read() as conn:
            setup = self._setup(conn, integrations)
            model = Model.load(conn, self.db, self.ranker_priors())
            taste = self.db.settings.taste(conn)
            backend = self.judge_backend()
            ready = backend.available()
            judge = ready if taste.judge_enabled is None else taste.judge_enabled
            corpus = self._library_cache.catalogue(conn)
            status = {
                "owned_tracks": sum(corpus.owned(t) for t in corpus.identity.groups),
                "candidates": len(corpus.candidates()),
                "tracklists": len(corpus.source_identity.groups),
                "reviews": {
                    v: sum(label == v for label in corpus.review_labels.values())
                    for v in ("up", "down", "dismiss")
                },
                "review_conflicts": corpus.review_conflicts,
                "model": {
                    "version": model.version,
                    "status": model.status,
                    "trained_at": model.trained_at,
                    "popularity": model.popularity(),
                    "validation": model.validation,
                },
                "judge": {
                    "enabled": judge,
                    "backend": backend.name,
                    "label": backend.label,
                    "ready": ready,
                },
                "last_runs": self.db.runs.recent(conn, 5),
            }
        status["next_steps"] = self._next_steps(status, integrations)
        status["setup"] = setup
        return status

    def _setup(self, conn, integrations=()):
        has_history = conn.execute(
            "SELECT EXISTS(SELECT 1 FROM tracks UNION ALL SELECT 1 FROM dig_selectors "
            "UNION ALL SELECT 1 FROM person_prefs UNION ALL SELECT 1 FROM artist_profiles)"
        ).fetchone()[0]
        hints = {(row["kind"], row["name"]): row["hints"] for row in integrations}
        collections = self.config.enabled_collections()
        steps = []
        for (kind, name), plugin in REGISTRY.plugins.items():
            if not (
                (kind == "judge" and name == self.config.judge.backend)
                or (kind == "collection" and (not collections or name in collections))
            ):
                continue
            issues = hints.get((kind, name))
            enabled = self._enabled(kind, name)
            if enabled and issues is None:
                issues = self._plugin(kind, name).health()
            steps.append(
                {
                    "kind": kind,
                    "name": name,
                    "label": plugin.label,
                    "configured": enabled and not issues,
                }
            )
        return {
            "needed": not has_history and any(not step["configured"] for step in steps),
            "steps": steps,
        }

    def _next_steps(self, status: dict, integrations) -> list[str]:
        steps = []
        source_hints = any(i["hints"] for i in integrations if i["kind"] == "source")
        if (not status["owned_tracks"] or not status["tracklists"]) and not source_hints:
            steps.append("Run `crate-digger sync` to load your collection and fetch sets.")
        for integration in integrations:
            steps.extend(integration["hints"])
        if status["candidates"] and status["model"]["status"] == "neutral":
            steps.append(
                "Review with `crate-digger queue list` and `crate-digger tracks review ID up`: "
                "learned weights need at least 3 likes and 3 dislikes, then must improve "
                "held-out reviews. Skips do not count as dislikes."
            )
        return steps

    def judge(
        self, offline: bool = False, persist: bool = True, progress: Progress | None = None
    ) -> Judge:
        backend = self.judge_backend()
        return Judge(
            self.db, backend, offline, persist, workers=backend.max_concurrency, progress=progress
        )

    def prepare_library(self):
        """Checkpoint the offline queue after library maintenance."""
        with self.db.read() as conn:
            eligible = conn.execute(
                "SELECT EXISTS(SELECT 1 FROM tracklist_tracks) AND "
                "(EXISTS(SELECT 1 FROM judgements) OR EXISTS(SELECT 1 FROM track_assessments))"
            ).fetchone()[0]
        if not eligible:
            # A factual-only installation has no offline assessment to prepare.
            return
        self._library_cache.prepare()

    def checkpoint_library(self):
        self._library_cache.checkpoint_current()

    def queue_list(
        self,
        limit: int | None = None,
        intent: str | None = None,
        progress: Progress | None = None,
        *,
        offline: bool = False,
        offset: int = 0,
        search: str = "",
        genre_id: int | None = None,
        artists: list[int] | None = None,
        genres: list[int] | None = None,
        contains: list[str] | None = None,
        filter_options: bool = False,
    ) -> dict:
        if (
            (offline or artists or genres or contains or filter_options)
            and intent is None
            and progress is None
        ):
            return self._library_cache.read(
                "queue",
                limit,
                offset,
                search=search,
                artists=artists,
                genres=[*(genres or []), *([] if genre_id is None else [genre_id])],
                contains=contains,
                filter_options=filter_options,
            )
        return self._queue_list(
            limit,
            intent,
            progress,
            offline=offline,
            offset=offset,
            search=search,
            genre_id=genre_id,
        )

    def _queue_list(
        self,
        limit: int | None = None,
        intent: str | None = None,
        progress: Progress | None = None,
        *,
        offline: bool = False,
        offset: int = 0,
        search: str = "",
        genre_id: int | None = None,
        ranker: Ranker | None = None,
    ) -> dict:
        ranker = ranker or self.ranker(self.judge(progress=progress, offline=offline))
        result = ranker.queue(
            limit if genre_id is None else None,
            intent,
            offset=offset if genre_id is None else 0,
            search=search,
        )
        if not offline:
            outcomes.assessments(ranker)
        result = self._genre_labels(result, ranker.corpus.identity)
        if genre_id is not None:
            from crate_digger.genres.selection import filter_page

            result = filter_page(self, result, genre_id, limit, offset)
        return result

    def outcomes_history(
        self, track_id: int | None = None, limit: int = 50, offset: int = 0
    ) -> dict:
        """Factual discovery, collection, exposure, success and review chronology."""
        page([], limit, offset)
        with self.db.read() as conn:
            identity = self._library_cache.catalogue(conn).identity
            result = observations.history(conn, identity, track_id, limit, offset)
        assessments = [
            r
            for r in result["items"]
            if r["event"] == "successful_find" and r["basis"]["type"] == "assessment"
        ]
        if assessments:
            with self._library_cache.ranking() as ranker:
                if ranker.judge is None:
                    # Inspect input hashes even when the owner has switched judging off.
                    ranker = copy(ranker)
                    ranker.judge = self.judge(offline=True)
                for event in assessments:
                    event["basis_status"] = outcomes.assessment_status(ranker, event)
        return result

    def outcomes_display(self, presentation_id: str, track_ids: list[int]) -> dict:
        """Idempotent receipt from the web interface for actually visible tracks."""
        with self.db.connect() as conn:
            return observations.display(conn, presentation_id, track_ids)

    def delivered(self, result: dict, surface: str, session: str | None = None) -> dict:
        """Called only by adapters returning recommendation items, never background readers."""
        presentation_id = None
        if session:
            if len(session) > 128:
                raise ValueError("Presentation session is too long")
            material = [surface, session]
            presentation_id = hashlib.sha256(json.dumps(material).encode()).hexdigest()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            key = observations.presentation(
                conn,
                result["items"],
                surface,
                result.get("kind", "regular"),
                presentation_id,
                identities=self._library_cache.delivery_identities(conn, result["items"]),
            )
        return result | {"presentation_id": key}

    def tracks_show(self, track_id: int) -> dict:
        return self._library_cache.track(track_id)

    def tracks_playback(
        self,
        track_id: int,
        byte_range: str | None = None,
        provider_name: str | None = None,
        excluded: tuple[str, ...] = (),
        *,
        resource: str | None = None,
        prepare: bool = False,
    ):
        """Prepare or relay an enabled provider's saved match without judging or writes."""
        from crate_digger.providers.playback import (
            ManagedPlayback,
            ManagedPlaybackSource,
            PlaybackSource,
            PlaybackUnavailable,
            validate_range,
        )

        validate_range(byte_range)
        if resource is not None and provider_name is None:
            raise ValueError("HLS resources require a pinned provider")
        with self.db.read() as conn:
            if not conn.execute("SELECT 1 FROM tracks WHERE id=?", (track_id,)).fetchone():
                raise KeyError("Track not found")
            members = self._library_cache.catalogue(conn).identity.members(track_id)
            matches: dict[str, set[str]] = {}
            for row in conn.execute(
                f"SELECT provider, external_id FROM track_links WHERE track_id IN ({','.join('?' for _ in members)}) AND external_id IS NOT NULL",  # noqa: S608 - Internal SQL identifiers and placeholders; values are bound separately.
                members,
            ):
                matches.setdefault(row["provider"], set()).add(row["external_id"])
        errors = []
        for provider in self.providers():
            if provider_name is not None and provider.name != provider_name:
                continue
            if provider.name in excluded:
                continue
            if isinstance(provider, PlaybackSource) and provider.name in matches:
                if len(matches[provider.name]) != 1:
                    errors.append(
                        "This recording has conflicting provider links. Recheck its links before playing."
                    )
                    continue
                try:
                    external_id = next(iter(matches[provider.name]))
                    if isinstance(provider, ManagedPlaybackSource):
                        if not prepare or resource is not None:
                            continue
                        return ManagedPlayback(
                            provider.name,
                            provider.label,
                            provider.playback_mode,
                            provider.playback_id(external_id),
                        )
                    stream = self.playback_cache.relay(
                        provider, provider.name, external_id, byte_range, resource, prepare=prepare
                    )
                    if byte_range == "bytes=0-0" and stream.status == 416:
                        stream.close()
                        raise PlaybackUnavailable(f"{provider.label} returned empty audio.")
                    stream.provider = provider.name
                    stream.label = provider.label
                    stream.mode = provider.playback_mode
                    return stream
                except PlaybackUnavailable as error:
                    errors.append(str(error))
        if errors:
            raise PlaybackUnavailable(" ".join(errors))
        raise PlaybackUnavailable("No enabled playback provider has a saved link for this track.")

    def tracks_history(
        self,
        track_id: int | None = None,
        month: str | None = None,
        verdict: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        return review_history.history(self, track_id, month, verdict, limit, offset)

    def tracks_reviewed(
        self,
        verdict: str | None = None,
        limit: int = 50,
        offset: int = 0,
        *,
        search: str = "",
        artists: list[int] | None = None,
        genres: list[int] | None = None,
        contains: list[str] | None = None,
        verdicts: list[str] | None = None,
        filter_options: bool = False,
    ) -> dict:
        return self._library_cache.read(
            "reviewed",
            limit,
            offset,
            search=search,
            artists=artists,
            genres=genres,
            contains=contains,
            verdicts=[*(verdicts or []), *([verdict] if verdict else [])],
            filter_options=filter_options,
        )

    def people_search(self, query: str, limit: int = 10, catalogue: bool = True) -> dict:
        """Search by selector trust, optionally including connected catalogue suggestions."""
        return digs.search(self, query, limit, catalogue)

    def people_history(
        self,
        source: str | None = None,
        search: str = "",
        limit: int = 50,
        offset: int = 0,
        *,
        artists: list[int] | None = None,
        genres: list[str] | None = None,
        contains: list[str] | None = None,
    ) -> dict:
        """Latest completed dig per person and source, with exact sets and frozen recommendations."""
        return digs.history(
            self, source, search, limit, offset, artists=artists, genres=genres, contains=contains
        )

    def digs_show(self, source: str | None = None) -> dict:
        """Read the persistent pending dig and prepared set summaries, without network IO."""
        return prepared_digs.show(self, source)

    def digs_add(
        self,
        name: str,
        source: str | None = None,
        refresh: bool = False,
        profile_url: str | None = None,
        artwork: list | None = None,
    ) -> dict:
        """Queue a manual selector immediately; preparation fills the same stored row."""
        return prepared_digs.add(self, name, source, refresh, profile_url, artwork)

    def digs_remove(self, person_id: int, source: str | None = None) -> dict:
        """Remove a selector without changing their preference or cooldown."""
        return prepared_digs.remove(self, person_id, source)

    def digs_review(self, person_id: int, verdict: str, source: str | None = None) -> dict:
        """Like/dislike changes the DJ preference; skip sets a separate cooldown; clear undoes."""
        return prepared_digs.review(self, person_id, verdict, source)

    def people_add(
        self,
        name: str,
        provider: str | None = None,
        external_id: str | None = None,
        artwork_url: str | None = None,
    ) -> dict:
        """Save an artist profile locally without changing taste or preparing a dig."""
        from crate_digger.app.digs import person
        from crate_digger.text.timeutil import now

        name = name.strip()
        if not name or len(name) > 200:
            raise ValueError("Enter a name between 1 and 200 characters")
        providers = {p.name: p for p in self.providers()}
        if provider is not None and (provider not in providers or not external_id):
            raise ValueError("Choose an enabled provider and an artist ID")
        if artwork_url is not None:
            from crate_digger.providers.portrait_crops import valid_artwork_url

            if not valid_artwork_url(artwork_url):
                raise ValueError("Unsupported artwork URL")
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            pid = self.db.people.get_or_create(conn, name)
            if pid is None:
                raise ValueError("Enter an artist name")
            conn.execute(
                "INSERT OR IGNORE INTO artist_profiles (person_id, created_at) VALUES (?, ?)",
                (pid, now()),
            )
            if provider is not None:
                conn.execute(
                    "INSERT OR IGNORE INTO person_artwork "
                    "(person_id, provider, external_id, matched_name, url, outcome, checked_at) "
                    "VALUES (?, ?, ?, ?, ?, 'matched', ?)",
                    (pid, provider, external_id, name, artwork_url, now()),
                )
        from crate_digger.providers.portrait_crops import backfill

        backfill(self.db, {pid})
        with self.db.read() as conn:
            from crate_digger.ranking.corpus import Corpus

            return person(
                Corpus(
                    conn,
                    self.db.settings.taste(conn),
                    providers={name: p.label for name, p in providers.items()},
                ),
                providers,
                pid,
            )

    def people_list(
        self,
        role: str | None = None,
        preference: str | None = None,
        search: str = "",
        limit: int = 50,
        offset: int = 0,
        *,
        artists: list[int] | None = None,
        name_contains: list[str] | None = None,
        genres: list[str] | None = None,
        genre_contains: list[str] | None = None,
        contains: list[str] | None = None,
        filter_options: bool = False,
    ) -> dict:
        if preference not in (None, "block", "less", "more", "favourite"):
            raise ValueError("Unknown preference")
        rows = self._library_cache.directory(role)
        if preference or search:
            term = search.casefold()
            rows = [
                row
                for row in rows
                if (not preference or row["preference"] == preference)
                and term in row["name"].casefold()
            ]
        options = None
        if filter_options:
            options = {
                "artists": sorted(
                    {
                        row["person_id"]: {"id": row["person_id"], "name": row["name"]}
                        for row in rows
                    }.values(),
                    key=lambda row: (row["name"].casefold(), row["id"]),
                ),
                "genres": sorted({tag for row in rows for tag in row["genre_tags"]}),
            }
        rows = LibraryReads.filter_people(
            rows, artists, name_contains, genres, genre_contains, contains
        )
        result = page(rows, limit, offset)
        with self.db.read() as conn:
            waits = LibraryReads.current_waits(self, conn)
        result["items"] = [
            deepcopy(row | {"search_waits": waits.get(row["person_id"], [])})
            if row["role"] == "dj"
            else deepcopy(row)
            for row in result["items"]
        ]
        if options is not None:
            result["filter_options"] = options
        return result

    def _people_recommendations(
        self,
        reads: LibraryReads,
        recommended_at: dict[int, str],
        person_id: int,
        role: str,
        limit: int,
        offset: int,
    ) -> dict:
        tracks = reads.person_tracks[role][person_id]
        with self._library_cache.ranking() as ranker:
            recommendations = ranker.queue(track_ids=tracks)["items"]
            reviewed = sorted(tracks & ranker.corpus.reviewed_ids & recommended_at.keys())
            assessments = ranker.judgements(reviewed)
            for track_id in reviewed:
                scored = ranker.score(track_id, assessments[track_id])
                recommendations.append(
                    scored.as_dict()
                    | {
                        "score": scored.score if scored.recommendation_score is not None else None,
                        "verdict": ranker.corpus.reviews.get(track_id),
                        "owned": ranker.corpus.owned(track_id),
                        "date_added": ranker.corpus.date_added(track_id),
                        "facts": ranker.corpus.facts(track_id),
                        "links": ranker.corpus.links(track_id),
                    }
                )
        recommendations.sort(
            key=lambda item: (
                item["score"] is None,
                -(item["score"] or 0),
                item["track_id"],
            )
        )
        reviewed_at = {
            reads.corpus.identity.representative[row["track_id"]]: row["reviewed_at"]
            for row in reversed(reads.reviews)
        }
        for item in recommendations:
            item["recommended_at"] = recommended_at.get(item["track_id"])
            item["reviewed_at"] = reviewed_at.get(item["track_id"])
        return page([item for item in recommendations if item["recommended_at"]], limit, offset)

    def people_recommendations(
        self, person_id: int, role: str | None = None, limit: int = 50, offset: int = 0
    ) -> dict:
        from crate_digger.db.names import person_id as canonical_person_id

        with self.db.read() as conn:
            person_id = canonical_person_id(conn, person_id)
            reads = self._library_cache.people(conn)
            resolved_role = reads.person_role(person_id, role)
            recommended_at = reads.recommendation_dates(conn)
        return self._people_recommendations(
            reads, recommended_at, person_id, resolved_role, limit, offset
        )

    def people_show(
        self,
        person_id: int,
        role: str | None = None,
        limit: int = 50,
        offset: int = 0,
        *,
        include_recommendations: bool = True,
    ) -> dict:
        from crate_digger.db.names import person_id as canonical_person_id

        with self.db.read() as conn:
            person_id = canonical_person_id(conn, person_id)
            reads = self._library_cache.people(conn)
            result = reads.person(person_id, role, limit, offset)
            recommended_at = reads.recommendation_dates(conn) if include_recommendations else None
            if result["role"] == "dj":
                result["search_waits"] = LibraryReads.current_waits(self, conn)[person_id]
        result["recommendations"] = (
            self._people_recommendations(
                reads, recommended_at, person_id, result["role"], limit, offset
            )
            if include_recommendations and recommended_at is not None
            else None
        )
        providers = {p.name: p for p in self.providers()}
        return (
            result
            | biographies.decorate(
                self.db,
                digs.person(reads.corpus, providers, person_id),
                providers=providers.values(),
            )
            | {
                "biography_pending": any(
                    biographies.pending(
                        self.db, provider, [person_id], providers=providers.values()
                    )
                    for provider in providers.values()
                )
            }
        )

    def tracklists_list(self, limit: int = 20) -> list[dict]:
        with self.db.read() as conn:
            return self.db.tracklists.recent(
                conn, limit, identity=self._library_cache.catalogue(conn).identity
            )

    def feeds_list(self, source: str | None = None, available: bool = False) -> dict:
        """Followed feeds; with available, also every feed the enabled sources offer."""
        with self.db.connect() as conn:
            followed = self.db.feeds.followed(conn, source)
        result: dict = {"followed": followed}
        if available:
            sources = [s for s in self.tracklist_sources(source) if "feeds" in s.capabilities]
            result["available"] = [
                {"source": f.source, "feed": f.id, "label": f.label, "kind": f.kind}
                for s in sources
                for f in s.feeds()
            ]
        return result

    def affinities_show(
        self, person_id: int, operation_id: str | None = None, *, display: bool = False
    ) -> dict:
        from crate_digger.app import affinities

        with self.db.read() as conn:
            return affinities.show(conn, person_id, operation_id, display=display)

    def affinities_set(self, person_id: int, role: str, adjustment: float) -> dict:
        from crate_digger.app import affinities

        return affinities.update(self.db, person_id, role, adjustment=adjustment)

    def affinities_step(
        self,
        person_id: int,
        role: str,
        direction: int,
        operation_id: str | None = None,
        *,
        display: bool = False,
    ) -> dict:
        from crate_digger.app import affinities

        return affinities.update(
            self.db,
            person_id,
            role,
            direction=direction,
            operation_id=operation_id,
            display=display,
        )

    def prefs_list(self, role: str | None = None) -> list[dict]:
        with self.db.connect() as conn:
            return self.db.people.prefs(conn, role)

    def settings_list(self) -> dict:
        with self.db.connect() as conn:
            return self.db.settings.taste(conn).model_dump()

    def runs_list(
        self,
        limit: int = 20,
        *,
        before: int | None = None,
        kind: str | list[str] | None = None,
        status: str | list[str] | None = None,
        integration: str | list[str] | None = None,
        summary: bool = False,
    ) -> list[dict]:
        with self.db.connect() as conn:
            return self.db.runs.recent(
                conn,
                limit,
                before=before,
                kind=kind,
                status=status,
                integration=integration,
                summary=summary,
            )

    def diagnostics_show(self) -> dict:
        """Inspect stored data read-only, including incompatible schemas, without network IO."""
        return inspect_diagnostics(self)

    def runs_show(self, run_id: int) -> dict:
        with self.db.connect() as conn:
            run = self.db.runs.get(conn, run_id)
        if run is None:
            raise KeyError(f"No run {run_id}")
        return run

    def runs_cancel(self, run_id: int) -> dict:
        """Request cancellation of one sign-in, preserving any existing account session."""
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = self.db.runs.get(conn, run_id)
            if run is None:
                raise KeyError(f"No run {run_id}")
            if run["kind"] != "integrations-login":
                raise ValueError("Only sign-in runs can be cancelled.")
            result = run.get("result") or {}
            if run["status"] == "running" and not result.get("login_committed"):
                conn.execute(
                    "UPDATE runs SET result=? WHERE id=?",
                    (json.dumps(result | {"cancel_requested": True}), run_id),
                )
        return self.runs_show(run_id)

    # Writes

    def tracks_review(self, track_id: int, verdict: str) -> dict:
        from crate_digger.app.affinities import trim_review_excess

        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            track = self.db.tracks.get(conn, track_id)
            if not track:
                raise KeyError(f"No track {track_id}")
            slot = "top"
            # A deliberate new review resolves aliases, without rewriting historical events.
            catalogue = self._library_cache.catalogue(conn)
            members = catalogue.identity.members(track_id)
            for member in members:
                if member != track_id:
                    conn.execute("DELETE FROM reviews WHERE track_id = ?", (member,))
            if verdict == "clear":
                self.db.reviews.clear(conn, track_id, queue_slot=slot)
            else:
                self.db.reviews.set(conn, track_id, verdict, queue_slot=slot)
            trim_review_excess(conn, catalogue, track_id, verdict)
            if verdict == "up":
                corpus = copy(catalogue)
                corpus.load_reviews(conn)
                review_id = conn.execute("SELECT MAX(id) FROM review_history").fetchone()[0]
                observations.successful(
                    conn,
                    corpus,
                    track_id,
                    f"review:{review_id}",
                    {
                        "type": "review",
                        "review_id": review_id,
                        "verdict": "up",
                    },
                )
            model = Model.load(conn, self.db, self.ranker_priors()).as_dict()
        return {
            "track_id": track_id,
            "artist": track["artist"],
            "title": track["title"],
            "verdict": verdict,
            "model": model,
        }

    def feeds_follow(self, source: str, feed: str) -> dict:
        """Follow one of the feeds an enabled source offers."""
        [plugin] = self.tracklist_sources(source)
        if "feeds" not in plugin.capabilities:
            raise ValueError(f"{plugin.label} offers no feeds")
        found = next((f for f in plugin.feeds() if f.id == feed), None)
        if found is None:
            raise KeyError(f"{plugin.label} offers no feed {feed!r}; see feeds list --available")
        with self.db.connect() as conn:
            self.db.feeds.follow(conn, source, found.id, found.label, found.kind)
        return self.feeds_list()

    def feeds_unfollow(self, source: str, feed: str) -> dict:
        with self.db.connect() as conn:
            if not self.db.feeds.unfollow(conn, source, feed):
                raise KeyError(f"Not following {source} feed {feed!r}")
        return self.feeds_list()

    def prefs_set(self, name: str, role: str, preference: str) -> list[dict]:
        with self.db.connect() as conn:
            self.db.people.set_pref(conn, name, role, preference)
        return self.prefs_list(role)

    def prefs_remove(self, name: str, role: str) -> list[dict]:
        with self.db.connect() as conn:
            if not self.db.people.clear_pref(conn, name, role):
                raise KeyError(f"No {role} preference for {name}")
        return self.prefs_list(role)

    def settings_set(self, key: str, value: Any) -> dict:
        with self.db.connect() as conn:
            return self.db.settings.set_taste(conn, key, value).model_dump()

    # Long-running tasks, normally started through Runner so each is recorded as a run

    def digs_prepare(
        self,
        source: str | None = None,
        refresh: bool = False,
        progress: Progress | None = None,
        *,
        enqueue_only: bool = False,
        queued_only: bool = False,
        fill_only: bool = False,
    ) -> dict:
        """Cache pending sets and artist images without importing or judging tracks."""
        if not queued_only:
            result = prepared_digs.enqueue(self, source, refresh, fill_only=fill_only)
            if enqueue_only:
                return result
        result = prepared_digs.prepare(self, source, progress)
        state = result["dig"]
        people = [
            person["person_id"]
            for person in state["selectors"]
            if person["included"]
            and not person["removed"]
            and person.get("in_batch")
            and person["status"] == "ready"
            and person["sets"]
        ]
        if people and not state["locked"] and not state["imported"]:
            try:
                result["enrichment"] = artwork.enrich(
                    self,
                    [],
                    progress,
                    match_tracks=False,
                    person_ids=people,
                    missing_only=True,
                )
            except Exception as error:
                result["enrichment"] = {"failed": 1, "error": f"{type(error).__name__}: {error}"}
                if progress:
                    progress("artwork_failed", result["enrichment"])
            result["dig"] = prepared_digs.show(self, state["source"])
        return result

    def digs_start(self, source: str | None = None, progress: Progress | None = None) -> dict:
        """Sync ownership, import exactly the prepared sets and refresh recommendations."""
        state = self.digs_show(source)
        source = (
            state["source"] if state.get("locked") else prepared_digs.reserve_start(self, source)
        )
        try:
            from crate_digger.ranking import refresh

            previous = refresh.begin(self)
            with stage(progress, "collection", "Import collection") as task:
                collection = self.collection_sync(progress=task)
                task.update(tracks=collection.get("owned_tracks", 0))
            with stage(progress, "import", "Import sets") as task:
                fetched = prepared_digs.consume(self, source, progress=task)
                task.update(sets=fetched["tracklists"], tracks=fetched["tracks"])
            result = {"status": "done", "collection": collection, "tracklists": fetched}
            self._refresh_recommendations(
                result, fetched, progress, history=False, previous=previous
            )
            self._record_search_recommendations(fetched, result["queue"])
            prepared_digs.finish(self, source)
            if result["status"] == "done":
                try:
                    prepared_digs.prepare_next(self, source)
                except Exception as error:
                    result["next_dig"] = {"status": "failed", "error": str(error)}
                    if progress:
                        progress("dig_prefetch_failed", {"error": str(error)})
            return result
        finally:
            prepared_digs.release_start(self, source)

    def sync(
        self,
        headed: bool = False,
        dry_run: bool = False,
        progress: Progress | None = None,
        artists: list[str] | None = None,
        source: str | None = None,
        prepare_only: bool = False,
    ) -> dict:
        """Collection sync, then assess suggestions or fetch the reviewed list."""
        artists = requested_artists(artists)
        if prepare_only and artists is not None:
            raise ValueError("Preparing suggestions cannot include an explicit artist list.")
        if source is not None:
            self.tracklist_sources(source)
        if dry_run:
            return {
                "dry_run": True,
                "collection": {
                    source.instance_id: {
                        "label": source.collection_label,
                        "reads": source.describe(),
                    }
                    for source in self.collection_sources()
                },
                "tracklists": self.tracklists_fetch(
                    artists=artists, source=source, dry_run=True, prepare_only=prepare_only
                ),
            }
        notify = progress or (lambda event, payload: None)
        from crate_digger.ranking import refresh

        previous = None if prepare_only else refresh.begin(self)
        notify("step", {"name": "collection sync"})
        with stage(progress, "collection", "Import collection") as task:
            collection = self.collection_sync(progress=task)
            task.update(tracks=collection.get("owned_tracks", 0))
        notify("step", {"name": "tracklists fetch"})
        with stage(progress, "discovery", "Import sets") as task:
            fetched = self.tracklists_fetch(
                artists=artists,
                source=source,
                headed=headed,
                progress=task,
                prepare_only=prepare_only,
            )
            task.status = (
                fetched["status"] if fetched["status"] in {"blocked", "failed"} else "done"
            )
            task.update(sets=fetched.get("tracklists", 0), tracks=fetched.get("tracks", 0))
        result = {"status": fetched["status"], "collection": collection, "tracklists": fetched}
        if prepare_only:
            return result | {"prepared": True}
        partial = any(
            source.get("status") == "failed"
            or any(
                check.get("outcome") in ("error", "failed")
                for key in ("searched", "feeds")
                for check in source.get(key, [])
            )
            for source in fetched.get("sources", {}).values()
        )
        if partial:
            if progress:
                progress(
                    "stage_finished",
                    {"stage_id": "discovery", "name": "Import sets", "status": "failed"},
                )
            result["ranking_skipped"] = (
                "Recommendations were not reassessed because some tracklist searches or feeds failed."
            )
        elif fetched["status"] == "done":
            self._refresh_recommendations(result, fetched, progress, previous=previous)
        return result

    def _refresh_recommendations(self, result, fetched, progress, *, history=True, previous=None):
        from crate_digger.ranking import refresh

        previous = previous or refresh.begin(self)
        with stage(progress, "recommendations", "Update recommendations") as task:
            with self.db.connect() as conn:
                self.db.reviews.refresh_taste(conn)
            ranker = self.ranker(self.judge(progress=task))
            selected, selection = refresh.select(ranker, previous)
            task.update(
                detail=f"Assessing {selection['new']} new tracks and refreshing {selection['existing']} existing tracks",
                refresh=selection,
            )
            snapshot = ranker.assessment_snapshot or {}
            if snapshot.get("sampling"):
                task.update(
                    detail=f"Using {len(snapshot['recordings'])} collection/review examples and up to {ranker.settings.context_history_sessions} listening sessions"
                )
            failed = refresh.assess(ranker, selected, retry_unanswered=True)
            if ranker.judge:
                task.update(
                    done=len(selected), total=len(selected), unit="tracks", scope="candidates"
                )
            selection |= {"refreshed": len(ranker.current_fit_ids), "failed": len(failed)}
            result["model"] = ranker.model.as_dict() | {
                "training": "reused; paid training is explicit"
            }
            queue = self.queue_list(offline=True)
            queue["spend"] = ranker.judge.spend() if ranker.judge else None
            queue.setdefault("assessment", {})["refresh"] = selection
            queue["assessment"].setdefault(
                "deferred", max(0, queue["assessment"].get("withheld", 0) - len(failed))
            )
            result["queue"] = queue
            if history:
                self._record_search_recommendations(fetched, queue)
            task.update(
                detail="Recommendations updated",
                tracks=queue["total"],
                withheld=queue.get("assessment", {}).get("withheld", 0),
                retained=queue.get("assessment", {}).get("retained", 0),
                deferred=queue.get("assessment", {}).get("deferred", 0),
                refresh=selection,
                warning=f"{queue.get('assessment', {}).get('retained', 0):,} tracks use retained assessments."
                if queue.get("assessment", {}).get("retained")
                else "",
            )
            if failed or (queue.get("spend") or {}).get("errors"):
                message = f"{len(failed)} track assessments could not be refreshed. Earlier usable results were kept; retry assessments to finish."
                if not queue.get("assessment", {}).get("ready"):
                    result["status"] = "partial"
                    result["error"] = message
                    task.status = "failed"
                names = [
                    f"{ranker.corpus.tracks[tid]['artist']} — {ranker.corpus.tracks[tid]['title']}"
                    for tid in failed[:3]
                ]
                cause = (
                    "The assessment service could not complete the request."
                    if (queue.get("spend") or {}).get("errors")
                    else "The assessment service returned no usable answer after one retry."
                )
                task.update(
                    detail=f"{selection['refreshed']} of {len(selected)} assessments refreshed; {len(failed)} pending",
                    warning=f"{cause} {'; '.join(names)}{'; …' if len(failed) > 3 else ''}. "
                    f"{queue.get('assessment', {}).get('withheld', 0)} tracks hidden; earlier usable assessments were kept. Retry pending assessments to finish.",
                )
        sets = [
            entry
            for source in fetched.get("sources", {}).values()
            for check in source.get("searched", [])
            for entry in (check.get("sets") or [])
        ]
        sets.extend(
            {"tracklist_id": sid}
            for source in fetched.get("sources", {}).values()
            for sid in source.get("measurement", {}).get("tracklist_ids", [])
        )
        with self.db.read() as conn:
            identity = TrackIdentity.load(conn)
            dig_ids = searches.recommendation_ids(conn, sets, queue["items"], identity)
        result["enrichment"] = artwork.optional(
            self,
            dig_ids,
            progress,
            recheck_track_ids=[item["track_id"] for item in queue["items"][:1000]],
        )
        with self.db.read() as conn:
            corpus = self._library_cache.catalogue(conn)
            top_ids = set(dig_ids[:10])
            result["recommendations"] = [
                item | {"links": corpus.links(item["track_id"])}
                for item in queue["items"]
                if item["track_id"] in top_ids
            ]

        self.prepare_library()

    def _record_search_recommendations(self, fetched, queue):
        search_ids = [
            check["search_id"]
            for details in fetched.get("sources", {}).values()
            for check in details.get("searched", [])
            if "search_id" in check
        ]
        with self.db.connect() as conn:
            searches.recommendations(conn, search_ids, queue["items"], TrackIdentity.load(conn))

    def collection_sync(
        self, collection: str | None = None, progress: Progress | None = None
    ) -> dict:
        sources = self.collection_sources(collection)
        enabled = self.collection_hosts.enabled()
        from crate_digger.genres.collection import admit
        from crate_digger.genres.engine import recompute

        try:
            result = sync_collections(self.db, self.config.library, sources, enabled, progress)
        finally:
            # Successful sources save even when another fails; their owner labels follow suit.
            admit(self)
            genres = recompute(self)
        result["genres"] = genres
        return result

    def tracklists_fetch(
        self,
        artists: list[str] | None = None,
        source: str | None = None,
        headed: bool = False,
        dry_run: bool = False,
        progress: Progress | None = None,
        prepare_only: bool = False,
    ) -> dict:
        sources = self.tracklist_sources(source, headed)
        result = fetch(
            self.db,
            self.config.fetch,
            sources,
            artists,
            progress,
            dry_run,
            prepare_only,
            catalogue=self._library_cache.catalogue,
        )
        if dry_run or prepare_only:
            digs.decorate_plan(self, result)
        return result

    def tracklists_add(
        self,
        url: str | None = None,
        text: str | None = None,
        title: str | None = None,
        progress: Progress | None = None,
    ) -> dict:
        source = None
        if url and not text:
            sources = self.tracklist_sources()
            source = next((s for s in sources if "url" in s.capabilities and s.handles(url)), None)
            if source is None:
                names = ", ".join(s.label for s in sources) or "none"
                raise ValueError(f"No enabled source reads {url}; enabled sources: {names}")
        return manual.add(self.db, url=url, text=text, title=title, source=source)

    def assessments_show(self) -> dict:
        """Read current readiness from cached answers without judging or writes."""
        return self.queue_list(limit=1, offline=True).get("assessment", {})

    def assessments_retry(self, progress: Progress | None = None) -> dict:
        """Retry the last refresh's failed targets without importing or refreshing taste."""
        from crate_digger.ranking import refresh

        with self.db.connect() as conn:
            retry = self.db.settings.get(conn, "assessment_refresh_retry")
        if retry is None:
            # Installs without an incremental dig retain the explicit retry action.
            queue = self.queue_list(progress=progress)
            withheld = queue.get("assessment", {}).get("withheld", 0)
        else:
            ranker = self.ranker(self.judge(progress=progress))
            eligible = {tid for tid in ranker.corpus.candidates() if not ranker.score(tid).excluded}
            selected = [tid for tid in retry if tid in eligible]
            failed = refresh.assess(ranker, selected) if ranker.judge else selected
            queue = self.queue_list(offline=True)
            queue["spend"] = ranker.judge.spend() if ranker.judge else None
            queue["assessment"]["refresh"] = {
                "requested": len(selected),
                "refreshed": len(selected) - len(failed),
                "failed": len(failed),
            }
            withheld = len(failed)
        return {
            "status": "failed" if withheld else "done",
            "queue": queue,
            **(
                {"error": "Some track assessments are still unavailable. You can retry them later."}
                if withheld
                else {}
            ),
        }

    def model_train(self, progress: Progress | None = None) -> dict:
        with self.db.connect() as conn:
            self.db.reviews.refresh_taste(conn)
        judge = self.judge(progress=progress)
        model = self.ranker(judge).train()
        return model | {"spend": judge.spend()}

    def model_eval(self, judge: bool = True, progress: Progress | None = None) -> dict:
        """The evaluation gate; judge=False evaluates code-only signals without the network."""
        judge_ = self.judge(progress=progress) if judge else None
        return evaluate(self.ranker(), judge_, progress)

    def artwork_show(
        self, track_ids: list[int] | None = None, person_ids: list[int] | None = None
    ) -> dict:
        """Read stored images and links for explicit tracks or people without network calls."""
        track_ids, person_ids = track_ids or [], person_ids or []
        self._artwork_ids(track_ids + person_ids)
        with self.db.read() as conn:
            corpus = self._library_cache.catalogue(conn)
        people = set(person_ids)
        for pid in people:
            if pid not in corpus.people:
                raise KeyError(f"No person {pid}")
        items = []
        for tid in dict.fromkeys(track_ids):
            if tid not in corpus.tracks:
                raise KeyError(f"No track {tid}")
            items.append({"track_id": tid, "links": corpus.links(tid)})
            people.update(p for p, _ in corpus.credits.get(tid, []))
            people.update(p for sid in corpus.counted(tid) for p in corpus.curators.get(sid, []))
        providers = {p.name: p for p in self.providers()}
        return {
            "items": items,
            "people": [
                biographies.decorate(
                    self.db, digs.person(corpus, providers, pid), providers=providers.values()
                )
                for pid in sorted(people)
            ],
            "pending": artwork.pending_images(self, corpus, track_ids, people),
        }

    @staticmethod
    def _artwork_ids(track_ids: list[int]) -> None:
        if not 1 <= len(track_ids) <= 200 or any(type(t) is not int or t <= 0 for t in track_ids):
            raise ValueError("Supply between 1 and 200 positive track or person IDs")

    def artwork_enrich(
        self,
        track_ids: list[int] | None = None,
        progress: Progress | None = None,
        person_ids: list[int] | None = None,
    ) -> dict:
        """Fill missing images for selected tracks and people, respecting saved cooldowns."""
        track_ids, person_ids = track_ids or [], person_ids or []
        self._artwork_ids(track_ids + person_ids)
        with self.db.connect() as conn:
            for tid in track_ids:
                if not self.db.tracks.get(conn, tid):
                    raise KeyError(f"No track {tid}")
            for pid in person_ids:
                if not conn.execute("SELECT 1 FROM people WHERE id=?", (pid,)).fetchone():
                    raise KeyError(f"No person {pid}")
        report = artwork.enrich(
            self, list(dict.fromkeys(track_ids)), progress, person_ids=person_ids, missing_only=True
        )
        return {"enrichment": report, "status": "partial" if report["failed"] else "done"}

    def links_match(
        self,
        provider: str | None = None,
        force: bool = False,
        progress: Progress | None = None,
        *,
        track_ids: list[int] | None = None,
        missing_only: bool = False,
    ) -> dict:
        """Link explicit tracks or the cached queue; optionally preserve all existing matches."""
        providers = self.providers(provider)
        if track_ids is not None:
            self._artwork_ids(track_ids)
            with self.db.read() as conn:
                for tid in track_ids:
                    if not self.db.tracks.get(conn, tid):
                        raise KeyError(f"No track {tid}")
        queues = self._queues(providers, progress, offline=True) if track_ids is None else {}
        selected = {}
        for p in providers:
            ids = (
                list(dict.fromkeys(track_ids))
                if track_ids is not None
                else queues[p.config.queue_tracks]
            )
            if track_ids is None and isinstance(p, (ArtworkProvider, TrackArtworkProvider)):
                with self.db.connect() as conn:
                    ids = artwork.backfill_ids(self, ids, conn)
            if missing_only:
                with self.db.read() as conn:
                    identity = TrackIdentity.load(conn)
                    known = self.db.links.for_provider(conn, p.name)
                ids = [
                    tid
                    for tid in ids
                    if not any(
                        member in known and known[member].external_id
                        for member in identity.members(tid)
                    )
                ]
            selected[p.name] = ids
        all_ids = list(dict.fromkeys(tid for ids in selected.values() for tid in ids))
        enrichment = artwork.enrich(
            self,
            all_ids,
            progress,
            providers=providers,
            provider_track_ids=selected,
            force=force,
            categorise_genres=True,
        )
        return {
            "providers": {
                name: report["tracks"] for name, report in enrichment["providers"].items()
            },
            "enrichment": enrichment,
            "status": "partial" if enrichment["failed"] else "done",
        }

    def links_backfill(
        self,
        provider: str,
        track_ids: list[int] | None = None,
        force: bool = False,
        progress: Progress | None = None,
    ) -> dict:
        """Refresh missing media references for explicit IDs or the cached current queue."""
        [target] = self.providers(provider)
        if not isinstance(target, ReferenceResolver):
            raise ValueError(f"{target.label} does not resolve source references")
        ids = (
            list(dict.fromkeys(track_ids))
            if track_ids is not None
            else [
                item["track_id"]
                for item in self.ranker(self.judge(offline=True)).queue(target.config.queue_tracks)[
                    "items"
                ]
            ]
        )
        return references.backfill(self.db, self.tracklist_sources(), target, ids, force, progress)

    def integrations_check(self, kind: str, name: str, progress: Progress | None = None) -> dict:
        """Test one saved connection without syncing or ranking."""
        plugin = REGISTRY.get(kind, name)
        notify = progress or (lambda event, payload: None)
        notify("connection_checking", {"label": plugin.label})
        result = {"kind": kind, "name": name, "label": plugin.label}
        try:
            if not self._enabled(kind, name):
                raise ValueError(f"Enable {plugin.label} before testing its connection.")
            instance = self._plugin(kind, name)
            message = (
                check_connection(self, instance)
                if isinstance(instance, Downloader)
                else instance.check()
            )
            result.update(status="done", message=message)
        except Exception as error:
            message = self.db.runs.redactor.text(str(error))
            result.update(status="failed", message=message, error=message)
        notify("connection_checked", {"label": plugin.label, "message": message})
        return result

    def integrations_login(self, name: str, progress: Progress | None = None) -> dict:
        """Interactive login for an integration that has one; progress receives the steps."""
        notify = progress or (lambda event, payload: None)
        plugins = [
            (kind, plugin)
            for (kind, plugin_name), plugin in REGISTRY.plugins.items()
            if plugin_name == name and "login" in plugin.capabilities
        ]
        if not plugins:
            raise ValueError(f"No integration {name!r} has a login")
        instance = self._plugin(plugins[0][0], name)
        return instance.login(lambda message: notify("login", {"message": message})) | {
            "name": instance.name,
            "label": instance.label,
            "kind": plugins[0][0],
        }

    def _queues(
        self, providers: list[Provider], progress: Progress | None, *, offline: bool = False
    ) -> dict[int, list[int]]:
        """Provider limits take prefixes of the same current ranking."""
        sizes = sorted({p.config.queue_tracks for p in providers})
        if not sizes:
            return {}
        ranker = self.ranker(self.judge(progress=progress, offline=offline))
        ids = [item["track_id"] for item in ranker.queue(max(sizes))["items"]]
        return {size: ids[:size] for size in sizes}

    def _genre_labels(self, result, identity=None):
        from crate_digger.db.identity import TrackIdentity

        with self.db.read() as conn:
            identity = identity or TrackIdentity.load(conn)
            for item in result.get("items", []):
                tid = item.get("track_id", item.get("id"))
                if tid in identity.representative:
                    item["primary_genre"] = self.db.genres.assignment(conn, identity.members(tid))
        return result

    def genres_list(self, *, details: bool = True) -> dict:
        """Read personal genre configuration, optionally with cached evidence and coverage."""
        from crate_digger.genres.catalogue import read

        return read(self, details=details)

    def genres_set(self, resource: str, values: dict, *, details: bool = True) -> dict:
        from crate_digger.genres.catalogue import set_value

        return set_value(self, resource, values, details=details)

    def genres_remove(self, resource: str, values: dict, *, details: bool = True) -> dict:
        from crate_digger.genres.catalogue import set_value

        return set_value(self, resource, values, remove=True, details=details)

    def genres_import(self, profile: dict) -> dict:
        from crate_digger.genres.catalogue import import_profile

        return import_profile(self, profile)

    def genres_recompute(self, progress: Progress | None = None) -> dict:
        """Recompute deterministic genre rules using saved evidence only."""
        from crate_digger.genres.engine import recompute

        return recompute(self, progress=progress)

    def genres_enrich(
        self,
        track_ids: list[int] | None = None,
        limit: int = 200,
        restart: bool = False,
        force: bool = False,
        progress: Progress | None = None,
        visible: bool = False,
    ) -> dict:
        """Bounded enrichment or resume the durable recommendations genre manifest."""
        from crate_digger.genres.enrichment import enrich

        result = enrich(self, track_ids, limit, restart, force, progress, visible=visible)
        if visible:
            from crate_digger.db.identity import TrackIdentity

            with self.db.read() as conn:
                identity = TrackIdentity.load(conn)
                result["items"] = [
                    {
                        "track_id": member,
                        "primary_genre": self.db.genres.assignment(conn, identity.members(tid)),
                    }
                    for tid in dict.fromkeys(identity.representative[t] for t in track_ids or [])
                    for member in identity.members(tid)
                ]
        return result

    def tracks_genre(self, track_id: int, bucket_id: int | None) -> dict:
        from crate_digger.app.connections import BusyError
        from crate_digger.db.identity import TrackIdentity
        from crate_digger.genres.catalogue import detail
        from crate_digger.genres.engine import recompute

        if not self.operation_lock.acquire(blocking=False):
            raise BusyError("Wait for the current operation before changing genres")
        try:
            with self.db.connect() as conn:
                identity = TrackIdentity.load(conn)
                if track_id not in identity.representative:
                    raise KeyError("Track not found")
                self.db.genres.override(conn, identity.members(track_id), bucket_id)
            recompute(self, [track_id])
            return {"track_id": track_id, "primary_genre": detail(self, track_id)}
        finally:
            self.operation_lock.release()

    def downloads_list(
        self,
        tab: str = "on-deck",
        limit: int = 50,
        offset: int = 0,
        search: str = "",
        *,
        artists: list[int] | None = None,
        genres: list[int] | None = None,
        contains: list[str] | None = None,
        outcomes: list[str] | None = None,
        filter_options: bool = False,
    ) -> dict:
        from crate_digger.acquisition.service import listing

        return listing(
            self,
            tab,
            limit,
            offset,
            search,
            artists=artists,
            genres=genres,
            contains=contains,
            outcomes=outcomes,
            filter_options=filter_options,
        )

    def downloads_show(self, job_id: str) -> dict:
        from crate_digger.db import downloads

        with self.db.read() as conn:
            return downloads.get(conn, job_id)

    def downloads_add(self, track_ids: list[int], request_key: str, again: bool = False) -> dict:
        from crate_digger.acquisition.service import add

        return add(self, track_ids, request_key, again)

    def downloads_retry(self, job_id: str, request_key: str) -> dict:
        from crate_digger.acquisition.service import mutate

        return mutate(self, job_id, "retry", request_key)

    def downloads_cancel(self, job_id: str, request_key: str) -> dict:
        from crate_digger.acquisition.service import mutate

        return mutate(self, job_id, "cancel", request_key)
