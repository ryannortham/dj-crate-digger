from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

from crate_digger.track_utils import (
    AffinityArtist,
    compact_unique,
    context_list_value,
    is_unknown_track,
    match_title_credits,
    selector_from_tracklist_title,
)
from crate_digger.models import CurationDecision, Discovery, LibraryTrack, RekordboxTrack
from crate_digger.normalise import canonical_key
from crate_digger.rekordbox import canonical_rekordbox_artist, split_rekordbox_artists


def _normalised_score(value: int | float, cap: int | float) -> float:
    if cap <= 0:
        return 0.0
    return min(float(value), float(cap)) / float(cap)


def _cutoff_iso(days: int | None) -> str | None:
    if not days or days <= 0:
        return None
    return (datetime.now(UTC) - timedelta(days=days)).isoformat()


SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    command TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    message TEXT
);
CREATE TABLE IF NOT EXISTS library_tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artist TEXT NOT NULL,
    title TEXT NOT NULL,
    album_artist TEXT,
    year TEXT,
    genre TEXT,
    path TEXT NOT NULL UNIQUE,
    mtime REAL,
    size INTEGER,
    canonical_artist TEXT NOT NULL,
    canonical_title TEXT NOT NULL,
    canonical_key TEXT NOT NULL,
    scanned_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS anchor_artists (
    canonical_artist TEXT PRIMARY KEY,
    display_artist TEXT NOT NULL,
    track_count INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rekordbox_tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id TEXT UNIQUE,
    artist TEXT NOT NULL,
    title TEXT NOT NULL,
    genre TEXT,
    year INTEGER,
    bpm REAL,
    date_added TEXT,
    play_count INTEGER NOT NULL,
    rating INTEGER NOT NULL,
    key TEXT,
    comments TEXT,
    location TEXT,
    canonical_artist TEXT NOT NULL,
    canonical_title TEXT NOT NULL,
    canonical_key TEXT NOT NULL,
    imported_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS artist_scores (
    canonical_artist TEXT PRIMARY KEY,
    display_artist TEXT NOT NULL,
    track_count INTEGER NOT NULL,
    newest_added TEXT,
    newest_year INTEGER,
    total_plays INTEGER NOT NULL,
    rated_tracks INTEGER NOT NULL,
    lifetime_track_count INTEGER NOT NULL DEFAULT 0,
    lifetime_total_plays INTEGER NOT NULL DEFAULT 0,
    lifetime_rated_tracks INTEGER NOT NULL DEFAULT 0,
    priority_score REAL NOT NULL DEFAULT 0,
    in_recent_window INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS candidate_tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artist TEXT NOT NULL,
    title TEXT NOT NULL,
    canonical_artist TEXT NOT NULL,
    canonical_title TEXT NOT NULL,
    canonical_key TEXT NOT NULL UNIQUE,
    release_date TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS discoveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER NOT NULL,
    source TEXT NOT NULL,
    source_url TEXT NOT NULL,
    context_json TEXT NOT NULL,
    context_hash TEXT NOT NULL,
    discovered_at TEXT NOT NULL,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id),
    UNIQUE(candidate_id, source, source_url, context_hash)
);
CREATE TABLE IF NOT EXISTS evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER NOT NULL UNIQUE,
    approved INTEGER NOT NULL,
    score INTEGER NOT NULL,
    reason TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    risk_flags_json TEXT NOT NULL,
    evaluated_at TEXT NOT NULL,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id)
);
CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    canonical_name TEXT NOT NULL UNIQUE,
    tidal_url TEXT,
    image_url TEXT,
    last_updated_at TEXT
);
CREATE TABLE IF NOT EXISTS candidate_artists (
    candidate_id INTEGER NOT NULL,
    entity_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id) ON DELETE CASCADE,
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE,
    UNIQUE(candidate_id, entity_id, role)
);
CREATE TABLE IF NOT EXISTS discovery_selectors (
    discovery_id INTEGER NOT NULL,
    entity_id INTEGER NOT NULL,
    FOREIGN KEY(discovery_id) REFERENCES discoveries(id) ON DELETE CASCADE,
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE,
    UNIQUE(discovery_id, entity_id)
);
CREATE TABLE IF NOT EXISTS tidal_matches (
    candidate_id INTEGER PRIMARY KEY,
    tidal_track_id TEXT NOT NULL,
    tidal_artist TEXT NOT NULL,
    tidal_title TEXT NOT NULL,
    tidal_url TEXT,
    match_score INTEGER NOT NULL,
    matched_at TEXT NOT NULL,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id)
);
CREATE TABLE IF NOT EXISTS playlist_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER NOT NULL,
    tidal_track_id TEXT NOT NULL,
    playlist_id TEXT NOT NULL,
    added_at TEXT NOT NULL,
    removed_at TEXT,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id)
);
CREATE TABLE IF NOT EXISTS report_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_type TEXT NOT NULL,
    title TEXT NOT NULL,
    output_format TEXT NOT NULL,
    parameters_json TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    generated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS anchor_search_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    canonical_artist TEXT NOT NULL,
    display_artist TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    outcome TEXT NOT NULL,
    new_sets_loaded INTEGER NOT NULL DEFAULT 0,
    known_sets_skipped INTEGER NOT NULL DEFAULT 0,
    old_sets_skipped INTEGER NOT NULL DEFAULT 0,
    undated_sets_skipped INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT "",
    UNIQUE(source, canonical_artist)
);
CREATE TABLE IF NOT EXISTS tidal_search_attempts (
    candidate_id INTEGER PRIMARY KEY,
    last_attempted_at TEXT NOT NULL,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id)
);
"""


class Database:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            self._migrate(conn)

    def _migrate(self, conn: sqlite3.Connection) -> None:
        anchor_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(anchor_search_checks)").fetchall()
        }
        expected_anchor_columns = {
            "id",
            "source",
            "canonical_artist",
            "display_artist",
            "checked_at",
            "outcome",
            "new_sets_loaded",
            "known_sets_skipped",
            "old_sets_skipped",
            "undated_sets_skipped",
            "message",
        }
        if anchor_columns and anchor_columns != expected_anchor_columns:
            conn.execute("ALTER TABLE anchor_search_checks RENAME TO anchor_search_checks_legacy")
            conn.execute(
                """
                CREATE TABLE anchor_search_checks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    canonical_artist TEXT NOT NULL,
                    display_artist TEXT NOT NULL,
                    checked_at TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    new_sets_loaded INTEGER NOT NULL DEFAULT 0,
                    known_sets_skipped INTEGER NOT NULL DEFAULT 0,
                    old_sets_skipped INTEGER NOT NULL DEFAULT 0,
                    undated_sets_skipped INTEGER NOT NULL DEFAULT 0,
                    message TEXT NOT NULL DEFAULT "",
                    UNIQUE(source, canonical_artist)
                )
                """
            )
            conn.execute(
                """
                INSERT INTO anchor_search_checks (
                    source, canonical_artist, display_artist, checked_at, outcome,
                    new_sets_loaded, known_sets_skipped, old_sets_skipped,
                    undated_sets_skipped, message
                )
                SELECT
                    source,
                    canonical_artist,
                    display_artist,
                    checked_at,
                    outcome,
                    COALESCE(loaded_count, 0),
                    0,
                    0,
                    0,
                    ""
                FROM anchor_search_checks_legacy
                """
            )
            conn.execute("DROP TABLE anchor_search_checks_legacy")
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_anchor_search_checks_source_artist_checked_at
            ON anchor_search_checks(source, canonical_artist, checked_at DESC)
            """
        )
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(artist_scores)").fetchall()
        }
        if "priority_score" not in columns:
            conn.execute(
                "ALTER TABLE artist_scores ADD COLUMN priority_score REAL NOT NULL DEFAULT 0"
            )
        if "in_recent_window" not in columns:
            conn.execute(
                "ALTER TABLE artist_scores ADD COLUMN in_recent_window INTEGER NOT NULL DEFAULT 0"
            )
        for column in (
            "lifetime_track_count",
            "lifetime_total_plays",
            "lifetime_rated_tracks",
        ):
            if column not in columns:
                try:
                    conn.execute(
                        f"ALTER TABLE artist_scores ADD COLUMN {column} INTEGER NOT NULL DEFAULT 0"
                    )
                except sqlite3.OperationalError as error:
                    if "duplicate column name" not in str(error).lower():
                        raise

        entity_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(entities)").fetchall()
        }
        for column in ("tidal_url", "image_url", "last_updated_at"):
            if column not in entity_columns:
                with suppress(sqlite3.OperationalError):
                    conn.execute(f"ALTER TABLE entities ADD COLUMN {column} TEXT")
        tidal_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(tidal_matches)").fetchall()
        }
        if "tidal_url" not in tidal_columns:
            with suppress(sqlite3.OperationalError):
                conn.execute("ALTER TABLE tidal_matches ADD COLUMN tidal_url TEXT")
        if "album_art_url" not in tidal_columns:
            with suppress(sqlite3.OperationalError):
                conn.execute("ALTER TABLE tidal_matches ADD COLUMN album_art_url TEXT")

        # Backfill entities if empty
        has_entities = conn.execute("SELECT 1 FROM entities LIMIT 1").fetchone()
        has_candidates = conn.execute("SELECT 1 FROM candidate_tracks LIMIT 1").fetchone()
        if has_candidates and not has_entities:
            from crate_digger.track_utils import extract_title_credits
            from crate_digger.normalise import ARTIST_SPLIT_RE

            candidates = conn.execute("SELECT id, artist, title FROM candidate_tracks").fetchall()
            for cand in candidates:
                for part in ARTIST_SPLIT_RE.split(cand["artist"]):
                    if part.strip():
                        ent_id = self._get_or_create_entity(conn, part.strip())
                        if ent_id:
                            conn.execute(
                                "INSERT OR IGNORE INTO candidate_artists "
                                "(candidate_id, entity_id, role) VALUES (?, ?, ?)",
                                (cand["id"], ent_id, "primary"),
                            )
                for credit_artist, kind in extract_title_credits(cand["title"]):
                    for part in ARTIST_SPLIT_RE.split(credit_artist):
                        if part.strip():
                            ent_id = self._get_or_create_entity(conn, part.strip())
                            if ent_id:
                                conn.execute(
                                    "INSERT OR IGNORE INTO candidate_artists "
                                    "(candidate_id, entity_id, role) VALUES (?, ?, ?)",
                                    (cand["id"], ent_id, kind),
                                )

            discoveries = conn.execute("SELECT id, context_json FROM discoveries").fetchall()
            for disc in discoveries:
                ctx = json.loads(disc["context_json"])
                tl_title = ctx.get("tracklist_title")
                if tl_title:
                    raw_selector = selector_from_tracklist_title(str(tl_title))
                    if raw_selector:
                        for part in ARTIST_SPLIT_RE.split(raw_selector):
                            if part.strip():
                                ent_id = self._get_or_create_entity(conn, part.strip())
                                if ent_id:
                                    conn.execute(
                                        "INSERT OR IGNORE INTO discovery_selectors "
                                        "(discovery_id, entity_id) VALUES (?, ?)",
                                        (disc["id"], ent_id),
                                    )
        conn.execute(
            """
            DELETE FROM discoveries
            WHERE id NOT IN (
                SELECT MIN(id)
                FROM discoveries
                GROUP BY candidate_id, source, source_url
            )
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_discoveries_candidate_source_url
            ON discoveries(candidate_id, source, source_url)
            """
        )

    def upsert_library_tracks(self, tracks: list[LibraryTrack]) -> None:
        now = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO library_tracks (
                    artist, title, album_artist, year, genre, path, mtime, size,
                    canonical_artist, canonical_title, canonical_key, scanned_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    artist=excluded.artist,
                    title=excluded.title,
                    album_artist=excluded.album_artist,
                    year=excluded.year,
                    genre=excluded.genre,
                    mtime=excluded.mtime,
                    size=excluded.size,
                    canonical_artist=excluded.canonical_artist,
                    canonical_title=excluded.canonical_title,
                    canonical_key=excluded.canonical_key,
                    scanned_at=excluded.scanned_at
                """,
                [
                    (
                        t.artist,
                        t.title,
                        t.album_artist,
                        t.year,
                        t.genre,
                        t.path,
                        t.mtime,
                        t.size,
                        t.canonical_artist,
                        t.canonical_title,
                        t.canonical_key,
                        now,
                    )
                    for t in tracks
                ],
            )
            conn.execute("DELETE FROM anchor_artists")
            conn.execute(
                """
                INSERT INTO anchor_artists (
                    canonical_artist, display_artist, track_count, updated_at
                )
                SELECT canonical_artist, MIN(artist), COUNT(*), ?
                FROM library_tracks
                GROUP BY canonical_artist
                """,
                (now,),
            )

    def owned_keys(self) -> set[str]:
        with self.connect() as conn:
            return {
                row["canonical_key"]
                for row in conn.execute("SELECT canonical_key FROM library_tracks")
            }

    def candidate_keys(self) -> set[str]:
        with self.connect() as conn:
            return {
                row["canonical_key"]
                for row in conn.execute("SELECT canonical_key FROM candidate_tracks")
            }

    def discovery_source_urls(self, source: str | None = None) -> set[str]:
        sql = "SELECT DISTINCT source_url FROM discoveries"
        params: tuple[str, ...] = ()
        if source:
            sql += " WHERE source = ?"
            params = (source,)
        with self.connect() as conn:
            return {row["source_url"] for row in conn.execute(sql, params)}

    def save_report_snapshot(
        self,
        report_type: str,
        title: str,
        output_format: str,
        parameters: dict[str, object],
        payload: dict[str, object],
    ) -> int:
        generated_at = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO report_snapshots (
                    report_type, title, output_format, parameters_json,
                    payload_json, generated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    report_type,
                    title,
                    output_format,
                    json.dumps(parameters, sort_keys=True),
                    json.dumps(payload, sort_keys=True),
                    generated_at,
                ),
            )
            return int(cursor.lastrowid)

    def report_snapshot_rows(self, limit: int = 50) -> list[dict[str, object]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, report_type, title, output_format, parameters_json, generated_at
                FROM report_snapshots
                ORDER BY generated_at DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "report_type": row["report_type"],
                "title": row["title"],
                "output_format": row["output_format"],
                "parameters": json.loads(row["parameters_json"]),
                "generated_at": row["generated_at"],
            }
            for row in rows
        ]

    def report_snapshot(self, report_id: int) -> dict[str, object] | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT id, report_type, title, output_format, parameters_json,
                       payload_json, generated_at
                FROM report_snapshots
                WHERE id = ?
                """,
                (report_id,),
            ).fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "report_type": row["report_type"],
            "title": row["title"],
            "output_format": row["output_format"],
            "parameters": json.loads(row["parameters_json"]),
            "payload": json.loads(row["payload_json"]),
            "generated_at": row["generated_at"],
        }

    def get_artist_priority(self, artist: str) -> float:
        from crate_digger.rekordbox import canonical_rekordbox_artist

        canonical = canonical_rekordbox_artist(artist)
        with self.connect() as conn:
            row = conn.execute(
                "SELECT priority_score FROM artist_scores WHERE canonical_artist = ?",
                (canonical,),
            ).fetchone()
            return float(row["priority_score"]) if row else 0.0

    def top_affinity_artists(self, limit: int = 200) -> list[AffinityArtist]:
        with self.connect() as conn:
            return [
                AffinityArtist(
                    artist=row["display_artist"],
                    canonical_artist=row["canonical_artist"],
                    priority_score=float(row["priority_score"]),
                )
                for row in conn.execute(
                    """
                    SELECT canonical_artist, display_artist, priority_score
                    FROM artist_scores
                    ORDER BY priority_score DESC, track_count DESC, total_plays DESC,
                             display_artist
                    LIMIT ?
                    """,
                    (limit,),
                )
            ]

    def top_affinity_artist_rows(self, limit: int) -> list[dict[str, object]]:
        with self.connect() as conn:
            return [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT display_artist AS artist, priority_score, track_count,
                           total_plays AS plays, rated_tracks AS rated, newest_added AS last_added
                    FROM artist_scores
                    ORDER BY priority_score DESC, track_count DESC, total_plays DESC,
                             display_artist
                    LIMIT ?
                    """,
                    (limit,),
                )
            ]

    def top_played_track_rows(self, limit: int) -> list[dict[str, object]]:
        with self.connect() as conn:
            return [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT artist, title, play_count AS plays, rating, genre, date_added
                    FROM rekordbox_tracks
                    WHERE play_count > 0 OR rating > 0
                    ORDER BY play_count DESC, rating DESC, date_added DESC, artist, title
                    LIMIT ?
                    """,
                    (limit,),
                )
            ]

    def anchor_artists(self, limit: int | None = None) -> list[str]:
        sql = """
            SELECT display_artist
            FROM artist_scores
            WHERE in_recent_window = 1
            ORDER BY priority_score DESC, track_count DESC, total_plays DESC,
                     rated_tracks DESC, newest_added DESC, display_artist
        """
        params: tuple[int, ...] = ()
        if limit:
            sql += " LIMIT ?"
            params = (limit,)
        with self.connect() as conn:
            rows = [row["display_artist"] for row in conn.execute(sql, params)]
            if rows:
                return rows
            fallback_sql = """
                SELECT display_artist
                FROM anchor_artists
                ORDER BY track_count DESC, display_artist
            """
            if limit:
                fallback_sql += " LIMIT ?"
            return [row["display_artist"] for row in conn.execute(fallback_sql, params)]

    def eligible_anchor_artists(
        self,
        source: str,
        cooldowns: dict[str, int],
        limit: int | None = None,
        backfill_cap: int = 0,
        respect_cooldown: bool = True,
        min_priority_score: float = 0.0,
    ) -> tuple[list[str], int]:
        return self._get_eligible_with_priority(
            source,
            cooldowns,
            limit,
            backfill_cap,
            respect_cooldown,
            min_priority_score,
        )

    def _get_eligible_with_priority(
        self,
        source: str,
        cooldowns: dict[str, int],
        limit: int | None,
        backfill_cap: int,
        respect_cooldown: bool,
        min_priority_score: float,
    ) -> tuple[list[str], int]:
        with self.connect() as conn:
            candidates = list(
                conn.execute(
                    """
                    SELECT display_artist, in_recent_window, priority_score
                    FROM artist_scores
                    ORDER BY in_recent_window DESC, priority_score DESC
                    """
                )
            )
            checks = {
                row["canonical_artist"]: row
                for row in conn.execute(
                    """
                    SELECT canonical_artist, checked_at, outcome
                    FROM anchor_search_checks
                    WHERE source = ?
                    """,
                    (source,),
                )
            }

        now = datetime.now(UTC)

        available_anchors: list[str] = []
        available_backfill: list[str] = []
        cooled_down = 0

        for cand in candidates:
            # Apply priority threshold filter
            if cand["priority_score"] < min_priority_score:
                continue

            canonical, _, _ = canonical_key(cand["display_artist"], "")
            check = checks.get(canonical)
            if (
                respect_cooldown
                and check
                and self._anchor_check_is_cooled_down(check, now, cooldowns)
            ):
                cooled_down += 1
                continue

            if cand["in_recent_window"]:
                available_anchors.append(cand["display_artist"])
            else:
                available_backfill.append(cand["display_artist"])

        if limit is None:
            return available_anchors + available_backfill, cooled_down

        final_list = list(available_anchors[:limit])
        needed = limit - len(final_list)
        if needed > 0 and backfill_cap > 0:
            final_list.extend(available_backfill[: min(needed, backfill_cap)])

        return final_list, cooled_down

    @staticmethod
    def _anchor_check_is_cooled_down(
        check: sqlite3.Row, now: datetime, cooldowns: dict[str, int]
    ) -> bool:
        checked_at = datetime.fromisoformat(check["checked_at"])
        if checked_at.tzinfo is None:
            checked_at = checked_at.replace(tzinfo=UTC)
        outcome = str(check["outcome"])
        hours = cooldowns.get(outcome, cooldowns.get("empty", 72))
        if hours <= 0:
            return False
        return now - checked_at < timedelta(hours=hours)

    def save_anchor_search_checks(self, source: str, checks: list[dict[str, object]]) -> None:
        checked_at = datetime.now(UTC).isoformat()
        with self.connect() as conn:
            conn.executemany(
                """
                INSERT INTO anchor_search_checks (
                    source, canonical_artist, display_artist, checked_at, outcome,
                    new_sets_loaded, known_sets_skipped, old_sets_skipped,
                    undated_sets_skipped, message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source, canonical_artist) DO UPDATE SET
                    display_artist=excluded.display_artist,
                    checked_at=excluded.checked_at,
                    outcome=excluded.outcome,
                    new_sets_loaded=excluded.new_sets_loaded,
                    known_sets_skipped=excluded.known_sets_skipped,
                    old_sets_skipped=excluded.old_sets_skipped,
                    undated_sets_skipped=excluded.undated_sets_skipped,
                    message=excluded.message
                """,
                [
                    (
                        source,
                        canonical_key(str(check["artist"]), "")[0],
                        str(check["artist"]),
                        checked_at,
                        str(check["outcome"]),
                        int(check.get("loaded", 0)),
                        int(check.get("known", 0)),
                        int(check.get("old", 0)),
                        int(check.get("undated", 0)),
                        str(check.get("message") or ""),
                    )
                    for check in checks
                ],
            )

    def anchor_search_check_rows(
        self, source: str = "1001tracklists", limit: int = 30
    ) -> list[dict[str, object]]:
        with self.connect() as conn:
            return [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT display_artist AS artist, checked_at, outcome,
                           new_sets_loaded, known_sets_skipped, old_sets_skipped,
                           undated_sets_skipped, message
                    FROM anchor_search_checks
                    WHERE source = ?
                    ORDER BY checked_at DESC, display_artist
                    LIMIT ?
                    """,
                    (source, limit),
                )
            ]

    def upsert_rekordbox_tracks(
        self,
        tracks: list[RekordboxTrack],
        recent_track_window: int = 100,
        weights: dict[str, float] | None = None,
        caps: dict[str, int] | None = None,
    ) -> None:
        now = datetime.now(UTC).isoformat()
        weights = weights or {
            "track_count": 55.0,
            "play_count": 25.0,
            "rating": 10.0,
            "lifetime": 10.0,
            "recency": 0.0,
        }
        caps = caps or {"track_count": 10, "play_count": 20, "rated_tracks": 3}
        recent_tracks = sorted(
            tracks,
            key=lambda track: (track.date_added or "", track.year or 0, track.artist, track.title),
            reverse=True,
        )[:recent_track_window]
        recent_track_ids = {id(track) for track in recent_tracks}
        recent_artists: set[str] = set()
        newest_recent_date = recent_tracks[0].date_added if recent_tracks else None
        for track in recent_tracks:
            for artist in split_rekordbox_artists(track.artist):
                canonical_artist = canonical_rekordbox_artist(artist)
                if canonical_artist:
                    recent_artists.add(canonical_artist)
        with self.connect() as conn:
            conn.execute("DELETE FROM rekordbox_tracks")
            conn.executemany(
                """
                INSERT INTO rekordbox_tracks (
                    track_id, artist, title, genre, year, bpm, date_added, play_count,
                    rating, key, comments, location, canonical_artist, canonical_title,
                    canonical_key, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        track.track_id,
                        track.artist,
                        track.title,
                        track.genre,
                        track.year,
                        track.bpm,
                        track.date_added,
                        track.play_count,
                        track.rating,
                        track.key,
                        track.comments,
                        track.location,
                        track.canonical_artist,
                        track.canonical_title,
                        track.canonical_key,
                        now,
                    )
                    for track in tracks
                ],
            )
            conn.execute("DELETE FROM artist_scores")
            scores: dict[str, dict[str, object]] = {}
            for track in tracks:
                track_is_recent = id(track) in recent_track_ids
                for artist in split_rekordbox_artists(track.artist):
                    canonical_artist = canonical_rekordbox_artist(artist)
                    if not canonical_artist:
                        continue
                    score = scores.setdefault(
                        canonical_artist,
                        {
                            "display_artist": artist,
                            "track_count": 0,
                            "newest_added": None,
                            "newest_year": None,
                            "total_plays": 0,
                            "rated_tracks": 0,
                            "lifetime_track_count": 0,
                            "lifetime_total_plays": 0,
                            "lifetime_rated_tracks": 0,
                            "in_recent_window": canonical_artist in recent_artists,
                            "in_newest_recent_date": False,
                        },
                    )
                    score["lifetime_track_count"] = int(score["lifetime_track_count"]) + 1
                    score["lifetime_total_plays"] = (
                        int(score["lifetime_total_plays"]) + track.play_count
                    )
                    if track_is_recent:
                        score["track_count"] = int(score["track_count"]) + 1
                        score["total_plays"] = int(score["total_plays"]) + track.play_count
                    if track.rating > 0:
                        score["lifetime_rated_tracks"] = int(score["lifetime_rated_tracks"]) + 1
                        if track_is_recent:
                            score["rated_tracks"] = int(score["rated_tracks"]) + 1
                    if track.date_added and (
                        not score["newest_added"] or track.date_added > str(score["newest_added"])
                    ):
                        score["newest_added"] = track.date_added
                    if track.year and (
                        not score["newest_year"] or track.year > int(score["newest_year"])
                    ):
                        score["newest_year"] = track.year
                    if canonical_artist in recent_artists:
                        score["in_recent_window"] = True
                    if newest_recent_date and track.date_added == newest_recent_date:
                        score["in_newest_recent_date"] = True
            for score in scores.values():
                score["priority_score"] = round(
                    _normalised_score(int(score["track_count"]), caps["track_count"])
                    * weights["track_count"]
                    + _normalised_score(int(score["total_plays"]), caps["play_count"])
                    * weights["play_count"]
                    + _normalised_score(int(score["rated_tracks"]), caps["rated_tracks"])
                    * weights["rating"]
                    + _normalised_score(int(score["lifetime_track_count"]), caps["track_count"])
                    * weights.get("lifetime", 0.0)
                    + (1.0 if score["in_newest_recent_date"] else 0.0) * weights["recency"],
                    2,
                )
            conn.executemany(
                """
                INSERT INTO artist_scores (
                    canonical_artist, display_artist, track_count, newest_added,
                    newest_year, total_plays, rated_tracks, lifetime_track_count,
                    lifetime_total_plays, lifetime_rated_tracks, priority_score,
                    in_recent_window, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        canonical_artist,
                        str(score["display_artist"]),
                        int(score["track_count"]),
                        score["newest_added"],
                        score["newest_year"],
                        int(score["total_plays"]),
                        int(score["rated_tracks"]),
                        int(score["lifetime_track_count"]),
                        int(score["lifetime_total_plays"]),
                        int(score["lifetime_rated_tracks"]),
                        float(score["priority_score"]),
                        int(bool(score["in_recent_window"])),
                        now,
                    )
                    for canonical_artist, score in scores.items()
                ],
            )

    def rekordbox_summary(self) -> dict[str, int]:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS tracks,
                    COUNT(DISTINCT canonical_artist) AS canonical_artists,
                    SUM(CASE WHEN play_count > 0 THEN 1 ELSE 0 END) AS played_tracks,
                    SUM(CASE WHEN rating > 0 THEN 1 ELSE 0 END) AS rated_tracks,
                    SUM(CASE WHEN date_added IS NOT NULL THEN 1 ELSE 0 END) AS dated_tracks
                FROM rekordbox_tracks
                """
            ).fetchone()
            return {key: value or 0 for key, value in dict(row).items()}

    def artist_priority_rows(self, limit: int) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT display_artist, priority_score, track_count, newest_added,
                           newest_year, total_plays, rated_tracks
                    FROM artist_scores
                    WHERE in_recent_window = 1
                    ORDER BY priority_score DESC, track_count DESC, total_plays DESC,
                             rated_tracks DESC, newest_added DESC, display_artist
                    LIMIT ?
                    """,
                    (limit,),
                )
            )

    def rekordbox_track_rows(self, sort: str, limit: int) -> list[sqlite3.Row]:
        from crate_digger.enums import TrackSortEnum
        
        order_by = {
            TrackSortEnum.DATE_ADDED.value: "date_added DESC, year DESC, artist, title",
            TrackSortEnum.YEAR.value: "year DESC, date_added DESC, artist, title",
            TrackSortEnum.PLAYS.value: "play_count DESC, date_added DESC, artist, title",
            TrackSortEnum.ARTIST.value: "artist, title",
        }.get(sort)
        if order_by is None:
            raise ValueError(f"Unsupported sort: {sort}")
        with self.connect() as conn:
            return list(
                conn.execute(
                    f"""
                    SELECT date_added, year, play_count, rating, artist, title, genre, key
                    FROM rekordbox_tracks
                    ORDER BY {order_by}
                    LIMIT ?
                    """,
                    (limit,),
                )
            )

    def _get_or_create_entity(self, conn: sqlite3.Connection, name: str) -> int:
        from crate_digger.normalise import clean_token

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

    def upsert_discovery(self, discovery: Discovery, key_override: str | None = None) -> bool:
        if is_unknown_track(discovery.artist, discovery.title):
            return False
        if key_override:
            canonical_artist, canonical_title = key_override.split(":", maxsplit=1)
            key = key_override
        else:
            canonical_artist, canonical_title, key = canonical_key(
                discovery.artist, discovery.title
            )
        now = datetime.now(UTC).isoformat()
        context_json = json.dumps(discovery.context, sort_keys=True)
        context_hash = sha256(context_json.encode("utf-8")).hexdigest()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO candidate_tracks (
                    artist, title, canonical_artist, canonical_title, canonical_key,
                    release_date, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(canonical_key) DO UPDATE SET updated_at=excluded.updated_at
                """,
                (
                    discovery.artist,
                    discovery.title,
                    canonical_artist,
                    canonical_title,
                    key,
                    discovery.release_date,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT id FROM candidate_tracks WHERE canonical_key = ?", (key,)
            ).fetchone()
            candidate_id = row["id"]

            # Extract and save artist entities
            from crate_digger.track_utils import extract_title_credits
            from crate_digger.normalise import ARTIST_SPLIT_RE, split_artist_presentation

            # Use original artist presentation string for splitting
            primary_artist, project_name = split_artist_presentation(discovery.artist)

            # Helper to split by joiners (feat, &, etc) and create entities
            def _create_artist_entities(artist_str, role="primary"):
                # Ensure artist_str is a valid string before splitting
                if not artist_str:
                    return
                for part in ARTIST_SPLIT_RE.split(artist_str):
                    part = part.strip()
                    if not part:
                        continue
                    entity_id = self._get_or_create_entity(conn, part)
                    if entity_id:
                        conn.execute(
                            "INSERT OR IGNORE INTO candidate_artists "
                            "(candidate_id, entity_id, role) VALUES (?, ?, ?)",
                            (candidate_id, entity_id, role),
                        )

            # Create entities for both primary artist AND project
            _create_artist_entities(primary_artist)
            if project_name:
                _create_artist_entities(project_name)

            for credit_artist, kind in extract_title_credits(discovery.title):
                _create_artist_entities(credit_artist, role=kind)

            try:
                conn.execute(
                    """
                    INSERT INTO discoveries (
                        candidate_id, source, source_url, context_json, context_hash, discovered_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        candidate_id,
                        discovery.source,
                        discovery.source_url,
                        context_json,
                        context_hash,
                        discovery.discovered_at.isoformat(),
                    ),
                )
                discovery_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

                # Extract and save selectors
                tracklist_title = discovery.context.get("tracklist_title")
                if tracklist_title:
                    raw_selector = selector_from_tracklist_title(str(tracklist_title))
                    if raw_selector:
                        selector_parts = ARTIST_SPLIT_RE.split(raw_selector)
                        for part in selector_parts:
                            part = part.strip()
                            if not part:
                                continue
                            entity_id = self._get_or_create_entity(conn, part)
                            if entity_id:
                                conn.execute(
                                    "INSERT OR IGNORE INTO discovery_selectors "
                                    "(discovery_id, entity_id) VALUES (?, ?)",
                                    (discovery_id, entity_id),
                                )

                return True
            except sqlite3.IntegrityError:
                return False

    def prune_unknown_candidates(self) -> int:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT id, artist, title
                FROM candidate_tracks
                """
            ).fetchall()
            candidate_ids = [
                row["id"] for row in rows if is_unknown_track(row["artist"], row["title"])
            ]
            if not candidate_ids:
                return 0
            placeholders = ",".join("?" for _ in candidate_ids)
            for table in ("playlist_entries", "tidal_matches", "evaluations", "discoveries"):
                conn.execute(
                    f"DELETE FROM {table} WHERE candidate_id IN ({placeholders})",
                    candidate_ids,
                )
            conn.execute(
                f"DELETE FROM candidate_tracks WHERE id IN ({placeholders})",
                candidate_ids,
            )
            return len(candidate_ids)

    def unevaluated_candidates(
        self,
        limit: int,
        recent_days: int | None = None,
        suppress_reported_days: int | None = None,
    ) -> list[sqlite3.Row]:
        cutoff = _cutoff_iso(recent_days)
        recent_filter = "AND d.discovered_at >= ?" if cutoff else ""
        reported_cutoff = _cutoff_iso(suppress_reported_days)
        reported_filter = ""
        if reported_cutoff:
            reported_filter = """
                AND NOT EXISTS (
                    SELECT 1
                    FROM report_snapshots rs,
                         json_each(rs.payload_json, '$.rows') reported
                    WHERE rs.report_type IN ('candidates', 'investigation-list')
                      AND rs.generated_at >= ?
                      AND (
                          json_extract(reported.value, '$.canonical_key') = c.canonical_key
                          OR (
                              json_extract(reported.value, '$.canonical_key') IS NULL
                              AND json_extract(reported.value, '$.artist') = c.artist
                              AND json_extract(reported.value, '$.title') = c.title
                          )
                      )
                )
            """
        params_list: list[object] = []
        if cutoff:
            params_list.append(cutoff)
        if reported_cutoff:
            params_list.append(reported_cutoff)
        params_list.append(limit)
        with self.connect() as conn:
            return list(
                conn.execute(
                    f"""
                    SELECT c.*, COUNT(d.id) AS discovery_count,
                           COUNT(DISTINCT d.source_url) AS recent_sets,
                           MAX(d.discovered_at) AS last_discovered_at,
                           tm.tidal_track_id, tm.tidal_artist, tm.tidal_title,
                           tm.tidal_url, tm.album_art_url, tm.match_score AS tidal_match_score
                    FROM candidate_tracks c
                    JOIN discoveries d ON d.candidate_id = c.id
                    LEFT JOIN evaluations e ON e.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    WHERE e.id IS NULL AND l.id IS NULL AND LOWER(TRIM(c.title)) != 'id'
                          {recent_filter}
                          {reported_filter}
                    GROUP BY c.id
                    ORDER BY recent_sets DESC, discovery_count DESC, last_discovered_at DESC,
                             c.updated_at DESC
                    LIMIT ?
                    """,
                    tuple(params_list),
                )
            )

    def rejected_candidates(self, limit: int) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT c.*, COUNT(d.id) AS discovery_count
                    FROM candidate_tracks c
                    JOIN discoveries d ON d.candidate_id = c.id
                    JOIN evaluations e ON e.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                    WHERE e.approved = 0 AND l.id IS NULL AND LOWER(TRIM(c.title)) != 'id'
                    GROUP BY c.id
                    ORDER BY e.evaluated_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                )
            )

    def candidate_contexts(
        self, candidate_id: int, limit: int = 5, recent_days: int | None = None
    ) -> list[dict[str, object]]:
        cutoff = _cutoff_iso(recent_days)
        recent_filter = "AND discovered_at >= ?" if cutoff else ""
        params: tuple[object, ...] = (
            (candidate_id, cutoff, limit) if cutoff else (candidate_id, limit)
        )
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT source, source_url, context_json, discovered_at
                FROM discoveries
                WHERE candidate_id = ? {recent_filter}
                ORDER BY discovered_at DESC
                LIMIT ?
                """,
                params,
            )
            return [
                {
                    "source": row["source"],
                    "source_url": row["source_url"],
                    "context": json.loads(row["context_json"]),
                    "discovered_at": row["discovered_at"],
                }
                for row in rows
            ]

    def candidate_signal(
        self, candidate_id: int, title: str, recent_days: int | None = None
    ) -> dict[str, object]:
        contexts = self.candidate_contexts(candidate_id, limit=25, recent_days=recent_days)
        source_urls: list[str] = []
        tracklist_map: dict[str, str] = {}
        selectors: list[str] = []
        genres: list[str] = []
        for context_row in contexts:
            source_url = str(context_row["source_url"])
            if source_url not in source_urls:
                source_urls.append(source_url)
            context = context_row["context"]
            if not isinstance(context, dict):
                continue
            tracklist_title = context.get("tracklist_title")
            if tracklist_title:
                title_text = str(tracklist_title)
                if title_text not in tracklist_map:
                    tracklist_map[title_text] = source_url
                selector = selector_from_tracklist_title(title_text)
                if selector and selector not in selectors:
                    selectors.append(selector)
            for genre in context_list_value(context, "genres"):
                if genre not in genres:
                    genres.append(genre)
        matched_remixers = match_title_credits(title, self.top_affinity_artists())
        return {
            "set_count": len(source_urls),
            "selectors": selectors,
            "selectors_summary": compact_unique(selectors),
            "tracklists": [{"title": t, "url": u} for t, u in tracklist_map.items()],
            "tracklist_titles": list(tracklist_map.keys()),
            "tracklist_titles_summary": compact_unique(list(tracklist_map.keys())),
            "genres": genres,
            "genres_summary": compact_unique(genres),
            "matched_remixers": [match.__dict__ for match in matched_remixers],
            "matched_remixers_summary": compact_unique(
                [f"{match.matched_artist} {match.credit_type}" for match in matched_remixers]
            ),
        }

    def save_evaluation(self, candidate_id: int, decision: CurationDecision) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO evaluations (
                    candidate_id, approved, score, reason, tags_json, risk_flags_json, evaluated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(candidate_id) DO UPDATE SET
                    approved=excluded.approved,
                    score=excluded.score,
                    reason=excluded.reason,
                    tags_json=excluded.tags_json,
                    risk_flags_json=excluded.risk_flags_json,
                    evaluated_at=excluded.evaluated_at
                """,
                (
                    candidate_id,
                    int(decision.approved),
                    decision.score,
                    decision.reason,
                    json.dumps(decision.tags),
                    json.dumps(decision.risk_flags),
                    datetime.now(UTC).isoformat(),
                ),
            )

    def candidate_report_rows(
        self,
        status: str,
        limit: int,
        recent_days: int | None = None,
        suppress_reported_days: int | None = None,
    ) -> list[sqlite3.Row]:
        where = "e.id IS NULL"
        cutoff = _cutoff_iso(recent_days)
        recent_join_filter = "AND d.discovered_at >= ?" if cutoff else ""

        reported_cutoff = _cutoff_iso(suppress_reported_days)
        reported_filter = ""
        if reported_cutoff:
            reported_filter = """
                AND NOT EXISTS (
                    SELECT 1
                    FROM report_snapshots rs,
                         json_each(rs.payload_json, '$.rows') reported
                    WHERE rs.report_type IN ('candidates', 'investigation-list')
                      AND rs.generated_at >= ?
                      AND (
                          json_extract(reported.value, '$.canonical_key') = c.canonical_key
                          OR (
                              json_extract(reported.value, '$.canonical_key') IS NULL
                              AND json_extract(reported.value, '$.artist') = c.artist
                              AND json_extract(reported.value, '$.title') = c.title
                          )
                      )
                )
            """

        params_list: list[object] = []
        if cutoff:
            params_list.append(cutoff)
        if reported_cutoff:
            params_list.append(reported_cutoff)
        params_list.append(limit)

        if status == "approved":
            where = "e.approved = 1"
        elif status == "rejected":
            where = "e.approved = 0"
        elif status == "evaluated":
            where = "e.id IS NOT NULL"
        elif status != "pending":
            raise ValueError(f"Unsupported candidate status: {status}")

        with self.connect() as conn:
            return list(
                conn.execute(
                    f"""
                    SELECT c.id, c.artist, c.title, c.canonical_key, COUNT(d.id) AS discoveries,
                           COUNT(DISTINCT d.source_url) AS sets,
                           MAX(d.discovered_at) AS last_discovered_at,
                           e.approved, e.score, e.reason, e.tags_json, e.risk_flags_json,
                           e.evaluated_at,
                           tm.tidal_track_id, tm.tidal_artist, tm.tidal_title,
                           tm.tidal_url, tm.album_art_url, tm.match_score AS tidal_match_score
                    FROM candidate_tracks c
                    JOIN discoveries d ON d.candidate_id = c.id
                                     {recent_join_filter}
                    LEFT JOIN evaluations e ON e.candidate_id = c.id
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                    WHERE {where} {reported_filter} AND l.id IS NULL AND LOWER(TRIM(c.title)) != 'id'
                    GROUP BY c.id
                    ORDER BY COALESCE(e.score, 0) DESC, sets DESC, discoveries DESC,
                             last_discovered_at DESC, c.updated_at DESC
                    LIMIT ?
                    """,
                    tuple(params_list),
                )
            )

    def source_summary(self, recent_days: int | None = None) -> dict[str, int]:
        cutoff = _cutoff_iso(recent_days)
        recent_filter = "WHERE discovered_at >= ?" if cutoff else ""
        params: tuple[object, ...] = (cutoff,) if cutoff else ()
        with self.connect() as conn:
            row = conn.execute(
                f"""
                WITH scoped_discoveries_raw AS (
                    SELECT * FROM discoveries {recent_filter}
                ), scoped_discoveries AS (
                    SELECT *
                    FROM scoped_discoveries_raw
                    WHERE id IN (
                        SELECT MIN(id)
                        FROM scoped_discoveries_raw
                        GROUP BY candidate_id, source, source_url
                    )
                ), candidate_set_counts AS (
                    SELECT c.id, COUNT(DISTINCT d.source_url) AS set_count
                    FROM candidate_tracks c
                    JOIN scoped_discoveries d ON d.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                    WHERE l.id IS NULL AND LOWER(TRIM(c.title)) != 'id'
                    GROUP BY c.id
                ), selectors AS (
                    SELECT DISTINCT
                        json_extract(context_json, '$.tracklist_title') AS tracklist_title
                    FROM scoped_discoveries
                    WHERE tracklist_title IS NOT NULL
                )
                SELECT
                    (SELECT COUNT(DISTINCT source_url) FROM scoped_discoveries) AS sets,
                    (SELECT COUNT(*) FROM scoped_discoveries) AS discoveries,
                    (
                        SELECT COUNT(DISTINCT candidate_id)
                        FROM scoped_discoveries d
                        JOIN candidate_tracks c ON c.id = d.candidate_id
                        WHERE LOWER(TRIM(c.title)) != 'id'
                    ) AS candidates,
                    (SELECT COUNT(*) FROM selectors) AS tracklist_titles,
                    (
                        SELECT SUM(CASE WHEN set_count >= 2 THEN 1 ELSE 0 END)
                        FROM candidate_set_counts
                    ) AS tracks_seen_in_2_plus_sets,
                    (
                        SELECT SUM(CASE WHEN set_count >= 3 THEN 1 ELSE 0 END)
                        FROM candidate_set_counts
                    ) AS tracks_seen_in_3_plus_sets,
                    (
                        SELECT SUM(CASE WHEN set_count >= 4 THEN 1 ELSE 0 END)
                        FROM candidate_set_counts
                    ) AS tracks_seen_in_4_plus_sets
                """,
                params,
            ).fetchone()
            return {key: value or 0 for key, value in dict(row).items()}

    def top_selector_rows(
        self, limit: int, recent_days: int | None = None
    ) -> list[dict[str, object]]:
        selectors: dict[str, dict[str, object]] = {}
        cutoff = _cutoff_iso(recent_days)
        recent_filter = "WHERE discovered_at >= ?" if cutoff else ""
        params: tuple[object, ...] = (cutoff,) if cutoff else ()
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT source_url, context_json
                FROM discoveries
                {recent_filter}
                ORDER BY source_url, discovered_at
                """,
                params,
            ).fetchall()
        for row in rows:
            context = json.loads(row["context_json"])
            tracklist_title = context.get("tracklist_title") if isinstance(context, dict) else None
            selector = (
                selector_from_tracklist_title(str(tracklist_title)) if tracklist_title else None
            )
            if not selector:
                continue
            selector_row = selectors.setdefault(
                selector, {"selector": selector, "sets": set(), "discoveries": 0}
            )
            selector_row["sets"].add(row["source_url"])
            selector_row["discoveries"] = int(selector_row["discoveries"]) + 1
        output = [
            {
                "selector": str(row["selector"]),
                "sets": len(row["sets"]),
                "discoveries": int(row["discoveries"]),
            }
            for row in selectors.values()
        ]
        return sorted(
            output,
            key=lambda row: (-int(row["sets"]), -int(row["discoveries"]), str(row["selector"])),
        )[:limit]

    def trend_rows(self, limit: int, recent_days: int | None = None) -> list[sqlite3.Row]:
        cutoff = _cutoff_iso(recent_days)
        recent_filter = "AND d.discovered_at >= ?" if cutoff else ""
        params: tuple[object, ...] = (cutoff, limit) if cutoff else (limit,)
        with self.connect() as conn:
            return list(
                conn.execute(
                    f"""
                    SELECT c.id, c.artist, c.title, c.canonical_key, COUNT(d.id) AS discoveries,
                           COUNT(DISTINCT d.source_url) AS sets,
                           MAX(d.discovered_at) AS last_discovered_at,
                           e.approved, e.score, e.reason
                    FROM candidate_tracks c
                    JOIN discoveries d ON d.candidate_id = c.id
                    LEFT JOIN evaluations e ON e.candidate_id = c.id
                    LEFT JOIN library_tracks l ON l.canonical_key = c.canonical_key
                    WHERE l.id IS NULL AND LOWER(TRIM(c.title)) != 'id'
                          {recent_filter}
                    GROUP BY c.id
                    ORDER BY sets DESC, discoveries DESC, COALESCE(e.score, 0) DESC,
                             last_discovered_at DESC, c.updated_at DESC
                    LIMIT ?
                    """,
                    params,
                )
            )

    def curation_context(
        self,
        top_trends: int = 30,
        top_selectors: int = 25,
        top_artists: int = 50,
        top_played_tracks: int = 25,
        recent_examples: int = 10,
        discovery_recent_days: int | None = 120,
        examples_recent_days: int | None = 180,
    ) -> dict[str, object]:
        trend_rows = []
        for row in self.trend_rows(top_trends, recent_days=discovery_recent_days):
            signal = self.candidate_signal(
                row["id"], row["title"], recent_days=discovery_recent_days
            )
            trend_rows.append(
                {
                    "artist": row["artist"],
                    "title": row["title"],
                    "sets": row["sets"],
                    "discoveries": row["discoveries"],
                    "selectors": signal["selectors"],
                    "matched_remixers": signal["matched_remixers"],
                }
            )
        return {
            "source_summary": self.source_summary(recent_days=discovery_recent_days),
            "windowing": {
                "discovery_recent_days": discovery_recent_days,
                "examples_recent_days": examples_recent_days,
                "collection_profile": "recent rekordbox window with a small lifetime prior",
            },
            "top_selectors": self.top_selector_rows(
                top_selectors, recent_days=discovery_recent_days
            ),
            "top_trends": trend_rows,
            "collection_profile": {
                "top_artists": self.top_affinity_artist_rows(top_artists),
                "top_played_tracks": self.top_played_track_rows(top_played_tracks),
            },
            "recent_examples": {
                "approved": [
                    self._example_row(row)
                    for row in self.candidate_report_rows(
                        "approved", recent_examples, recent_days=examples_recent_days
                    )
                ],
                "rejected": [
                    self._example_row(row)
                    for row in self.candidate_report_rows(
                        "rejected", recent_examples, recent_days=examples_recent_days
                    )
                ],
            },
            "guidance": {
                "stable_prefix": True,
                "cache_note": (
                    "This context is deterministic and reused for every candidate in a run."
                ),
            },
        }

    @staticmethod
    def _example_row(row: sqlite3.Row) -> dict[str, object]:
        return {
            "artist": row["artist"],
            "title": row["title"],
            "score": row["score"],
            "reason": row["reason"],
        }

    def approved_unsynced(self) -> list[sqlite3.Row]:
        with self.connect() as conn:
            return list(
                conn.execute(
                    """
                    SELECT c.*, e.score, e.reason
                    FROM candidate_tracks c
                    JOIN evaluations e ON e.candidate_id = c.id
                    LEFT JOIN playlist_entries p ON p.candidate_id = c.id AND p.removed_at IS NULL
                    WHERE e.approved = 1 AND p.id IS NULL AND LOWER(TRIM(c.title)) != 'id'
                    ORDER BY e.score DESC, c.updated_at DESC
                    """
                )
            )

    def candidate_rows_by_ids(self, candidate_ids: list[int]) -> list[sqlite3.Row]:
        if not candidate_ids:
            return []
        placeholders = ",".join("?" for _ in candidate_ids)
        with self.connect() as conn:
            return list(
                conn.execute(
                    f"""
                    SELECT c.*, tm.tidal_track_id, tm.tidal_artist, tm.tidal_title,
                           tm.tidal_url, tm.album_art_url, tm.match_score AS tidal_match_score
                    FROM candidate_tracks c
                    LEFT JOIN tidal_matches tm ON tm.candidate_id = c.id
                    WHERE c.id IN ({placeholders})
                    ORDER BY c.updated_at DESC, c.artist, c.title
                    """,
                    tuple(candidate_ids),
                )
            )

    def tidal_lookup_rows(self, candidate_ids: list[int]) -> list[sqlite3.Row]:
        return [
            row for row in self.candidate_rows_by_ids(candidate_ids) if not row["tidal_track_id"]
        ]

    def delete_tidal_match(self, candidate_id: int) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM tidal_matches WHERE candidate_id = ?", (candidate_id,))

    def save_tidal_search_attempt(self, candidate_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO tidal_search_attempts (candidate_id, last_attempted_at)
                VALUES (?, ?)
                ON CONFLICT(candidate_id) DO UPDATE SET last_attempted_at=excluded.last_attempted_at
                """,
                (candidate_id, datetime.now(UTC).isoformat()),
            )

    def can_search_tidal(self, candidate_id: int, cooldown_days: int) -> bool:
        if cooldown_days <= 0:
            return True
        with self.connect() as conn:
            row = conn.execute(
                "SELECT last_attempted_at FROM tidal_search_attempts WHERE candidate_id = ?",
                (candidate_id,),
            ).fetchone()
            if not row:
                return True
            last_attempted_at = datetime.fromisoformat(row["last_attempted_at"])
            if last_attempted_at.tzinfo is None:
                last_attempted_at = last_attempted_at.replace(tzinfo=UTC)
            return datetime.now(UTC) - last_attempted_at > timedelta(days=cooldown_days)

    def clear_tidal_search_attempts(self, candidate_id: int) -> None:
        with self.connect() as conn:
            conn.execute(
                "DELETE FROM tidal_search_attempts WHERE candidate_id = ?",
                (candidate_id,),
            )

    def save_tidal_match(
        self,
        candidate_id: int,
        tidal_track_id: str,
        tidal_artist: str,
        tidal_title: str,
        tidal_url: str,
        album_art_url: str | int | None = None,
        match_score: int = 0,
    ) -> None:
        # Backward compatibility: older call sites passed `match_score` as the
        # sixth positional argument before album art support was added.
        if isinstance(album_art_url, int):
            match_score = album_art_url
            album_art_url = None
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO tidal_matches (
                    candidate_id, tidal_track_id, tidal_artist, tidal_title,
                    tidal_url, album_art_url, match_score, matched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(candidate_id) DO UPDATE SET
                    tidal_track_id=excluded.tidal_track_id,
                    tidal_artist=excluded.tidal_artist,
                    tidal_title=excluded.tidal_title,
                    tidal_url=excluded.tidal_url,
                    album_art_url=excluded.album_art_url,
                    match_score=excluded.match_score,
                    matched_at=excluded.matched_at
                """,
                (
                    candidate_id,
                    tidal_track_id,
                    tidal_artist,
                    tidal_title,
                    tidal_url,
                    album_art_url,
                    match_score,
                    datetime.now(UTC).isoformat(),
                ),
            )

    def save_playlist_entry(self, candidate_id: int, tidal_track_id: str, playlist_id: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO playlist_entries (
                    candidate_id, tidal_track_id, playlist_id, added_at
                ) VALUES (?, ?, ?, ?)
                """,
                (candidate_id, tidal_track_id, playlist_id, datetime.now(UTC).isoformat()),
            )

    def status(self) -> dict[str, int]:
        tables = [
            "library_tracks",
            "candidate_tracks",
            "discoveries",
            "evaluations",
            "playlist_entries",
            "rekordbox_tracks",
            "artist_scores",
        ]
        with self.connect() as conn:
            return {
                table: conn.execute(f"SELECT COUNT(*) AS count FROM {table}").fetchone()["count"]
                for table in tables
            }
