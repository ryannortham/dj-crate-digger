"""Runs long tasks one at a time, each recorded as a run."""

from __future__ import annotations

import inspect
import threading
import time
from collections.abc import Callable
from typing import Any

from crate_digger.app.progress import Progress, describe
from crate_digger.app.services import Services


class BusyError(RuntimeError):
    pass


class Runner:
    """Runs long tasks one at a time, recording each in the runs table.

    A result with status 'blocked' marks the run blocked; exceptions mark it failed. Progress
    events of recent runs are kept in memory so `runs_show` can report them while a run is live.
    """

    KINDS = (
        "identity-repair",
        "sync",
        "collection-sync",
        "tracklists-fetch",
        "tracklists-add",
        "crates-create",
        "model-train",
        "model-eval",
        "links-match",
        "links-backfill",
        "playlist-sync",
        "integrations-login",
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
            status = (
                "blocked"
                if result.get("status") == "blocked"
                else "failed"
                if result.get("status") in ("partial", "failed")
                else "done"
            )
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
