"""Core services shared by the CLI, HTTP API and MCP server.

Each public method is named after its CLI path: `sets fetch` is `sets_fetch`, run kind
`sets-fetch` and MCP tool `sets_fetch`.
"""

from __future__ import annotations

import inspect
import threading
import time
from collections.abc import Callable
from typing import Any

from crate_digger import sets
from crate_digger.collection import sync_collection
from crate_digger.config import AppConfig
from crate_digger.db import Database
from crate_digger.db.traits import Trait
from crate_digger.decisions import DecisionsClient, Judge
from crate_digger.evaluation import evaluate
from crate_digger.progress import Progress, describe
from crate_digger.ranking import LAST_QUEUE_KEY, Model, Ranker
from crate_digger.tidal import Tidal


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
        if not status["owned_tracks"] or not status["sets"]:
            profile = self.config.tracklists_1001.user_data_dir
            fresh = not (profile and profile.is_dir() and any(profile.iterdir()))
            steps.append(
                "Run `crate-digger sync --headed` once: it loads your collection, then searches "
                "1001tracklists in a visible browser where you can solve any challenge."
                if fresh
                else "Run `crate-digger sync` to load your collection and fetch sets."
            )
        if not status["decisions"]["api_key"]:
            key = self.config.decisions.api_key
            steps.append(
                f"Set {key.sources()} so fit can rank tracks; "
                "without it the queue only reflects freshness and preferences."
            )
        if status["candidates"] and status["model"]["status"] == "neutral":
            steps.append(
                "Review with `crate-digger queue list` and `crate-digger tracks review ID up`: "
                "learned weights start after 3 thumbs-up and 3 thumbs-down or dismissals."
            )
        if not self.config.tidal.session_path.exists():
            steps.append("Run `crate-digger tidal login` to sync the review playlist.")
        return steps

    def judge(
        self, offline: bool = False, persist: bool = True, progress: Progress | None = None
    ) -> Judge:
        client = DecisionsClient(self.config.decisions)
        return Judge(
            self.db,
            client,
            offline,
            persist,
            workers=self.config.decisions.max_concurrency,
            progress=progress,
        )

    def queue_list(
        self, limit: int | None = None, intent: str | None = None, progress: Progress | None = None
    ) -> dict:
        judge = self.judge(persist=not intent, progress=progress)
        return Ranker(self.db, judge).queue(limit, intent)

    def tracks_show(self, track_id: int) -> dict:
        return Ranker(self.db, self.judge()).breakdown(track_id)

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
        model = Ranker(self.db, self.judge()).train()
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
                    "rekordbox_dir": str(self.config.rekordbox.db_dir),
                    "rekordbox_xml": str(self.config.rekordbox.xml_path),
                    "music_path": str(self.config.library.music_path),
                },
                "sets": self.sets_fetch(dry_run=True),
            }
        notify = progress or (lambda event, payload: None)
        notify("step", {"name": "collection sync"})
        collection = self.collection_sync(progress)
        notify("step", {"name": "sets fetch"})
        fetched = self.sets_fetch(headed=headed, progress=progress)
        return {"status": fetched["status"], "collection": collection, "sets": fetched}

    def collection_sync(self, progress: Progress | None = None) -> dict:
        return sync_collection(self.config, self.db, progress=progress)

    def sets_fetch(
        self,
        artists: list[str] | None = None,
        headed: bool = False,
        dry_run: bool = False,
        progress: Progress | None = None,
    ) -> dict:
        source = sets.TracklistsSource(self.config, headed=headed)
        return sets.fetch(self.config, self.db, source, artists, progress, dry_run)

    def sets_add(
        self,
        url: str | None = None,
        text: str | None = None,
        title: str | None = None,
        progress: Progress | None = None,
    ) -> dict:
        is_tracklist = bool(url and "1001tracklists.com" in url)
        source = sets.TracklistsSource(self.config) if is_tracklist else None
        return sets.add(self.db, url=url, text=text, title=title, source=source)

    def model_train(self, progress: Progress | None = None) -> dict:
        judge = self.judge(progress=progress)
        model = Ranker(self.db, judge).train()
        return model | {"spend": judge.spend()}

    def model_eval(self, decisions: bool = True, progress: Progress | None = None) -> dict:
        judge = self.judge(progress=progress) if decisions else None
        return evaluate(self.db, judge, progress)

    def tidal_match(self, force: bool = False, progress: Progress | None = None) -> dict:
        size = self.config.tidal.playlist_max_tracks
        items = Ranker(self.db, self.judge(progress=progress)).queue(size)["items"]
        track_ids = [item["track_id"] for item in items]
        return Tidal(self.config.tidal).match(self.db, track_ids, force, progress)

    def tidal_sync(self, dry_run: bool = False, progress: Progress | None = None) -> dict:
        size = self.config.tidal.playlist_max_tracks
        tidal = Tidal(self.config.tidal)
        items = Ranker(self.db, self.judge(progress=progress)).queue(size)["items"]
        track_ids = [item["track_id"] for item in items]
        matched = None if dry_run else tidal.match(self.db, track_ids, progress=progress)
        return tidal.sync(self.db, track_ids, dry_run, progress) | {"matched": matched}

    def tidal_login(self, progress: Progress | None = None) -> dict:
        notify = progress or (lambda event, payload: None)
        return Tidal(self.config.tidal).login(lambda message: notify("login", {"message": message}))


