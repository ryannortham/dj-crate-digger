import sqlite3
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from crate_digger.db.base import BaseRepository
from crate_digger.normalise import clean_token

if TYPE_CHECKING:
    pass


class EntitiesRepository(BaseRepository):
    def _get_or_create_entity(self, conn: sqlite3.Connection, name: str) -> int:

        canonical_name = clean_token(name)
        if not canonical_name:
            return 0
        conn.execute(
            """
            INSERT INTO entities (name, canonical_name)
            VALUES (?, ?)
            ON CONFLICT(canonical_name) DO NOTHING
            """,
            (name, canonical_name),
        )
        row = conn.execute(
            "SELECT id FROM entities WHERE canonical_name = ?", (canonical_name,)
        ).fetchone()
        return row["id"] if row else 0

    def stale_entities(self, limit: int = 0) -> list[sqlite3.Row]:
        cutoff = (datetime.now(UTC) - timedelta(days=7)).isoformat()

        query = """
            SELECT id, name
            FROM entities
            WHERE tidal_url IS NULL OR last_updated_at IS NULL OR last_updated_at < ?
            ORDER BY last_updated_at ASC NULLS FIRST
        """
        params: list[object] = [cutoff]

        if limit > 0:
            query += " LIMIT ?"
            params.append(limit)

        with self.connect() as conn:
            return list(conn.execute(query, params))

    def update_entity_metadata(
        self, entity_id: int, tidal_url: str | None, image_url: str | None
    ) -> None:
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE entities
                SET tidal_url = ?, image_url = ?, last_updated_at = ?
                WHERE id = ?
                """,
                (tidal_url, image_url, now, entity_id),
            )

