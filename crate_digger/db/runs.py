from __future__ import annotations

import json
import sqlite3
from typing import Any

from crate_digger.app import run_progress
from crate_digger.app.redaction import Redactor
from crate_digger.db import downloads
from crate_digger.text.timeutil import now

STATUSES = ("running", "done", "blocked", "failed")
KEPT_EVENT_RUNS = 100
KEPT_EVENTS = 200


class RunRepository:
    def __init__(self):
        self.redactor = Redactor()

    def start(self, conn: sqlite3.Connection, kind: str, params: dict[str, Any]) -> int:
        cursor = conn.execute(
            "INSERT INTO runs (kind, status, params, started_at) VALUES (?, 'running', ?, ?)",
            (kind, json.dumps(self.redactor.clean(params)), now()),
        )
        run_id = int(cursor.lastrowid or 0)
        conn.execute(
            "INSERT INTO run_progress VALUES (?, ?)",
            (run_id, json.dumps(run_progress.initial(kind))),
        )
        # Summaries are kept; only event tails of older runs expire, on this write path.
        conn.execute(
            "DELETE FROM run_events WHERE run_id NOT IN (SELECT id FROM runs ORDER BY id DESC LIMIT ?)",
            (KEPT_EVENT_RUNS,),
        )
        return run_id

    def record(
        self, conn, run_id: int, event: str, elapsed: float, line: str, payload: dict
    ) -> dict:
        progress = self.progress(conn, run_id)
        previous = conn.execute(
            "SELECT COALESCE(MAX(sequence), 0) FROM run_events WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
        sequence = max(previous, (progress or {}).get("sequence", 0)) + 1
        timestamp = now()
        clean = {}
        for key, value in list(self.redactor.clean(payload).items())[:16]:
            refresh_counts = (
                key == "refresh"
                and event in {"stage_progress", "stage_finished"}
                and isinstance(value, dict)
            )
            if refresh_counts:
                value = {
                    k: v
                    for k, v in value.items()
                    if k in {"new", "existing", "limit", "requested", "refreshed", "failed"}
                    and type(v) is int
                    and v >= 0
                }
            if (
                key in {"sequence", "recorded_at", "elapsed", "event", "line"}
                or not isinstance(value, str | int | float | bool)
                and not refresh_counts
            ):
                continue
            candidate = clean | {key[:64]: value[:512] if isinstance(value, str) else value}
            if len(json.dumps(candidate).encode()) > 4096:
                break
            clean = candidate
        event, line = self.redactor.text(event, 64), self.redactor.text(line, 1024)
        conn.execute(
            "INSERT INTO run_events VALUES (?, ?, ?, ?, ?, ?, ?)",
            (run_id, sequence, timestamp, elapsed, event, line, json.dumps(clean)),
        )
        conn.execute(
            "DELETE FROM run_events WHERE run_id = ? AND sequence <= ?",
            (run_id, sequence - KEPT_EVENTS),
        )
        saved = {
            "sequence": sequence,
            "recorded_at": timestamp,
            "elapsed": elapsed,
            "event": event,
            "line": line,
            **clean,
        }
        if progress is not None:
            run_progress.advance(progress, saved)
            conn.execute(
                "UPDATE run_progress SET snapshot=? WHERE run_id=?", (json.dumps(progress), run_id)
            )
        return saved

    def progress(self, conn, run_id: int) -> dict | None:
        row = conn.execute("SELECT snapshot FROM run_progress WHERE run_id=?", (run_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def finish(
        self,
        conn: sqlite3.Connection,
        run_id: int,
        status: str,
        result: Any = None,
        error: str | None = None,
    ) -> None:
        if status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}")
        timestamp = now()
        progress = self.progress(conn, run_id)
        if progress is not None:
            run_progress.finish(
                progress, status, timestamp, self.redactor.text(error) if error else None
            )
            conn.execute(
                "UPDATE run_progress SET snapshot=? WHERE run_id=?", (json.dumps(progress), run_id)
            )
        conn.execute(
            "UPDATE runs SET status = ?, result = ?, error = ?, finished_at = ? WHERE id = ?",
            (
                status,
                json.dumps(self.redactor.clean(result if result is not None else {})),
                self.redactor.text(error) if error else error,
                timestamp,
                run_id,
            ),
        )

    def fail_interrupted(self, conn: sqlite3.Connection) -> None:
        """Mark runs left 'running' by a previous process as failed."""
        interrupted = conn.execute(
            "SELECT id, result FROM runs WHERE status = 'running' AND kind != 'downloads-add'"
        ).fetchall()
        if not interrupted:
            return
        for row in interrupted:
            last = conn.execute(
                "SELECT elapsed FROM run_events WHERE run_id = ? ORDER BY sequence DESC LIMIT 1",
                (row["id"],),
            ).fetchone()
            self.record(
                conn,
                row["id"],
                "run_interrupted",
                last[0] if last else 0,
                "Interrupted before completion.",
                {},
            )
            self.finish(
                conn, row["id"], "failed", result=json.loads(row["result"]), error="interrupted"
            )
        if interrupted:
            conn.execute(
                "DELETE FROM run_events WHERE run_id NOT IN (SELECT id FROM runs ORDER BY id DESC LIMIT ?)",
                (KEPT_EVENT_RUNS,),
            )

    def get(self, conn: sqlite3.Connection, run_id: int) -> dict | None:
        if not conn.in_transaction:
            conn.execute("BEGIN")
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        result = self._decode(row, conn)
        result["progress"] = self.progress(conn, run_id)
        result["events"] = [
            {
                "sequence": r["sequence"],
                "recorded_at": r["recorded_at"],
                "elapsed": r["elapsed"],
                "event": r["event"],
                "line": r["line"],
                **json.loads(r["payload"]),
            }
            for r in conn.execute(
                "SELECT * FROM run_events WHERE run_id = ? ORDER BY sequence", (run_id,)
            )
        ]
        events = result["events"]
        sequence = (result["progress"] or {}).get("sequence", 0)
        result["event_history"] = (
            "partial"
            if events and events[0]["sequence"] > 1
            else "complete"
            if events
            else "expired"
            if sequence
            else "unavailable"
        )
        result["events_truncated"] = result["event_history"] in {"partial", "expired"}
        run_progress.restore_activity(result["progress"], result["events"])
        return self.redactor.clean(result)

    def recent(
        self,
        conn: sqlite3.Connection,
        limit: int = 20,
        *,
        before: int | None = None,
        kind: str | list[str] | None = None,
        status: str | list[str] | None = None,
        integration: str | list[str] | None = None,
        summary: bool = False,
    ) -> list[dict]:
        conditions, values = [], []
        if before is not None:
            conditions.append("(started_at, id) < (SELECT started_at, id FROM runs WHERE id = ?)")
            values.append(before)
        kinds = [kind] if isinstance(kind, str) else kind or []
        statuses = [status] if isinstance(status, str) else status or []
        integrations = [integration] if isinstance(integration, str) else integration or []
        kinds = [value for value in kinds if value]
        statuses = [value for value in statuses if value]
        integrations = [value for value in integrations if value]
        if kinds:
            conditions.append("kind IN (" + ",".join("?" for _ in kinds) + ")")
            values.extend(kinds)
        if statuses:
            status_clauses = []
            for selected in statuses:
                if selected == "issues":
                    status_clauses.append(
                        "(status IN ('failed', 'blocked') OR "
                        "(status = 'done' AND COALESCE(json_extract(result, '$.enrichment.failed'), 0) > 0))"
                    )
                elif selected == "incomplete":
                    # Match the Incomplete label in Logs before applying the page limit.
                    status_clauses.append(
                        "(status = 'failed' AND NOT COALESCE(json_extract(result, '$.cancelled'), 0) "
                        "AND (json_extract(result, '$.status') = 'partial' "
                        "OR kind = 'assessments-retry'))"
                    )
                else:
                    if selected not in STATUSES:
                        raise ValueError(f"Unknown run status: {selected}")
                    status_clauses.append("status = ?")
                    values.append(selected)
            conditions.append("(" + " OR ".join(status_clauses) + ")")
        if integrations:
            integration_clauses = []
            for selected in integrations:
                integration_clauses.append(
                    "(json_extract(params, '$.name') = ? OR "
                    "json_extract(params, '$.provider') = ? OR "
                    "json_extract(params, '$.source') = ? OR "
                    "json_extract(result, '$.name') = ? OR "
                    "EXISTS (SELECT 1 FROM json_each(result, '$.enrichment.providers') WHERE key = ?) OR "
                    "EXISTS (SELECT 1 FROM json_each(result, '$.sources') WHERE key = ?) OR "
                    "EXISTS (SELECT 1 FROM json_each(result, '$.providers') WHERE key = ?) OR "
                    "EXISTS (SELECT 1 FROM json_each(result, '$.collections') WHERE key = ?) OR "
                    "EXISTS (SELECT 1 FROM json_each(result, '$.collection.collections') WHERE key = ?) OR "
                    "EXISTS (SELECT 1 FROM json_each(result, '$.tracklists.sources') WHERE key = ?))"
                )
                values.extend([selected] * 10)
            conditions.append("(" + " OR ".join(integration_clauses) + ")")
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        columns = "*"
        if summary:
            # Activity loads full diagnostics only when a row is expanded.
            columns = """id,kind,params,status,started_at,finished_at,error,
                json_object(
                    'label',json_extract(result,'$.label'),
                    'status',json_extract(result,'$.status'),
                    'message',json_extract(result,'$.message'),
                    'error',json_extract(result,'$.error'),
                    'cancelled',json_extract(result,'$.cancelled'),
                    'ranking_skipped',json_extract(result,'$.ranking_skipped'),
                    'crate_skipped',json_extract(result,'$.crate_skipped'),
                    'enrichment',json_object('failed',json_extract(result,'$.enrichment.failed')),
                    'queue',json(CASE WHEN json_type(result,'$.queue')='object' THEN
                        json_object('total',coalesce(json_extract(result,'$.queue.total'),
                            json_array_length(result,'$.queue.items')),
                            'assessment',json_extract(result,'$.queue.assessment')) END)
                ) AS result"""
        rows = conn.execute(
            f"SELECT {columns} FROM runs{where} ORDER BY started_at DESC, id DESC LIMIT ?",  # noqa: S608 - Conditions are internal constants; all filter values are bound.
            [*values, limit],
        ).fetchall()
        return [self._decode(row, conn) for row in rows]

    def _decode(self, row: sqlite3.Row, conn: sqlite3.Connection) -> dict:
        data = dict(row)
        data["params"] = json.loads(data["params"])
        data["result"] = json.loads(data["result"])
        if data["kind"] == "downloads-add":
            job = downloads.get(conn, data["params"]["download_id"])
            data["result"] |= {
                "download": job,
                "label": f"{job['artist']} — {job['title']}",
                "cancelled": job["status"] == "cancelled",
            }
        return self.redactor.clean(data)
