"""Core services shared by the CLI, HTTP API and MCP server."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from crate_digger.anchors import select_anchors
from crate_digger.collection import sync_collection
from crate_digger.config import AppConfig
from crate_digger.db import Database
from crate_digger.db.traits import Trait
from crate_digger.decisions import DecisionsClient, Judge
from crate_digger.evaluation import evaluate
from crate_digger.harvest import TracklistsSource, harvest, import_set
from crate_digger.ranking import LAST_QUEUE_KEY, Model, Ranker
from crate_digger.tidal import Tidal
from crate_digger.v1_import import import_v1

Progress = Callable[[str, dict[str, Any]], None]


class Services:
    def __init__(self, config: AppConfig):
        self.config = config
        self.db = Database(config.database.path)
        self.db.migrate()

    # Reads

    def status(self) -> dict:
        with self.db.connect() as conn:
            count = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
            model = Model.load(conn, self.db)
            taste = self.db.settings.taste(conn)
            has_key = bool(self.config.decisions.api_key.read())
            decisions = has_key if taste.decisions_enabled is None else taste.decisions_enabled
            status = {
                "owned_tracks": count("SELECT COUNT(*) FROM tracks WHERE owned = 1"),
                "candidates": count(
                    "SELECT COUNT(*) FROM tracks t WHERE owned = 0 AND EXISTS "
                    "(SELECT 1 FROM set_tracks st WHERE st.track_id = t.id) AND NOT EXISTS "
                    "(SELECT 1 FROM reviews r WHERE r.track_id = t.id)"
                ),
                "sets": count("SELECT COUNT(*) FROM sets"),
                "reviews": self.db.reviews.counts(conn),
                "v2_reviews": count("SELECT COUNT(*) FROM reviews WHERE source != 'v1'"),
                "traits": count("SELECT COUNT(*) FROM traits"),
                "model": {
                    "version": model.version,
                    "status": model.status,
                    "trained_at": model.trained_at,
                    "popularity_direction": model.popularity_direction(),
                },
                "decisions": {"enabled": decisions, "api_key": has_key},
                "notes": taste.notes,
                "last_runs": self.db.runs.recent(conn, 5),
            }
        status["next_steps"] = self._next_steps(status)
        return status

    def _next_steps(self, status: dict) -> list[str]:
        steps = []
        if not status["owned_tracks"]:
            steps.append("Run `crate-digger sync` to load your collection.")
        if not status["sets"]:
            profile = self.config.tracklists_1001.user_data_dir
            fresh = not (profile and profile.is_dir() and any(profile.iterdir()))
            steps.append(
                "Run `crate-digger harvest --interactive` once to set up the browser profile."
                if fresh
                else "Run `crate-digger harvest` to find sets."
            )
        if not status["decisions"]["api_key"]:
            steps.append(
                f"Set {self.config.decisions.api_key.env} so fit can rank tracks; without it "
                "the queue only reflects freshness and preferences."
            )
        if status["candidates"] and status["model"]["status"] == "neutral":
            steps.append(
                "Review queue tracks: learned weights start after 3 thumbs-up and 3 "
                "thumbs-down or dismissals."
            )
        if not self.config.tidal.session_path.exists():
            steps.append("Run `crate-digger tidal-login` to sync the review playlist.")
        return steps

    def judge(self, offline: bool = False, persist: bool = True) -> Judge:
        client = DecisionsClient(self.config.decisions)
        return Judge(
            self.db, client, offline, persist, workers=self.config.decisions.max_concurrency
        )

    def queue(self, size: int | None = None, intent: str | None = None) -> dict:
        return Ranker(self.db, self.judge(persist=not intent)).queue(size, intent)

    def explain(self, track_id: int) -> dict:
        return Ranker(self.db, self.judge()).explain(track_id)

    def anchors(self, limit: int = 20) -> list[dict]:
        with self.db.connect() as conn:
            settings = self.db.settings.taste(conn)
            return select_anchors(conn, self.config.tracklists_1001, settings, limit)

    def reviews(self) -> list[dict]:
        with self.db.connect() as conn:
            return self.db.reviews.all(conn)

    def prefs(self, role: str | None = None) -> list[dict]:
        with self.db.connect() as conn:
            return self.db.people.prefs(conn, role)

    def traits(self) -> list[dict]:
        with self.db.connect() as conn:
            return [trait.model_dump() for trait in self.db.traits.all(conn)]

    def settings(self) -> dict:
        with self.db.connect() as conn:
            return self.db.settings.taste(conn).model_dump()

    def runs(self, limit: int = 20) -> list[dict]:
        with self.db.connect() as conn:
            return self.db.runs.recent(conn, limit)

    def run(self, run_id: int) -> dict | None:
        with self.db.connect() as conn:
            return self.db.runs.get(conn, run_id)

    # Writes

    def review(self, track_id: int, verdict: str) -> dict:
        with self.db.connect() as conn:
            if not self.db.tracks.get(conn, track_id):
                raise KeyError(f"No track {track_id}")
            if verdict == "clear":
                self.db.reviews.clear(conn, track_id)
            else:
                slot = (self.db.settings.get(conn, LAST_QUEUE_KEY) or {}).get(str(track_id))
                self.db.reviews.set(conn, track_id, verdict, queue_slot=slot)
        model = Ranker(self.db, self.judge()).train()
        return {"track_id": track_id, "verdict": verdict, "model": model}

    def set_pref(self, name: str, role: str, preference: str) -> list[dict]:
        with self.db.connect() as conn:
            self.db.people.set_pref(conn, name, role, preference)
        return self.prefs(role)

    def clear_pref(self, name: str, role: str) -> list[dict]:
        with self.db.connect() as conn:
            if not self.db.people.clear_pref(conn, name, role):
                raise KeyError(f"No {role} preference for {name}")
        return self.prefs(role)

    def save_trait(self, **fields: Any) -> list[dict]:
        trait = Trait.model_validate(fields)
        with self.db.connect() as conn:
            self.db.traits.save(conn, trait)
        return self.traits()

    def remove_trait(self, name: str) -> list[dict]:
        with self.db.connect() as conn:
            if not self.db.traits.remove(conn, name):
                raise KeyError(f"No trait {name}")
        return self.traits()

    def set_setting(self, key: str, value: Any) -> dict:
        with self.db.connect() as conn:
            return self.db.settings.set_taste(conn, key, value).model_dump()

    # Long-running tasks, normally run through Jobs

    def sync_collection(self, scan: bool = True, **_: Any) -> dict:
        return sync_collection(self.config, self.db, scan=scan)

    def harvest(
        self,
        anchors: list[str] | None = None,
        interactive: bool = False,
        progress: Progress | None = None,
        **_: Any,
    ) -> dict:
        source = TracklistsSource(self.config, interactive=interactive)
        return harvest(self.config, self.db, source, anchors, progress)

    def import_set(
        self, url: str | None = None, text: str | None = None, title: str | None = None, **_: Any
    ) -> dict:
        source = TracklistsSource(self.config) if url and "1001tracklists.com" in url else None
        return import_set(self.db, url=url, text=text, title=title, source=source)

    def import_v1(self, path: str, **_: Any) -> dict:
        result = import_v1(self.db, Path(path))
        model = Ranker(self.db, self.judge(offline=True)).train()
        return result | {"model": {key: model[key] for key in ("version", "status", "weights")}}

    def train(self, **_: Any) -> dict:
        judge = self.judge()
        model = Ranker(self.db, judge).train()
        return model | {"spend": judge.spend()}

    def evaluate(self, decisions: bool = True, **_: Any) -> dict:
        return evaluate(self.db, self.judge() if decisions else None)

    def tidal_lookup(self, size: int | None = None, force: bool = False, **_: Any) -> dict:
        size = size or self.config.tidal.playlist_max_tracks
        items = Ranker(self.db, self.judge()).queue(size)["items"]
        return Tidal(self.config.tidal).lookup(self.db, [i["track_id"] for i in items], force)

    def sync_tidal(self, dry_run: bool = False, **_: Any) -> dict:
        size = self.config.tidal.playlist_max_tracks
        tidal = Tidal(self.config.tidal)
        track_ids = [i["track_id"] for i in Ranker(self.db, self.judge()).queue(size)["items"]]
        lookup = tidal.lookup(self.db, track_ids) if not dry_run else None
        return tidal.sync(self.db, track_ids, dry_run) | {"lookup": lookup}

    def tidal_login(self, progress: Progress | None = None, **_: Any) -> dict:
        def notify(message: str) -> None:
            print(message, flush=True)
            if progress:
                progress("login", {"message": message})

        return Tidal(self.config.tidal).login(notify)


class BusyError(RuntimeError):
    pass


class Jobs:
    """Runs long tasks one at a time, recording each in the runs table.

    A result with status 'blocked' marks the run blocked; exceptions mark it failed.
    """

    KINDS = {
        "sync": "sync_collection",
        "harvest": "harvest",
        "import-set": "import_set",
        "import-v1": "import_v1",
        "train": "train",
        "eval": "evaluate",
        "tidal-lookup": "tidal_lookup",
        "sync-tidal": "sync_tidal",
        "tidal-login": "tidal_login",
    }

    def __init__(self, services: Services):
        self.services = services
        self._lock = threading.Lock()
        self.current: dict[str, Any] | None = None
        with services.db.connect() as conn:
            services.db.runs.fail_interrupted(conn)

    def run(self, kind: str, params: dict[str, Any], progress: Progress | None = None) -> dict:
        """Run a job synchronously and return its run record."""
        if kind not in self.KINDS:
            raise ValueError(f"Unknown job {kind!r}; choose from {sorted(self.KINDS)}")
        if not self._lock.acquire(blocking=False):
            raise BusyError(f"Job {self.current and self.current['id']} is still running")
        try:
            return self._execute(kind, params, progress)
        finally:
            self.current = None
            self._lock.release()

    def submit(self, kind: str, params: dict[str, Any]) -> dict:
        """Start a job in the background and return its run record immediately."""
        if kind not in self.KINDS:
            raise ValueError(f"Unknown job {kind!r}; choose from {sorted(self.KINDS)}")
        if not self._lock.acquire(blocking=False):
            raise BusyError(f"Job {self.current and self.current['id']} is still running")
        started = threading.Event()
        run_ids: list[int] = []

        def on_start(run_id: int) -> None:
            run_ids.append(run_id)
            started.set()

        def target() -> None:
            try:
                self._execute(kind, params, None, on_start)
            finally:
                self.current = None
                self._lock.release()
                started.set()

        threading.Thread(target=target, name=f"job-{kind}", daemon=True).start()
        started.wait()
        if not run_ids:
            raise RuntimeError(f"Job {kind} failed to start")
        return self.services.run(run_ids[0]) or {}

    def _execute(
        self,
        kind: str,
        params: dict[str, Any],
        progress: Progress | None,
        on_start: Callable[[int], None] | None = None,
    ) -> dict:
        db = self.services.db
        with db.connect() as conn:
            run_id = db.runs.start(conn, kind, params)
        events: list[dict[str, Any]] = []
        self.current = {"id": run_id, "kind": kind, "events": events}
        if on_start:
            on_start(run_id)

        def record(event: str, payload: dict[str, Any]) -> None:
            clean = {k: v for k, v in payload.items() if isinstance(v, str | int | float | bool)}
            events.append({"event": event} | clean)
            del events[:-50]
            if progress:
                progress(event, payload)

        try:
            result = getattr(self.services, self.KINDS[kind])(**params, progress=record)
            status = "blocked" if result.get("status") == "blocked" else "done"
            with db.connect() as conn:
                db.runs.finish(conn, run_id, status, result)
        except Exception as error:
            with db.connect() as conn:
                db.runs.finish(conn, run_id, "failed", error=f"{type(error).__name__}: {error}")
        return self.services.run(run_id) or {}

    def status(self, run_id: int) -> dict | None:
        run = self.services.run(run_id)
        if run and self.current and self.current["id"] == run_id:
            run["events"] = list(self.current["events"])
        return run
