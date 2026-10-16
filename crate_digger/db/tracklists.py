from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict

from crate_digger.db import outcomes
from crate_digger.db.identity import TrackIdentity
from crate_digger.db.people import PeopleRepository
from crate_digger.db.signals import SignalRepository
from crate_digger.db.source_identity import canonical_url
from crate_digger.db.tracks import TrackRepository
from crate_digger.models.tracklist import Tracklist
from crate_digger.text.normalise import is_unknown_track
from crate_digger.text.timeutil import now


class TracklistRepository:
    def __init__(
        self, people: PeopleRepository, tracks: TrackRepository, signals: SignalRepository
    ):
        self.people = people
        self.tracks = tracks
        self.signals = signals

    def save(self, conn: sqlite3.Connection, tracklist: Tracklist) -> int:
        """Store a tracklist with every identifiable track, replacing any earlier copy of it."""
        key = canonical_url(tracklist.source, tracklist.url)
        row = next(
            (
                r
                for r in conn.execute(
                    "SELECT * FROM tracklists WHERE source = ? ORDER BY id", (tracklist.source,)
                )
                if canonical_url(r["source"], r["url"]) == key
            ),
            None,
        )
        if row and (row["kind"], row["feed"]) != (tracklist.kind, tracklist.feed):
            raise ValueError("Tracklist URL already belongs to a different kind or feed")
        values = (
            tracklist.source,
            tracklist.kind,
            tracklist.title,
            tracklist.event,
            tracklist.recorded_at,
            json.dumps(tracklist.genres),
            tracklist.feed,
            now(),
        )
        if row:
            tracklist_id = int(row["id"])
            if row["feed"] and row["recorded_at"] != tracklist.recorded_at:
                raise ValueError("A new feed edition needs its own source URL")
            self.snapshot(conn, tracklist_id)
            conn.execute("DELETE FROM media_references WHERE tracklist_id = ?", (tracklist_id,))
            conn.execute(
                """
                UPDATE tracklists SET source = ?, kind = ?, title = ?, event = ?, recorded_at = ?,
                genres = ?, feed = ?, fetched_at = ? WHERE id = ?
                """,
                (*values, tracklist_id),
            )
            conn.execute("DELETE FROM tracklist_tracks WHERE tracklist_id = ?", (tracklist_id,))
            conn.execute("DELETE FROM tracklist_curators WHERE tracklist_id = ?", (tracklist_id,))
        else:
            cursor = conn.execute(
                """
                INSERT INTO tracklists
                    (source, kind, title, event, recorded_at, genres, feed, fetched_at, url)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (*values, tracklist.url),
            )
            tracklist_id = int(cursor.lastrowid or 0)
        for name in tracklist.curators:
            person_id = self.people.get_or_create(conn, name)
            if person_id is not None:
                conn.execute(
                    "INSERT OR IGNORE INTO tracklist_curators (tracklist_id, person_id) "
                    "VALUES (?, ?)",
                    (tracklist_id, person_id),
                )
        position = 0
        for entry in tracklist.entries:
            if is_unknown_track(entry.track.title):
                continue
            position += 1
            track_id = self.tracks.upsert(
                conn,
                entry.track.artist,
                entry.track.title,
                observation_source=f"tracklist:{tracklist_id}",
            )
            for provider, reference in entry.media_references.items():
                conn.execute(
                    "INSERT OR IGNORE INTO media_references VALUES (?, ?, ?, ?)",
                    (track_id, tracklist_id, provider, reference),
                )
            for name, value in entry.signals.items():
                self.signals.observe(conn, track_id, tracklist.source, name, value)
            conn.execute(
                "INSERT INTO tracklist_tracks (tracklist_id, position, track_id, cue) "
                "VALUES (?, ?, ?, ?)",
                (tracklist_id, position, track_id, entry.cue or None),
            )
        conn.execute(
            "INSERT OR IGNORE INTO tracklist_observations (tracklist_id, url, payload) "
            "VALUES (?, ?, ?)",
            (tracklist_id, tracklist.url, json.dumps(asdict(tracklist), sort_keys=True)),
        )
        outcomes.discover(conn, tracklist_id)
        return tracklist_id

    @staticmethod
    def snapshot(conn: sqlite3.Connection, tracklist_id: int) -> None:
        row = dict(
            conn.execute("SELECT * FROM tracklists WHERE id = ?", (tracklist_id,)).fetchone()
        )
        row["entries"] = [
            dict(r)
            for r in conn.execute(
                "SELECT st.*, t.artist, t.title FROM tracklist_tracks st "
                "JOIN tracks t ON t.id = st.track_id WHERE tracklist_id = ? ORDER BY position",
                (tracklist_id,),
            )
        ]
        row["curators"] = [
            dict(r)
            for r in conn.execute(
                "SELECT p.id, p.name FROM tracklist_curators c JOIN people p ON p.id = c.person_id "
                "WHERE tracklist_id = ? ORDER BY p.id",
                (tracklist_id,),
            )
        ]
        conn.execute(
            "INSERT OR IGNORE INTO tracklist_observations VALUES (?, ?, ?)",
            (tracklist_id, row["url"], json.dumps(row, sort_keys=True)),
        )

    def known_urls(self, conn: sqlite3.Connection, source: str) -> set[str]:
        rows = conn.execute("SELECT url FROM tracklists WHERE source = ?", (source,)).fetchall()
        return {canonical_url(source, row["url"]) for row in rows}

    def recent(self, conn: sqlite3.Connection, limit: int = 20) -> list[dict]:
        """Stored tracklists, most recently fetched first, with track and owned counts."""
        rows = conn.execute(
            """
            SELECT s.id, s.title, s.source, s.kind, s.feed, s.url, s.recorded_at, s.fetched_at,
                   COUNT(st.track_id) AS tracks, COALESCE(SUM(t.owned), 0) AS owned
            FROM tracklists s
            LEFT JOIN tracklist_tracks st ON st.tracklist_id = s.id
            LEFT JOIN tracks t ON t.id = st.track_id
            GROUP BY s.id ORDER BY s.fetched_at DESC, s.id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
        identity = TrackIdentity.load(conn)
        result = []
        for row in rows:
            item = dict(row)
            members = {
                identity.representative[r[0]]
                for r in conn.execute(
                    "SELECT track_id FROM tracklist_tracks WHERE tracklist_id = ?", (row["id"],)
                )
            }
            item.update(tracks=len(members), owned=sum(t in identity.owned for t in members))
            result.append(item)
        return result

    def tracks_in(self, conn: sqlite3.Connection, tracklist_id: int) -> list[dict]:
        rows = conn.execute(
            """
            SELECT st.position, st.cue, t.id, t.artist, t.title, t.owned FROM tracklist_tracks st
            JOIN tracks t ON t.id = st.track_id WHERE st.tracklist_id = ? ORDER BY st.position
            """,
            (tracklist_id,),
        ).fetchall()
        identity = TrackIdentity.load(conn)
        return [
            dict(row)
            | {
                "stored_owned": bool(row["owned"]),
                "owned": row["id"] in identity.owned,
                "identity": identity.describe(row["id"]),
            }
            for row in rows
        ]
