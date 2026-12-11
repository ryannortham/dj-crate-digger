from __future__ import annotations

import json
import sqlite3

from crate_digger.text.timeutil import now

MISSING = object()


class JudgementRepository:
    def get(self, conn: sqlite3.Connection, input_hash: str) -> float | None | object:
        """Return the cached value (None for a refusal) or MISSING when not cached."""
        row = conn.execute(
            "SELECT value FROM judgements WHERE input_hash = ?", (input_hash,)
        ).fetchone()
        return MISSING if row is None else row["value"]

    def get_many(
        self, conn: sqlite3.Connection, input_hashes: list[str]
    ) -> dict[str, float | None]:
        return dict(
            conn.execute(
                "SELECT input_hash, value FROM judgements "
                "WHERE input_hash IN (SELECT value FROM json_each(?))",
                (json.dumps(input_hashes),),
            )
        )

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
