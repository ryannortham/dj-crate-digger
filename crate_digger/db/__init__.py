import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from crate_digger.db.candidates import CandidatesRepository
from crate_digger.db.entities import EntitiesRepository
from crate_digger.db.feedback import FeedbackRepository
from crate_digger.db.library import LibraryRepository
from crate_digger.db.reports import ReportsRepository
from crate_digger.db.schema import SCHEMA
from crate_digger.db.tidal import TidalRepository
from crate_digger.track_utils import selector_from_tracklist_title


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.candidates = CandidatesRepository(self)
        self.library = LibraryRepository(self)
        self.reports = ReportsRepository(self)
        self.tidal = TidalRepository(self)
        self.entities = EntitiesRepository(self)
        self.feedback = FeedbackRepository(self)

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

            # Feedback migration
            with suppress(sqlite3.OperationalError):
                conn.execute(
                    "ALTER TABLE feedback_events ADD COLUMN source TEXT NOT NULL DEFAULT 'user'"
                )
                conn.execute("UPDATE feedback_events SET source='auto' WHERE direction=0")
            self._migrate(conn)

    def _migrate(self, conn: sqlite3.Connection) -> None:
        evaluation_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(evaluations)").fetchall()
        }
        for column, definition in (
            ("scorecard_json", "TEXT NOT NULL DEFAULT '{}" + "'"),
            ("prompt_version", "TEXT"),
            ("model_id", "TEXT"),
        ):
            if column not in evaluation_columns:
                conn.execute(f"ALTER TABLE evaluations ADD COLUMN {column} {definition}")

        candidate_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(candidate_tracks)").fetchall()
        }
        if "genre" not in candidate_columns:
            conn.execute("ALTER TABLE candidate_tracks ADD COLUMN genre TEXT")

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
            from crate_digger.normalise import ARTIST_SPLIT_RE, safe_split_artists
            from crate_digger.track_utils import extract_title_credits

            candidates = conn.execute("SELECT id, artist, title FROM candidate_tracks").fetchall()
            for cand in candidates:
                for part in safe_split_artists(cand["artist"], ARTIST_SPLIT_RE):
                    if part.strip():
                        ent_id = self.entities._get_or_create_entity(conn, part.strip())
                        if ent_id:
                            conn.execute(
                                "INSERT OR IGNORE INTO candidate_artists "
                                "(candidate_id, entity_id, role) VALUES (?, ?, ?)",
                                (cand["id"], ent_id, "primary"),
                            )
                for credit_artist, kind in extract_title_credits(cand["title"]):
                    for part in safe_split_artists(credit_artist, ARTIST_SPLIT_RE):
                        if part.strip():
                            ent_id = self.entities._get_or_create_entity(conn, part.strip())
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
                        for part in safe_split_artists(raw_selector, ARTIST_SPLIT_RE):
                            if part.strip():
                                ent_id = self.entities._get_or_create_entity(conn, part.strip())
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
        now = "datetime('now')"
        conn.execute(
            f"""
            INSERT OR IGNORE INTO entity_roles (entity_id, role, source, created_at, updated_at)
            SELECT DISTINCT entity_id, 'producer', 'observed', {now}, {now}
            FROM candidate_artists
            """
        )
        conn.execute(
            f"""
            INSERT OR IGNORE INTO entity_roles (entity_id, role, source, created_at, updated_at)
            SELECT DISTINCT entity_id, 'selector', 'observed', {now}, {now}
            FROM discovery_selectors
            """
        )
        conn.execute(
            f"""
            INSERT OR IGNORE INTO entity_roles (entity_id, role, source, created_at, updated_at)
            SELECT e.id, CASE WHEN ms.is_selector = 1 THEN 'selector' ELSE 'producer' END,
                   'manual', {now}, {now}
            FROM manual_scores ms
            JOIN entities e ON e.canonical_name = ms.canonical_name
            """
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
