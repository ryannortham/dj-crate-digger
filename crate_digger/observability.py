from __future__ import annotations

from typing import Any, Literal

from crate_digger.db import Database
from crate_digger.events import WorkflowObserver


class RecordingWorkflowObserver:
    """Persist bounded workflow lifecycle events while forwarding UI/CLI updates."""

    def __init__(self, delegate: WorkflowObserver, db: Database) -> None:
        self.delegate = delegate
        self.db = db
        self.run_id: int | None = None
        self.plan_id: int | None = None

    def bind_run(self, run_id: int, plan_id: int | None) -> None:
        self.run_id = run_id
        self.plan_id = plan_id
        self._record("run_started", "info", {"command": "dig"})

    def finish_run(self, status: str, summary: dict[str, Any]) -> None:
        severity: Literal["info", "warning", "error"] = (
            "error"
            if status == "failed"
            else "warning"
            if status == "completed_with_warnings"
            else "info"
        )
        self._record(
            "run_finished",
            severity,
            {"status": status, "summary": summary},
        )

    def on_section_start(self, index: int, title: str) -> None:
        self._record(
            "section_started",
            "info",
            {"index": index, "title": title},
        )
        self.delegate.on_section_start(index, title)

    def on_success(self, message: str) -> None:
        self._record("operation_succeeded", "info", {"message": message})
        self.delegate.on_success(message)

    def on_extract_summary(self, extracted: int, stats: Any) -> None:
        payload = dict(getattr(stats, "__dict__", {}))
        payload.pop("artist_checks", None)
        self._record(
            "extraction_finished",
            "info",
            {"extracted": extracted, "stats": payload},
        )
        self.delegate.on_extract_summary(extracted, stats)

    def on_table_output(
        self,
        rows: list[dict[str, Any]],
        title: str,
        caption: str,
    ) -> None:
        self._record(
            "table_emitted",
            "info",
            {"title": title, "caption": caption, "row_count": len(rows)},
        )
        self.delegate.on_table_output(rows, title, caption)

    def on_curation_summary(self, results: list[Any]) -> None:
        self._record(
            "curation_finished",
            "info",
            {"candidate_count": len(results)},
        )
        self.delegate.on_curation_summary(results)

    def on_report_snapshot(self, snapshot: dict[str, Any]) -> None:
        rows = snapshot.get("payload", {}).get("rows", [])
        self._record(
            "report_emitted",
            "info",
            {
                "report_id": snapshot.get("id"),
                "report_type": snapshot.get("report_type"),
                "row_count": len(rows),
            },
        )
        self.delegate.on_report_snapshot(snapshot)

    def on_curation_progress(
        self,
        index: int,
        total: int,
        status: str,
        message: str,
    ) -> None:
        if status in {
            "start",
            "retry",
            "failed",
            "shadow-failed",
        }:
            severity: Literal["info", "warning", "error"] = (
                "error"
                if status == "failed"
                else "warning"
                if status in {"retry", "shadow-failed"}
                else "info"
            )
            self._record(
                "curation_progress",
                severity,
                {
                    "index": index,
                    "total": total,
                    "status": status,
                    "message": message[:2000],
                },
            )
        self.delegate.on_curation_progress(index, total, status, message)

    def on_tidal_lookup_progress(self, event: str, payload: dict[str, Any]) -> None:
        self.delegate.on_tidal_lookup_progress(event, payload)

    def on_extract_progress(self, event: str, payload: dict[str, Any]) -> None:
        self.delegate.on_extract_progress(event, payload)

    def on_enrich_progress(
        self,
        index: int,
        total: int,
        status: str,
        candidate: str,
    ) -> None:
        self.delegate.on_enrich_progress(index, total, status, candidate)

    def _record(
        self,
        event_type: str,
        severity: Literal["info", "warning", "error"],
        payload: dict[str, Any],
    ) -> None:
        if self.run_id is None:
            return
        self.db.observability.record_run_event(
            run_id=self.run_id,
            plan_id=self.plan_id,
            event_type=event_type,
            severity=severity,
            payload=payload,
        )
