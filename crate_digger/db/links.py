"""Links from tracks to providers. A link without an external ID records a search miss."""

from __future__ import annotations

import sqlite3

from crate_digger.models.tracklist import TrackLink
from crate_digger.text.timeutil import now


class LinkRepository:
    def set(
        self,
        conn: sqlite3.Connection,
        track_id: int,
        provider: str,
        external_id: str | None,
        url: str | None,
        score: int | None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO track_links (track_id, provider, external_id, url, score, checked_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (track_id, provider) DO UPDATE SET external_id = excluded.external_id,
                url = excluded.url, score = excluded.score, checked_at = excluded.checked_at
            """,
            (track_id, provider, external_id, url, score, now()),
        )

    def for_provider(self, conn: sqlite3.Connection, provider: str) -> dict[int, TrackLink]:
        rows = conn.execute(
            "SELECT track_id, provider, external_id, url, score, checked_at FROM track_links "
            "WHERE provider = ?",
            (provider,),
        )
        return {row["track_id"]: TrackLink(*tuple(row)[1:]) for row in rows}

    def matched(self, conn: sqlite3.Connection) -> dict[int, dict[str, str]]:
        """URLs of matched links by track and provider."""
        links: dict[int, dict[str, str]] = {}
        for row in conn.execute(
            "SELECT track_id, provider, url FROM track_links WHERE external_id IS NOT NULL"
        ):
            links.setdefault(row["track_id"], {})[row["provider"]] = row["url"]
        return links
