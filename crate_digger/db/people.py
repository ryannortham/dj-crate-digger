from __future__ import annotations

import sqlite3

from crate_digger.text.normalise import clean_token
from crate_digger.text.timeutil import now

ROLES = ("producer", "remixer", "dj")
PREFERENCES = ("block", "less", "more", "favourite")


class PeopleRepository:
    @staticmethod
    def canonical(name: str) -> str:
        return clean_token(name)

    def get_or_create(self, conn: sqlite3.Connection, name: str) -> int | None:
        from crate_digger.db.names import resolve

        name = resolve(conn, name)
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
        from crate_digger.db.names import resolve

        name = resolve(conn, name)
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
            INSERT INTO person_prefs (person_id, role, preference, updated_at, scope) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (person_id, role) DO UPDATE
            SET preference = excluded.preference, updated_at = excluded.updated_at, scope = excluded.scope
            """,
            (person_id, role, preference, now(), "original" if role == "producer" else role),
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
            SELECT p.id AS person_id, p.name, pp.role, pp.preference, pp.updated_at, pp.scope
            FROM person_prefs pp JOIN people p ON p.id = pp.person_id
            WHERE ? IS NULL OR pp.role = ?
            ORDER BY pp.role, p.name COLLATE NOCASE
            """,
            (role, role),
        ).fetchall()
        return [dict(row) for row in rows]

    def record_search_target_check(
        self,
        conn: sqlite3.Connection,
        person_id: int,
        source: str,
        outcome: str,
        checked_at: str | None = None,
    ) -> None:
        """Record that a source searched this person; each source has its own cooldown."""
        conn.execute(
            """
            INSERT INTO search_target_checks (person_id, source, checked_at, outcome) VALUES (?, ?, ?, ?)
            ON CONFLICT (person_id, source)
            DO UPDATE SET checked_at = excluded.checked_at, outcome = excluded.outcome
            """,
            (person_id, source, checked_at or now(), outcome),
        )

    def search_target_checks(self, conn: sqlite3.Connection, source: str) -> dict[int, sqlite3.Row]:
        rows = conn.execute(
            "SELECT person_id, checked_at, outcome FROM search_target_checks WHERE source = ?",
            (source,),
        )
        return {row["person_id"]: row for row in rows}
