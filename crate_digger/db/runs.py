from __future__ import annotations

import json
import sqlite3
from typing import Any

from crate_digger.text.timeutil import now

STATUSES = ("running", "done", "blocked", "failed")


class RunRepository:
    def start(self, conn: sqlite3.Connection, kind: str, params: dict[str, Any]) -> int:
        cursor = conn.execute(
            "INSERT INTO runs (kind, status, params, started_at) VALUES (?, 'running', ?, ?)",
            (kind, json.dumps(params), now()),
        )
        return int(cursor.lastrowid or 0)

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
        conn.execute(
            "UPDATE runs SET status = ?, result = ?, error = ?, finished_at = ? WHERE id = ?",
            (status, json.dumps(result if result is not None else {}), error, now(), run_id),
        )

    def fail_interrupted(self, conn: sqlite3.Connection) -> None:
        """Mark runs left 'running' by a previous process as failed."""
        conn.execute(
            "UPDATE runs SET status = 'failed', error = 'interrupted', finished_at = ? "
            "WHERE status = 'running'",
            (now(),),
        )

    def get(self, conn: sqlite3.Connection, run_id: int) -> dict | None:
        row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return self._decode(row) if row else None

    def recent(self, conn: sqlite3.Connection, limit: int = 20) -> list[dict]:
        rows = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [self._decode(row) for row in rows]

    @staticmethod
    def _decode(row: sqlite3.Row) -> dict:
        data = dict(row)
        data["params"] = json.loads(data["params"])
        data["result"] = json.loads(data["result"])
        return data
