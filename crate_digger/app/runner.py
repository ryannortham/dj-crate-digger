"""Serialised library tasks, overlapping next-set caching and independent connection runs."""

from __future__ import annotations

import inspect
import re
import threading
import time
from collections.abc import Callable
from string import Formatter
from typing import Any

from crate_digger.app import prepared_digs
from crate_digger.app.connections import BusyError
from crate_digger.app.login_control import CURRENT_LOGIN, LoginCancelled, LoginControl
from crate_digger.app.progress import LINES, Progress, describe
from crate_digger.app.services import Services
from crate_digger.db.digs import pending_sources
from crate_digger.db.outcomes import CURRENT_RUN
from crate_digger.judging.judge import OPERATION_FAILURES


def _failure_reasons(value):
    if isinstance(value, dict):
        for key, item in value.items():
            failure = key == "error" or (
                key == "reason" and value.get("status") in {"failed", "partial", "blocked"}
            )
            if failure and isinstance(item, str) and item:
                yield item
            elif isinstance(item, dict | list):
                yield from _failure_reasons(item)
    elif isinstance(value, list):
        for item in value:
            yield from _failure_reasons(item)


class Runner:
    """Serialises library tasks; sign-in and checks lock only their own integration.

    A result with status 'blocked' marks the run blocked; exceptions mark it failed. Redacted
    progress is stored under the run ID. Only active device-login instructions are transient.
    Next-batch source caching can overlap an imported dig's assessment and enrichment.
    """

    KINDS = (
        "identity-repair",
        "sync",
        "collection-sync",
        "tracklists-fetch",
        "tracklists-add",
        "model-train",
        "assessments-retry",
        "model-eval",
        "genres-enrich",
        "genres-recompute",
        "links-match",
        "artwork-enrich",
        "links-backfill",
        "integrations-login",
        "integrations-check",
        "digs-prepare",
        "digs-start",
    )
    CONNECTION_KINDS = ("integrations-login", "integrations-check")

    def __init__(self, services: Services, secrets: tuple[str, ...] = ()):
        self.services = services
        self._lock = services.operation_lock
        self.current: int | None = None
        self._event_lock = threading.Lock()
        self._update_condition = threading.Condition()
        self._run_versions: dict[int, int] = {}
        self._login: dict[int, dict] = {}
        self._dig_lock = threading.Lock()
        self._dig_thread: threading.Thread | None = None
        self._dig_prefetch: threading.Thread | None = None
        services.db.runs.redactor.secrets.update(filter(None, secrets))
        with services.db.connect() as conn:
            services.db.runs.fail_interrupted(conn)
            conn.execute("UPDATE dig_selectors SET status='queued' WHERE status='preparing'")
            conn.execute("UPDATE dig_drafts SET starting=0")
            conn.execute("UPDATE dig_drafts SET start_selection=NULL WHERE commit_result IS NULL")

    def wake_digs(self) -> None:
        """Drain persisted preparation requests through the same one-at-a-time runner."""
        with self._dig_lock:
            if self._dig_thread is not None:
                return

            self._dig_thread = threading.Thread(
                target=self._drain_digs, name="dig-preparation", daemon=True
            )
            self._dig_thread.start()

    def _cache_next_dig(self, source: str) -> None:
        """Source-only work can overlap the current dig's assessment and enrichment."""

        def target():
            self._execute(
                "digs-prepare",
                lambda progress, **_: prepared_digs.cache_next(self.services, source, progress),
                {"source": source, "queued_only": True},
                None,
                background=True,
            )

        with self._dig_lock:
            if self._dig_prefetch is not None and self._dig_prefetch.is_alive():
                return
            self._dig_prefetch = threading.Thread(target=target, name="dig-prefetch", daemon=True)
            self._dig_prefetch.start()

    def _method(self, kind: str, params: dict[str, Any]) -> Callable[..., dict]:
        if kind not in self.KINDS:
            raise ValueError(f"Unknown run kind {kind!r}; choose from {', '.join(self.KINDS)}")
        method = getattr(self.services, kind.replace("-", "_"))
        allowed = set(inspect.signature(method).parameters) - {"progress"}
        unknown = set(params) - allowed
        if unknown:
            raise ValueError(f"Unknown parameters for {kind}: {', '.join(sorted(unknown))}")
        return method

    def _acquire(self, kind: str, params: dict[str, Any]):
        connection = kind in self.CONNECTION_KINDS
        if connection:
            name = params.get("name")
            if not isinstance(name, str) or not name:
                raise ValueError("Choose a connection.")
            lock = self.services.connection_lock(name)
        else:
            lock = self._lock
            if self._dig_prefetch is not None and self._dig_prefetch.is_alive():
                raise BusyError("The next dig's sets are still preparing.")
        if not lock.acquire(blocking=False):
            raise BusyError(
                "This connection is busy. Wait for it to finish."
                if connection
                else f"Run {self.current} is still running"
            )
        return lock

    def run(self, kind: str, params: dict[str, Any], progress: Progress | None = None) -> dict:
        """Run synchronously and return the run record."""
        method = self._method(kind, params)
        if kind == "digs-start":
            params = params | {
                "source": prepared_digs.reserve_start(self.services, params.get("source"))
            }
            self._lock.acquire()
            lock = self._lock
        else:
            lock = self._acquire(kind, params)
        try:
            return self._execute(kind, method, params, progress)
        finally:
            if kind not in self.CONNECTION_KINDS:
                self.current = None
            lock.release()
            if kind == "digs-start":
                prepared_digs.release_start(self.services, params["source"])
                self.wake_digs()

    def submit(self, kind: str, params: dict[str, Any]) -> dict:
        """Start a run in the background and return its record immediately."""
        method = self._method(kind, params)
        if kind == "digs-start":
            return self._submit_dig(method, params)
        lock = self._acquire(kind, params)
        started = threading.Event()
        run_ids: list[int] = []

        def on_start(run_id: int) -> None:
            run_ids.append(run_id)
            started.set()

        def target() -> None:
            try:
                self._execute(kind, method, params, None, on_start)
            finally:
                if kind not in self.CONNECTION_KINDS:
                    self.current = None
                lock.release()
                started.set()

        threading.Thread(target=target, name=f"run-{kind}", daemon=True).start()
        started.wait()
        if not run_ids:
            raise RuntimeError(f"Run {kind} failed to start")
        return self.show(run_ids[0])

    def _submit_dig(self, method: Callable[..., dict], params: dict[str, Any]) -> dict:
        params = params | {
            "source": prepared_digs.reserve_start(self.services, params.get("source"))
        }
        try:
            with self.services.db.connect() as conn:
                run_id = self.services.db.runs.start(conn, "digs-start", params)
        except Exception:
            prepared_digs.release_start(self.services, params["source"])
            raise

        def target():
            # Preparation yields after its current selector. The saved selection excludes
            # that selector even if it finishes before this worker acquires the lock.
            with self._lock:
                try:
                    self._execute("digs-start", method, params, None, run_id=run_id)
                finally:
                    self.current = None
                    prepared_digs.release_start(self.services, params["source"])
            self.wake_digs()

        threading.Thread(target=target, name="run-digs-start", daemon=True).start()
        return self.show(run_id)

    def _execute(
        self,
        kind: str,
        method: Callable[..., dict],
        params: dict[str, Any],
        progress: Progress | None,
        on_start: Callable[[int], None] | None = None,
        run_id: int | None = None,
        *,
        background: bool = False,
    ) -> dict:
        db = self.services.db
        if run_id is None:
            with db.connect() as conn:
                run_id = db.runs.start(conn, kind, params)
        if kind not in self.CONNECTION_KINDS and not background:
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
            fields |= {
                "track_links",
                "track_images",
                "artist_images",
                "assigned",
                "pending",
                "resolved_locally",
                "model_cached",
                "model_fresh",
                "model_failed",
                "image_found",
                "person_id",
                "stage_id",
                "name",
                "status",
                "done",
                "total",
                "unit",
                "scope",
                "detail",
                "warning",
                "tracks",
                "sets",
                "withheld",
                "retained",
                "deferred",
                "error",
            }
            redactor = db.runs.redactor
            clean: dict[str, Any] = {
                k: redactor.text(v, 512) if isinstance(v, str) else v
                for k, v in payload.items()
                if k in fields and isinstance(v, str | int | float | bool)
            }
            if event in {"stage_progress", "stage_finished"} and isinstance(
                payload.get("refresh"), dict
            ):
                clean["refresh"] = {
                    key: value
                    for key, value in payload["refresh"].items()
                    if key in {"new", "existing", "limit", "requested", "refreshed", "failed"}
                    and type(value) is int
                    and value >= 0
                }
            if event == "login":
                redactor.secrets.update(
                    re.findall(r"\bcode\s+([\w-]+)", str(payload.get("message", "")), re.I)
                )
                clean: dict[str, Any] = {
                    "message": "Account connection requested; use the current login session."
                }
            with self._event_lock, db.connect() as conn:
                elapsed = round(time.monotonic() - started, 3)
                conn.execute("BEGIN IMMEDIATE")
                saved = db.runs.record(conn, run_id, event, elapsed, describe(event, clean), clean)
            if event == "login":
                self._login[run_id] = saved | {
                    "message": payload.get("message", ""),
                    "line": describe(event, payload),
                }
            self._notify_update(run_id)
            if (
                kind == "digs-start"
                and event == "stage_finished"
                and payload.get("stage_id") == "import"
                and payload.get("status") == "done"
            ):
                try:
                    self._cache_next_dig(params["source"])
                except Exception as error:
                    record("dig_prefetch_failed", {"error": str(error)})
            if progress:
                progress(event, payload if event == "login" else clean)

        try:
            record("run_started", {})
            token = CURRENT_RUN.set(run_id)
            judge_token = OPERATION_FAILURES.set({})
            login_token = CURRENT_LOGIN.set(
                LoginControl(db, run_id) if kind == "integrations-login" else None
            )
            try:
                result = method(**params, progress=record)
                if control := CURRENT_LOGIN.get():
                    control.checkpoint()
            finally:
                CURRENT_LOGIN.reset(login_token)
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
        except LoginCancelled:
            record("login_cancelled", {})
            with db.connect() as conn:
                db.runs.finish(conn, run_id, "done", {"cancelled": True, "logged_in": False})
        except Exception as error:
            record("run_failed", {"error": f"{type(error).__name__}: {error}"})
            with db.connect() as conn:
                db.runs.finish(conn, run_id, "failed", error=f"{type(error).__name__}: {error}")
        finally:
            self._login.pop(run_id, None)
            self._notify_update(run_id)
        return self.show(run_id)

    def _notify_update(self, run_id: int) -> None:
        with self._update_condition:
            self._run_versions[run_id] = self._run_versions.get(run_id, 0) + 1
            self._update_condition.notify_all()

    def run_version(self, run_id: int) -> int:
        with self._update_condition:
            return self._run_versions.get(run_id, 0)

    def wait_for_update(self, run_id: int, version: int, timeout: float = 0.5) -> int:
        with self._update_condition:
            self._update_condition.wait_for(
                lambda: self._run_versions.get(run_id, 0) != version,
                timeout=timeout,
            )
            return self._run_versions.get(run_id, 0)

    def show(self, run_id: int) -> dict:
        """Stored events survive restart; a running login may overlay transient instructions."""
        run = self.services.runs_show(run_id)
        if run["status"] == "running" and run_id in self._login:
            run["events"] = [
                self._login[run_id] if e["sequence"] == self._login[run_id]["sequence"] else e
                for e in run["events"]
            ]
        return run

    def _drain_digs(self):
        try:
            # Do not open a second browser for the same preparation queue. Only this
            # preparation worker waits; the foreground dig never joins the prefetch.
            while True:
                with self._dig_lock:
                    prefetch = self._dig_prefetch
                if prefetch is not None:
                    prefetch.join()
                    with self._dig_lock:
                        if self._dig_prefetch is prefetch:
                            self._dig_prefetch = None
                with self._dig_lock:
                    with self.services.db.read() as conn:
                        sources = [
                            s
                            for s in pending_sources(conn)
                            if s in self.services.config.enabled_sources()
                        ]
                    if not sources:
                        self._dig_thread = None
                        return
                try:
                    run = self.run("digs-prepare", {"source": sources[0], "queued_only": True})
                    if run["status"] == "failed" and not run.get("result"):
                        with self.services.db.connect() as conn:
                            conn.execute(
                                "UPDATE dig_selectors SET status='failed', error=? "
                                "WHERE source=? AND status IN ('queued', 'preparing')",
                                (run["error"], sources[0]),
                            )
                except BusyError:
                    time.sleep(0.25)
        finally:
            with self._dig_lock:
                if self._dig_thread is threading.current_thread():
                    self._dig_thread = None
