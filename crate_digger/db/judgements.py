from __future__ import annotations

import sqlite3

from crate_digger.timeutil import now

MISSING = object()


class JudgementRepository:
    def get(self, conn: sqlite3.Connection, input_hash: str) -> float | None | object:
        """Return the cached value (None for a refusal) or MISSING when not cached."""
        row = conn.execute(
            "SELECT value FROM judgements WHERE input_hash = ?", (input_hash,)
        ).fetchone()
        return MISSING if row is None else row["value"]

    def put(
        self,
        conn: sqlite3.Connection,
        input_hash: str,
        *,
        track_id: int | None,
        model: str,
        question: str,
        value: float | None,
        input_tokens: int = 0,
    ) -> None:
        conn.execute(
            """
            INSERT OR REPLACE INTO judgements
                (input_hash, track_id, model, question, value, input_tokens, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (input_hash, track_id, model, question, value, input_tokens, now()),
        )

    def reference(self, conn: sqlite3.Connection, model_prefix: str) -> dict[int, float]:
        """Return the latest value per track for models starting with the given prefix."""
        rows = conn.execute(
            """
            SELECT track_id, value FROM judgements
            WHERE model LIKE ? || '%' AND value IS NOT NULL ORDER BY created_at
            """,
            (model_prefix,),
        ).fetchall()
        return {row["track_id"]: row["value"] for row in rows}
