"""Runs long tasks one at a time, each recorded as a run."""

from __future__ import annotations

import inspect
import re
import threading
import time
from collections.abc import Callable
from string import Formatter
from typing import Any

from crate_digger.app.connections import BusyError
from crate_digger.app.progress import LINES, Progress, describe
from crate_digger.app.services import Services
from crate_digger.db.outcomes import CURRENT_RUN
from crate_digger.judging.judge import OPERATION_FAILURES


def _failure_reasons(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"error", "reason"} and isinstance(item, str) and item:
                yield item
            elif isinstance(item, dict | list):
                yield from _failure_reasons(item)
    elif isinstance(value, list):
        for item in value:
            yield from _failure_reasons(item)


class Runner:
    """Runs long tasks one at a time, recording each in the runs table.

    A result with status 'blocked' marks the run blocked; exceptions mark it failed. Redacted
    progress is stored under the run ID. Only active device-login instructions are transient.
    """

    KINDS = (
        "identity-repair",
        "sync",
        "collection-sync",
        "tracklists-fetch",
        "tracklists-add",
        "model-train",
        "model-eval",
        "links-match",
        "artwork-enrich",
        "links-backfill",
        "integrations-login",
        "integrations-check",
    )

    def __init__(self, services: Services, secrets: tuple[str, ...] = ()):
        self.services = services
        self._lock = services.operation_lock
        self.current: int | None = None
        self._event_lock = threading.Lock()
        self._login: dict[int, dict] = {}
        services.db.runs.redactor.secrets.update(filter(None, secrets))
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
        self.current = run_id
        if on_start:
            on_start(run_id)
        started = time.monotonic()

        def record(event: str, payload: dict[str, Any]) -> None:
            fields = {
                name for _, name, _, _ in Formatter().parse(LINES.get(event, "")) if name
            } or {
                "count",
                "done",
                "total",
                "outcome",
                "reason",
                "error",
                "label",
                "name",
                "track_id",
                "tracks",
                "url",
            }
            redactor = db.runs.redactor
            clean = {
                k: redactor.text(v, 512) if isinstance(v, str) else v
                for k, v in payload.items()
                if k in fields and isinstance(v, str | int | float | bool)
            }
            if event == "login":
                redactor.secrets.update(
                    re.findall(r"\bcode\s+([\w-]+)", str(payload.get("message", "")), re.I)
                )
                clean = {"message": "Account connection requested; use the current login session."}
            with self._event_lock, db.connect() as conn:
                elapsed = round(time.monotonic() - started, 3)
                conn.execute("BEGIN IMMEDIATE")
                saved = db.runs.record(conn, run_id, event, elapsed, describe(event, clean), clean)
            if event == "login":
                self._login[run_id] = saved | {
                    "message": payload.get("message", ""),
                    "line": describe(event, payload),
                }
            if progress:
                progress(event, payload if event == "login" else clean)

        try:
            record("run_started", {})
            token = CURRENT_RUN.set(run_id)
            judge_token = OPERATION_FAILURES.set({})
            try:
                result = method(**params, progress=record)
            finally:
                CURRENT_RUN.reset(token)
                OPERATION_FAILURES.reset(judge_token)
            status = (
                "blocked"
                if result.get("status") == "blocked"
                else "failed"
                if result.get("status") in ("partial", "failed")
                else "done"
            )
            error = None
            if status == "failed":
                reasons = list(dict.fromkeys(_failure_reasons(result)))
                error = (
                    "; ".join(reasons[:3])
                    or "Task reported incomplete results; inspect the saved run result."
                )
                record("run_failed", {"error": error})
            else:
                record("run_finished", {"status": status})
            with db.connect() as conn:
                db.runs.finish(conn, run_id, status, result, error)
        except Exception as error:
            record("run_failed", {"error": f"{type(error).__name__}: {error}"})
            with db.connect() as conn:
                db.runs.finish(conn, run_id, "failed", error=f"{type(error).__name__}: {error}")
        finally:
            self._login.pop(run_id, None)
        return self.show(run_id)

    def show(self, run_id: int) -> dict:
        """Stored events survive restart; a running login may overlay transient instructions."""
        run = self.services.runs_show(run_id)
        if run["status"] == "running" and run_id in self._login:
            run["events"] = [
                self._login[run_id] if e["sequence"] == self._login[run_id]["sequence"] else e
                for e in run["events"]
            ]
        return run
