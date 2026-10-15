"""Core services shared by the CLI, HTTP API and MCP server.

Each public method is named after its CLI path: `sets fetch` is `sets_fetch`, run kind
`sets-fetch` and MCP tool `sets_fetch`.
"""

from __future__ import annotations

from typing import Any

from crate_digger.app.config import AppConfig
from crate_digger.app.progress import Progress
from crate_digger.collection.source import CollectionSource
from crate_digger.collection.sync import sync as sync_collections
from crate_digger.db import Database
from crate_digger.db.traits import Trait
from crate_digger.discovery import manual
from crate_digger.discovery.fetch import fetch
from crate_digger.discovery.source import SetSource, Signal
from crate_digger.integrations import REGISTRY
from crate_digger.judging.backend import JudgeBackend
from crate_digger.judging.judge import Judge
from crate_digger.plugins import Plugin
from crate_digger.providers import links
from crate_digger.providers.provider import PlaylistTarget, Provider
from crate_digger.ranking.evaluation import evaluate
from crate_digger.ranking.scorer import LAST_QUEUE_KEY, Model, Ranker, priors


class Services:
    def __init__(self, config: AppConfig):
        self.config = config
        self.db = Database(config.database.path, config.library.preserved_duos)
        self.db.migrate()

    # Plugins

    def collection_sources(self, only: str | None = None) -> list[CollectionSource]:
        """Enabled collections in config order, or just the one named."""
        enabled = self.config.enabled_collections()
        if only is not None and only not in enabled:
            names = ", ".join(enabled) or "none"
            raise ValueError(f"Collection {only!r} is not enabled; enabled: {names}")
        return [self._collection(name) for name in ([only] if only is not None else enabled)]

    def _collection(self, name: str) -> CollectionSource:
        plugin = REGISTRY.get("collection", name)
        return plugin(self.config.collections[name], self.config.library)  # type: ignore[call-arg]

    def set_sources(self, only: str | None = None, headed: bool = False) -> list[SetSource]:
        """Enabled set sources in config order, or just the one named."""
        enabled = self.config.enabled_sources()
        if only is not None and only not in enabled:
            names = ", ".join(enabled) or "none"
            raise ValueError(f"Source {only!r} is not enabled; enabled: {names}")
        return [self._source(name, headed) for name in ([only] if only is not None else enabled)]

    def _source(self, name: str, headed: bool = False) -> SetSource:
        plugin = REGISTRY.get("source", name)
        config = self.config.sources[name]
        return plugin(config, headed, self.config.library.preserved_duos)  # type: ignore[call-arg]

    def signals(self) -> list[Signal]:
        """Signals of every registered source, so learned features stay stable."""
        return [signal for plugin in REGISTRY.of_kind("source") for signal in plugin.signals]  # type: ignore[attr-defined]

    def ranker(self, judge: Judge | None = None) -> Ranker:
        labels = {
            name: REGISTRY.get("provider", name).label for name in self.config.enabled_providers()
        }
        return Ranker(self.db, judge, signals=self.signals(), providers=labels)

    def ranker_priors(self) -> dict[str, float]:
        return priors(self.signals())

    def providers(self, only: str | None = None) -> list[Provider]:
        """Enabled track providers in config order, or just the one named."""
        enabled = self.config.enabled_providers()
        if only is not None and only not in enabled:
            names = ", ".join(enabled) or "none"
            raise ValueError(f"Provider {only!r} is not enabled; enabled: {names}")
        return [
            self._plugin("provider", name)  # type: ignore[misc]
            for name in ([only] if only is not None else enabled)
        ]

    def _plugin(self, kind: str, name: str) -> Plugin:
        if kind == "collection":
            return self._collection(name)
        if kind == "source":
            return self._source(name)
        if kind == "provider":
            return REGISTRY.get(kind, name)(self.config.providers[name])
        return self.judge_backend(name)

    def _enabled(self, kind: str, name: str) -> bool:
        if kind == "judge":
            return name == self.config.judge.backend
        sections = {
            "collection": self.config.collections,
            "source": self.config.sources,
            "provider": self.config.providers,
        }
        return sections[kind][name].enabled

    def judge_backend(self, name: str | None = None) -> JudgeBackend:
        name = name or self.config.judge.backend
        plugin = REGISTRY.get("judge", name)
        return plugin(self.config.judge.backends[name])  # type: ignore[return-value]

    # Reads

    def integrations_list(self) -> list[dict]:
        """Every registered plugin, whether it is enabled, its capabilities and setup hints."""
        rows = []
        for (kind, name), plugin in REGISTRY.plugins.items():
            enabled = self._enabled(kind, name)
            instance = self._plugin(kind, name)
            rows.append(
                {
                    "kind": kind,
                    "name": name,
                    "label": plugin.label,
                    "enabled": enabled,
                    "capabilities": list(plugin.capabilities),
                    "hints": instance.health() if enabled else [],
                }
            )
        return rows

    def status(self) -> dict:
        with self.db.connect() as conn:
            count = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
            model = Model.load(conn, self.db, self.ranker_priors())
            taste = self.db.settings.taste(conn)
            backend = self.judge_backend()
            ready = backend.available()
            judge = ready if taste.judge_enabled is None else taste.judge_enabled
            status = {
                "owned_tracks": count("SELECT COUNT(*) FROM tracks WHERE owned = 1"),
                "candidates": count(
                    "SELECT COUNT(*) FROM tracks t WHERE owned = 0 AND EXISTS "
                    "(SELECT 1 FROM set_tracks st WHERE st.track_id = t.id) AND NOT EXISTS "
                    "(SELECT 1 FROM reviews r WHERE r.track_id = t.id)"
                ),
                "sets": count("SELECT COUNT(*) FROM sets"),
                "reviews": self.db.reviews.counts(conn),
                "traits": count("SELECT COUNT(*) FROM traits"),
                "model": {
                    "version": model.version,
                    "status": model.status,
                    "trained_at": model.trained_at,
                    "popularity": model.popularity(),
                },
                "judge": {
                    "enabled": judge,
                    "backend": backend.name,
                    "label": backend.label,
                    "ready": ready,
                },
                "notes": taste.notes,
                "last_runs": self.db.runs.recent(conn, 5),
            }
        status["next_steps"] = self._next_steps(status)
        return status

    def _next_steps(self, status: dict) -> list[str]:
        steps = []
        integrations = self.integrations_list()
        source_hints = any(i["hints"] for i in integrations if i["kind"] == "source")
        if (not status["owned_tracks"] or not status["sets"]) and not source_hints:
            steps.append("Run `crate-digger sync` to load your collection and fetch sets.")
        for integration in integrations:
            steps.extend(integration["hints"])
        if status["candidates"] and status["model"]["status"] == "neutral":
            steps.append(
                "Review with `crate-digger queue list` and `crate-digger tracks review ID up`: "
                "learned weights start after 3 thumbs-up and 3 thumbs-down or dismissals."
            )
        return steps

    def judge(
        self, offline: bool = False, persist: bool = True, progress: Progress | None = None
    ) -> Judge:
        backend = self.judge_backend()
        return Judge(
            self.db, backend, offline, persist, workers=backend.max_concurrency, progress=progress
        )

    def queue_list(
        self, limit: int | None = None, intent: str | None = None, progress: Progress | None = None
    ) -> dict:
        judge = self.judge(persist=not intent, progress=progress)
        return self.ranker(judge).queue(limit, intent)

    def tracks_show(self, track_id: int) -> dict:
        return self.ranker(self.judge()).breakdown(track_id)

    def sets_list(self, limit: int = 20) -> list[dict]:
        with self.db.connect() as conn:
            return self.db.sets.recent(conn, limit)

    def prefs_list(self, role: str | None = None) -> list[dict]:
        with self.db.connect() as conn:
            return self.db.people.prefs(conn, role)

    def traits_list(self) -> list[dict]:
        with self.db.connect() as conn:
            return [trait.model_dump() for trait in self.db.traits.all(conn)]

    def settings_list(self) -> dict:
        with self.db.connect() as conn:
            return self.db.settings.taste(conn).model_dump()

    def runs_list(self, limit: int = 20) -> list[dict]:
        with self.db.connect() as conn:
            return self.db.runs.recent(conn, limit)

    def runs_show(self, run_id: int) -> dict:
        with self.db.connect() as conn:
            run = self.db.runs.get(conn, run_id)
        if run is None:
            raise KeyError(f"No run {run_id}")
        return run

    # Writes

    def tracks_review(self, track_id: int, verdict: str) -> dict:
        with self.db.connect() as conn:
            track = self.db.tracks.get(conn, track_id)
            if not track:
                raise KeyError(f"No track {track_id}")
            if verdict == "clear":
                self.db.reviews.clear(conn, track_id)
            else:
                slot = (self.db.settings.get(conn, LAST_QUEUE_KEY) or {}).get(str(track_id))
                self.db.reviews.set(conn, track_id, verdict, queue_slot=slot)
        model = self.ranker(self.judge()).train()
        return {
            "track_id": track_id,
            "artist": track["artist"],
            "title": track["title"],
            "verdict": verdict,
            "model": model,
        }

    def prefs_set(self, name: str, role: str, preference: str) -> list[dict]:
        with self.db.connect() as conn:
            self.db.people.set_pref(conn, name, role, preference)
        return self.prefs_list(role)

    def prefs_remove(self, name: str, role: str) -> list[dict]:
        with self.db.connect() as conn:
            if not self.db.people.clear_pref(conn, name, role):
                raise KeyError(f"No {role} preference for {name}")
        return self.prefs_list(role)

    def traits_set(self, **fields: Any) -> list[dict]:
        trait = Trait.model_validate(fields)
        with self.db.connect() as conn:
            self.db.traits.save(conn, trait)
        return self.traits_list()

    def traits_remove(self, name: str) -> list[dict]:
        with self.db.connect() as conn:
            if not self.db.traits.remove(conn, name):
                raise KeyError(f"No trait {name}")
        return self.traits_list()

    def settings_set(self, key: str, value: Any) -> dict:
        with self.db.connect() as conn:
            return self.db.settings.set_taste(conn, key, value).model_dump()

    # Long-running tasks, normally started through Runner so each is recorded as a run

    def sync(
        self, headed: bool = False, dry_run: bool = False, progress: Progress | None = None
    ) -> dict:
        """Collection sync, then sets fetch."""
        if dry_run:
            return {
                "dry_run": True,
                "collection": {
                    source.name: {"label": source.label, "reads": source.describe()}
                    for source in self.collection_sources()
                },
                "sets": self.sets_fetch(dry_run=True),
            }
        notify = progress or (lambda event, payload: None)
        notify("step", {"name": "collection sync"})
        collection = self.collection_sync(progress=progress)
        notify("step", {"name": "sets fetch"})
        fetched = self.sets_fetch(headed=headed, progress=progress)
        return {"status": fetched["status"], "collection": collection, "sets": fetched}

    def collection_sync(
        self, collection: str | None = None, progress: Progress | None = None
    ) -> dict:
        sources = self.collection_sources(collection)
        enabled = self.config.enabled_collections()
        return sync_collections(self.db, self.config.library, sources, enabled, progress)

    def sets_fetch(
        self,
        artists: list[str] | None = None,
        source: str | None = None,
        headed: bool = False,
        dry_run: bool = False,
        progress: Progress | None = None,
    ) -> dict:
        sources = self.set_sources(source, headed)
        return fetch(self.db, self.config.fetch, sources, artists, progress, dry_run)

    def sets_add(
        self,
        url: str | None = None,
        text: str | None = None,
        title: str | None = None,
        progress: Progress | None = None,
    ) -> dict:
        source = None
        if url and not text:
            sources = self.set_sources()
            source = next((s for s in sources if s.handles(url)), None)
            if source is None:
                names = ", ".join(s.label for s in sources) or "none"
                raise ValueError(f"No enabled source reads {url}; enabled sources: {names}")
        return manual.add(self.db, url=url, text=text, title=title, source=source)

    def model_train(self, progress: Progress | None = None) -> dict:
        judge = self.judge(progress=progress)
        model = self.ranker(judge).train()
        return model | {"spend": judge.spend()}

    def model_eval(self, judge: bool = True, progress: Progress | None = None) -> dict:
        """The evaluation gate; judge=False evaluates code-only signals without the network."""
        judge_ = self.judge(progress=progress) if judge else None
        return evaluate(self.ranker(), judge_, progress)

    def links_match(
        self, provider: str | None = None, force: bool = False, progress: Progress | None = None
    ) -> dict:
        """Link the top of the queue to each enabled provider (or just one)."""
        providers = self.providers(provider)
        track_ids = self._queue_ids(providers, progress)
        duos = self.config.library.preserved_duos
        return {
            "providers": {
                p.name: links.match(
                    self.db, p, track_ids[: p.config.queue_tracks], force, duos, progress
                )
                for p in providers
            }
        }

    def playlist_sync(
        self, provider: str | None = None, dry_run: bool = False, progress: Progress | None = None
    ) -> dict:
        """Set each provider playlist to the top of the queue; a dry run neither searches nor
        changes anything."""
        targets = [p for p in self.providers(provider) if isinstance(p, PlaylistTarget)]
        if provider and not targets:
            raise ValueError(f"{self.providers(provider)[0].label} has no playlist")
        track_ids = self._queue_ids(targets, progress)
        duos = self.config.library.preserved_duos
        results = {}
        for target in targets:
            top = track_ids[: target.config.queue_tracks]
            matched = None if dry_run else links.match(self.db, target, top, False, duos, progress)
            synced = links.sync_playlist(self.db, target, top, dry_run, progress)
            results[target.name] = synced | {"matched": matched}
        return {"providers": results}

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
        return instance.login(lambda message: notify("login", {"message": message}))

    def _queue_ids(self, providers: list[Provider], progress: Progress | None) -> list[int]:
        if not providers:
            return []
        size = max(p.config.queue_tracks for p in providers)
        items = self.ranker(self.judge(progress=progress)).queue(size)["items"]
        return [item["track_id"] for item in items]