class BusyError(RuntimeError):
    pass


class Runner:
    """Runs long tasks one at a time, recording each in the runs table.

    A result with status 'blocked' marks the run blocked; exceptions mark it failed. Progress
    events of recent runs are kept in memory so `runs_show` can report them while a run is live.
    """

    KINDS = (
        "sync",
        "collection-sync",
        "sets-fetch",
        "sets-add",
        "model-train",
        "model-eval",
        "tidal-login",
        "tidal-match",
        "tidal-sync",
    )
    KEPT_RUNS = 10
    KEPT_EVENTS = 200

    def __init__(self, services: Services):
        self.services = services
        self._lock = threading.Lock()
        self.current: int | None = None
        self.events: dict[int, list[dict[str, Any]]] = {}
        with services.db.connect() as conn:
            services.db.runs.fail_interrupted(conn)

    def _method(self, kind: str, params: dict[str, Any]) -> Callable[..., dict]:
        if kind not in self.KINDS:
            raise ValueError(f"Unknown run kind {kind!r}; choose from {', '.join(self.KINDS)}")
        method = getattr(self.services, kind.replace("-", "_"))
        allowed = set(inspect.signature(method).parameters) - {"progress"}
        unknown = set(params) - allowed
        if unknown:
            raise ValueError(f"Unknown parameters for {kind}: {', '.join(sorted(unknown))}")
        return method

    def _acquire(self) -> None:
        if not self._lock.acquire(blocking=False):
            raise BusyError(f"Run {self.current} is still running")

    def run(self, kind: str, params: dict[str, Any], progress: Progress | None = None) -> dict:
        """Run synchronously and return the run record."""
        method = self._method(kind, params)
        self._acquire()
        try:
            return self._execute(kind, method, params, progress)
        finally:
            self.current = None
            self._lock.release()

    def submit(self, kind: str, params: dict[str, Any]) -> dict:
        """Start a run in the background and return its record immediately."""
        method = self._method(kind, params)
        self._acquire()
        started = threading.Event()
        run_ids: list[int] = []

        def on_start(run_id: int) -> None:
            run_ids.append(run_id)
            started.set()

        def target() -> None:
            try:
                self._execute(kind, method, params, None, on_start)
            finally:
                self.current = None
                self._lock.release()
                started.set()

        threading.Thread(target=target, name=f"run-{kind}", daemon=True).start()
        started.wait()
        if not run_ids:
            raise RuntimeError(f"Run {kind} failed to start")
        return self.show(run_ids[0])

    def _execute(
        self,
        kind: str,
        method: Callable[..., dict],
        params: dict[str, Any],
        progress: Progress | None,
        on_start: Callable[[int], None] | None = None,
    ) -> dict:
        db = self.services.db
        with db.connect() as conn:
            run_id = db.runs.start(conn, kind, params)
        events: list[dict[str, Any]] = []
        self.events[run_id] = events
        for old in list(self.events)[: -self.KEPT_RUNS]:
            del self.events[old]
        self.current = run_id
        if on_start:
            on_start(run_id)
        started = time.monotonic()

        def record(event: str, payload: dict[str, Any]) -> None:
            clean = {k: v for k, v in payload.items() if isinstance(v, str | int | float | bool)}
            elapsed = round(time.monotonic() - started, 1)
            line = describe(event, payload)
            events.append({"event": event, "elapsed": elapsed, "line": line} | clean)
            del events[: -self.KEPT_EVENTS]
            if progress:
                progress(event, payload)

        try:
            result = method(**params, progress=record)
            status = "blocked" if result.get("status") == "blocked" else "done"
            with db.connect() as conn:
                db.runs.finish(conn, run_id, status, result)
        except Exception as error:
            with db.connect() as conn:
                db.runs.finish(conn, run_id, "failed", error=f"{type(error).__name__}: {error}")
        return self.show(run_id)

    def show(self, run_id: int) -> dict:
        """The run record, with its progress events when this process ran it."""
        run = self.services.runs_show(run_id)
        if run_id in self.events:
            run["events"] = list(self.events[run_id])
        return run
