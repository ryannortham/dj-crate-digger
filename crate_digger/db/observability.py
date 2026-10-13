import json
from datetime import UTC, datetime
from typing import Any, Literal

from crate_digger.db.base import BaseRepository


class ObservabilityRepository(BaseRepository):
    def latest_run_id(self) -> int | None:
        with self.db.connect_read_only() as conn:
            row = conn.execute("SELECT id FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return int(row["id"]) if row is not None else None

    def run_record(self, run_id: int) -> dict[str, Any] | None:
        with self.db.connect_read_only() as conn:
            row = conn.execute(
                """
                SELECT id, command, started_at, finished_at, status, message
                FROM runs
                WHERE id = ?
                """,
                (run_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    def record_run_event(
        self,
        *,
        run_id: int,
        plan_id: int | None,
        event_type: str,
        severity: Literal["info", "warning", "error"],
        payload: dict[str, Any],
    ) -> int:
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO run_events (
                    run_id, plan_id, event_type, severity, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    plan_id,
                    event_type,
                    severity,
                    json.dumps(payload, sort_keys=True, default=str),
                    datetime.now(UTC).isoformat(),
                ),
            )
            if cursor.lastrowid is None:
                raise RuntimeError("SQLite did not return a run event ID")
            return int(cursor.lastrowid)

    def run_events(self, run_id: int) -> list[dict[str, Any]]:
        with self.db.connect_read_only() as conn:
            rows = conn.execute(
                """
                SELECT id, run_id, plan_id, event_type, severity, payload_json,
                       created_at
                FROM run_events
                WHERE run_id = ?
                ORDER BY id
                """,
                (run_id,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "run_id": row["run_id"],
                "plan_id": row["plan_id"],
                "event_type": row["event_type"],
                "severity": row["severity"],
                "payload": json.loads(str(row["payload_json"])),
                "created_at": row["created_at"],
            }
            for row in rows
        ]
