from __future__ import annotations

import sqlite3

from crate_digger.normalise import clean_token
from crate_digger.timeutil import now

ROLES = ("producer", "dj")
PREFERENCES = ("block", "less", "more", "favourite")


class PeopleRepository:
    @staticmethod
    def canonical(name: str) -> str:
        return clean_token(name)

    def get_or_create(self, conn: sqlite3.Connection, name: str) -> int | None:
        canonical = self.canonical(name)
        if not canonical:
            return None
        row = conn.execute(
            "SELECT id FROM people WHERE canonical_name = ?", (canonical,)
        ).fetchone()
        if row:
            return int(row["id"])
        cursor = conn.execute(
            "INSERT INTO people (name, canonical_name) VALUES (?, ?)", (name.strip(), canonical)
        )
        return int(cursor.lastrowid or 0)

    def find(self, conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
        return conn.execute(
            "SELECT * FROM people WHERE canonical_name = ?", (self.canonical(name),)
        ).fetchone()

    def set_pref(self, conn: sqlite3.Connection, name: str, role: str, preference: str) -> None:
        if role not in ROLES or preference not in PREFERENCES:
            raise ValueError(f"role must be one of {ROLES}; preference one of {PREFERENCES}")
        person_id = self.get_or_create(conn, name)
        if person_id is None:
            raise ValueError("name is empty")
        conn.execute(
            """
            INSERT INTO person_prefs (person_id, role, preference, updated_at) VALUES (?, ?, ?, ?)
            ON CONFLICT (person_id, role) DO UPDATE
            SET preference = excluded.preference, updated_at = excluded.updated_at
            """,
            (person_id, role, preference, now()),
        )

    def clear_pref(self, conn: sqlite3.Connection, name: str, role: str) -> bool:
        person = self.find(conn, name)
        if not person:
            return False
        cursor = conn.execute(
            "DELETE FROM person_prefs WHERE person_id = ? AND role = ?", (person["id"], role)
        )
        return cursor.rowcount > 0

    def prefs(self, conn: sqlite3.Connection, role: str | None = None) -> list[dict]:
        rows = conn.execute(
            """
            SELECT p.id AS person_id, p.name, pp.role, pp.preference, pp.updated_at
            FROM person_prefs pp JOIN people p ON p.id = pp.person_id
            WHERE ? IS NULL OR pp.role = ?
            ORDER BY pp.role, p.name COLLATE NOCASE
            """,
            (role, role),
        ).fetchall()
        return [dict(row) for row in rows]

    def pref_map(self, conn: sqlite3.Connection, role: str) -> dict[int, str]:
        return {row["person_id"]: row["preference"] for row in self.prefs(conn, role)}

    def record_anchor_check(
        self, conn: sqlite3.Connection, person_id: int, outcome: str, checked_at: str | None = None
    ) -> None:
        conn.execute(
            "UPDATE people SET anchor_checked_at = ?, anchor_outcome = ? WHERE id = ?",
            (checked_at or now(), outcome, person_id),
        )
