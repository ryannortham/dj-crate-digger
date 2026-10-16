"""Immutable crate requests and ordered recommendation snapshots."""

from __future__ import annotations

import json
import sqlite3

from crate_digger.text.timeutil import now


class CrateRepository:
    def save(
        self, conn: sqlite3.Connection, name: str, kind: str, request: dict, items: list[dict]
    ) -> int:
        if not items:
            raise ValueError("No matching tracks; no crate was saved")
        cursor = conn.execute(
            "INSERT INTO crates (name, kind, request, created_at) VALUES (?, ?, ?, ?)",
            (name, kind, json.dumps(request), now()),
        )
        crate_id = int(cursor.lastrowid or 0)
        for position, item in enumerate(items, start=1):
            slot = ("exploration" if item["exploration"] else "top") if kind == "regular" else None
            conn.execute(
                "INSERT INTO crate_tracks (crate_id, position, track_id, snapshot, queue_slot) "
                "VALUES (?, ?, ?, ?, ?)",
                (crate_id, position, item["track_id"], json.dumps(item), slot),
            )
        return crate_id

    def get(self, conn: sqlite3.Connection, crate_id: int) -> dict:
        row = conn.execute("SELECT * FROM crates WHERE id = ?", (crate_id,)).fetchone()
        if row is None:
            raise KeyError(f"No crate {crate_id}")
        result = dict(row)
        result["request"] = json.loads(result["request"])
        result["items"] = [
            json.loads(r["snapshot"])
            for r in conn.execute(
                "SELECT snapshot FROM crate_tracks WHERE crate_id = ? ORDER BY position",
                (crate_id,),
            )
        ]
        result["track_count"] = len(result["items"])
        return result

    def list(self, conn: sqlite3.Connection, kind: str | None, limit: int, offset: int) -> dict:
        where = "WHERE kind = ?" if kind else ""
        params = (kind,) if kind else ()
        total = conn.execute(f"SELECT COUNT(*) FROM crates {where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT c.*, (SELECT COUNT(*) FROM crate_tracks ct WHERE ct.crate_id = c.id) "
            f"AS track_count FROM crates c {where} ORDER BY c.id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
        items = [dict(row) for row in rows]
        for item in items:
            item["request"] = json.loads(item["request"])
        return {"items": items, "total": total, "limit": limit, "offset": offset}

    def slot(self, conn: sqlite3.Connection, crate_id: int, track_id: int) -> str | None:
        row = conn.execute(
            "SELECT queue_slot FROM crate_tracks WHERE crate_id = ? AND track_id = ?",
            (crate_id, track_id),
        ).fetchone()
        if row is None:
            raise ValueError(f"Track {track_id} is not in crate {crate_id}")
        return row["queue_slot"]
