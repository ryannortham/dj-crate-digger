"""Links from tracks to providers. A link without an external ID records a search miss."""

from __future__ import annotations

import json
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
        evidence: dict | None = None,
    ) -> None:
        # A genre cooldown belongs to the provider recording that was checked.
        conn.execute(
            "DELETE FROM genre_attempts WHERE track_id=? AND provider=? AND EXISTS ("
            "SELECT 1 FROM track_links WHERE track_id=? AND provider=? AND external_id IS NOT ?)",
            (track_id, provider, track_id, provider, external_id),
        )
        conn.execute(
            """
            INSERT INTO track_links (track_id, provider, external_id, url, score, checked_at, evidence)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (track_id, provider) DO UPDATE SET external_id = excluded.external_id,
                url = excluded.url, score = excluded.score, checked_at = excluded.checked_at,
                evidence = excluded.evidence
            """,
            (
                track_id,
                provider,
                external_id,
                url,
                score,
                now(),
                json.dumps(evidence) if evidence else None,
            ),
        )

    def for_provider(self, conn: sqlite3.Connection, provider: str) -> dict[int, TrackLink]:
        rows = conn.execute(
            "SELECT track_id, provider, external_id, url, score, checked_at, evidence FROM track_links "
            "WHERE provider = ?",
            (provider,),
        )
        return {
            row["track_id"]: TrackLink(
                *tuple(row)[1:-1], json.loads(row["evidence"]) if row["evidence"] else None
            )
            for row in rows
        }

    def attempt(
        self,
        conn,
        track_id: int,
        provider: str,
        outcome: str,
        error: str | None = None,
        *,
        equivalent_ids: list[int] | tuple[int, ...] = (),
    ) -> None:
        ids = list(dict.fromkeys([track_id, *equivalent_ids]))
        previous = conn.execute(
            "SELECT outcome, consecutive_failures FROM link_attempts "
            "WHERE provider=? AND track_id IN (SELECT value FROM json_each(?)) "
            "ORDER BY attempted_at DESC LIMIT 1",
            (provider, json.dumps(ids)),
        ).fetchone()
        failures = 0
        if outcome == "failed":
            failures = 1
            if previous and previous["outcome"] == "failed":
                failures += previous["consecutive_failures"]
        stamp = now()
        conn.executemany(
            "INSERT INTO link_attempts "
            "(track_id, provider, outcome, error, attempted_at, consecutive_failures) "
            "VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(track_id, provider) DO UPDATE SET outcome=excluded.outcome, "
            "error=excluded.error, attempted_at=excluded.attempted_at, "
            "consecutive_failures=excluded.consecutive_failures",
            [(tid, provider, outcome, error, stamp, failures) for tid in ids],
        )

    def references(self, conn, track_ids: list[int], provider: str) -> list[dict]:
        return [
            dict(row)
            for row in conn.execute(
                "SELECT m.*, s.source, s.url AS source_url FROM media_references m "
                "JOIN tracklists s ON s.id=m.tracklist_id WHERE m.provider=? ORDER BY s.id DESC",
                (provider,),
            )
            if row["track_id"] in track_ids
        ]

    def matched(self, conn: sqlite3.Connection) -> dict[int, dict[str, str]]:
        """URLs of matched links by track and provider."""
        links: dict[int, dict[str, str]] = {}
        for row in conn.execute(
            "SELECT track_id, provider, url FROM track_links WHERE external_id IS NOT NULL"
        ):
            links.setdefault(row["track_id"], {})[row["provider"]] = row["url"]
        return links
