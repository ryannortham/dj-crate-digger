from __future__ import annotations

import re
import sqlite3

from pydantic import BaseModel, Field, model_validator

from crate_digger.text.timeutil import now

NAME_RE = re.compile(r"^[a-z0-9_]{1,40}$")


class Trait(BaseModel):
    """An owner-defined yes/no question about a track, weighted in the score."""

    name: str
    question: str = Field(min_length=5, max_length=500)
    weight: float = Field(default=0.0, ge=-1.0, le=1.0)
    exclude_above: float | None = Field(default=None, ge=0.0, le=1.0)
    require_above: float | None = Field(default=None, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_name(self) -> Trait:
        if not NAME_RE.match(self.name):
            raise ValueError("trait name must be 1-40 lower-case letters, digits or underscores")
        return self


class TraitRepository:
    def all(self, conn: sqlite3.Connection) -> list[Trait]:
        rows = conn.execute("SELECT * FROM traits ORDER BY name").fetchall()
        return [Trait.model_validate({key: row[key] for key in Trait.model_fields}) for row in rows]

    def save(self, conn: sqlite3.Connection, trait: Trait) -> None:
        conn.execute(
            """
            INSERT INTO traits (name, question, weight, exclude_above, require_above, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (name) DO UPDATE SET question = excluded.question,
                weight = excluded.weight, exclude_above = excluded.exclude_above,
                require_above = excluded.require_above, updated_at = excluded.updated_at
            """,
            (
                trait.name,
                trait.question,
                trait.weight,
                trait.exclude_above,
                trait.require_above,
                now(),
            ),
        )

    def remove(self, conn: sqlite3.Connection, name: str) -> bool:
        return conn.execute("DELETE FROM traits WHERE name = ?", (name,)).rowcount > 0
