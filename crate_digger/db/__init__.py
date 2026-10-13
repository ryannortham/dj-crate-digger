import json
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from crate_digger.db.candidates import CandidatesRepository
from crate_digger.db.diagnostics import DiagnosticsRepository
from crate_digger.db.entities import EntitiesRepository
from crate_digger.db.evidence import EvidenceRepository
from crate_digger.db.feedback import FeedbackRepository
from crate_digger.db.library import LibraryRepository
from crate_digger.db.observability import ObservabilityRepository
from crate_digger.db.plans import DiscoveryPlansRepository
from crate_digger.db.recommendations import RecommendationsRepository
from crate_digger.db.reports import ReportsRepository
from crate_digger.db.schema import SCHEMA
from crate_digger.db.soundcloud import SoundCloudRepository
from crate_digger.db.tidal import TidalRepository
from crate_digger.track_utils import selector_from_tracklist_title


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.candidates = CandidatesRepository(self)
        self.library = LibraryRepository(self)
        self.observability = ObservabilityRepository(self)
        self.plans = DiscoveryPlansRepository(self)
        self.reports = ReportsRepository(self)
        self.recommendations = RecommendationsRepository(self)
        self.tidal = TidalRepository(self)
        self.soundcloud = SoundCloudRepository(self)
        self.entities = EntitiesRepository(self)
        self.feedback = FeedbackRepository(self)
        self.diagnostics = DiagnosticsRepository(self)
        self.evidence = EvidenceRepository(self)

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

    @contextmanager
    def connect_read_only(self) -> Iterator[sqlite3.Connection]:
        """Open an existing database without creating files or committing writes."""
        if not self.path.is_file():
            raise FileNotFoundError(f"Database does not exist: {self.path}")
        conn = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        try:
            yield conn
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

    @contextmanager
    def ephemeral_copy(self) -> Iterator["Database"]:
        """Yield a temporary database initialized from the current database, then discard it."""
        with tempfile.TemporaryDirectory(prefix="crate-digger-dry-run-") as directory:
            copy = Database(Path(directory) / "crate_digger.db")
            if self.path.is_file():
                with self.connect_read_only() as source, copy.connect() as target:
                    source.backup(target)
            else:
                copy.init()
            yield copy

    def _migrate(self, conn: sqlite3.Connection) -> None:
        role_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(entity_roles)").fetchall()
        }
        for column, definition in (
            ("lifecycle_status", "TEXT NOT NULL DEFAULT 'active'"),
            ("first_seen_at", "TEXT"),
            ("last_seen_at", "TEXT"),
            ("deactivated_at", "TEXT"),
        ):
            if column not in role_columns:
                conn.execute(f"ALTER TABLE entity_roles ADD COLUMN {column} {definition}")
        conn.execute(
            """
            UPDATE entity_roles
            SET first_seen_at=COALESCE(first_seen_at, created_at),
                last_seen_at=COALESCE(last_seen_at, updated_at)
            """
        )

        evaluation_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(evaluations)").fetchall()
        }
        for column, definition in (
            ("scorecard_json", "TEXT NOT NULL DEFAULT '{}" + "'"),
            ("prompt_version", "TEXT"),
            ("model_id", "TEXT"),
            ("cohort_id", "INTEGER"),
            ("attempt_id", "INTEGER"),
            ("cohort_rank", "INTEGER"),
            ("ordering_rationale", "TEXT NOT NULL DEFAULT ''"),
            ("material_deviations_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("fallback", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if column not in evaluation_columns:
                conn.execute(f"ALTER TABLE evaluations ADD COLUMN {column} {definition}")

        plan_source_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(discovery_plan_sources)").fetchall()
        }
        for column, definition in (
            ("evidence_state", "TEXT NOT NULL DEFAULT ''"),
            ("evidence_json", "TEXT NOT NULL DEFAULT '{}'"),
        ):
            if column not in plan_source_columns:
                conn.execute(f"ALTER TABLE discovery_plan_sources ADD COLUMN {column} {definition}")

        plan_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(discovery_plans)").fetchall()
        }
        for column, definition in (
            ("taste_intent_json", "TEXT"),
            ("taste_intent_hash", "TEXT"),
            ("planning_diagnostics_json", "TEXT NOT NULL DEFAULT '{}'"),
        ):
            if column not in plan_columns:
                conn.execute(f"ALTER TABLE discovery_plans ADD COLUMN {column} {definition}")

        candidate_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(candidate_tracks)").fetchall()
        }
        for column, definition in (("genre", "TEXT"), ("bpm", "REAL"), ("key", "TEXT")):
            if column not in candidate_columns:
                conn.execute(f"ALTER TABLE candidate_tracks ADD COLUMN {column} {definition}")

        review_event_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(candidate_review_events)").fetchall()
        }
        if "evidence_snapshot_json" not in review_event_columns:
            conn.execute(
                "ALTER TABLE candidate_review_events ADD COLUMN evidence_snapshot_json TEXT"
            )

        cohort_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(curation_cohorts)").fetchall()
        }
        for column, definition in (
            ("policy_version", "TEXT"),
            ("policy_hash", "TEXT"),
            ("scorecard_schema_version", "TEXT"),
            ("scorecard_schema_hash", "TEXT"),
            ("prompt_hash", "TEXT"),
            ("context_hash", "TEXT"),
            ("allocation_seed", "INTEGER"),
            ("queue_capacity", "INTEGER"),
            ("recommendation_score_cutoff", "INTEGER"),
            ("shadow", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if column not in cohort_columns:
                conn.execute(f"ALTER TABLE curation_cohorts ADD COLUMN {column} {definition}")
        conn.execute("DROP INDEX IF EXISTS idx_curation_cohorts_one_per_run")
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_curation_cohorts_one_per_run_policy
            ON curation_cohorts(run_id, shadow) WHERE run_id IS NOT NULL
            """
        )

        member_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(curation_cohort_members)").fetchall()
        }
        for column, definition in (
            ("lane", "TEXT"),
            ("baseline_score", "REAL"),
            ("llm_modifier", "INTEGER NOT NULL DEFAULT 0"),
            ("final_score", "REAL"),
            ("confidence", "REAL"),
            ("selection_probability", "REAL NOT NULL DEFAULT 1.0"),
            ("pre_diversity_rank", "INTEGER"),
            ("final_rank", "INTEGER"),
            ("diversity_json", "TEXT NOT NULL DEFAULT '{}'"),
        ):
            if column not in member_columns:
                conn.execute(
                    f"ALTER TABLE curation_cohort_members ADD COLUMN {column} {definition}"
                )

        attempt_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(curation_attempts)").fetchall()
        }
        for column in (
            "policy_version",
            "request_json",
            "request_hash",
            "prompt_hash",
            "context_hash",
            "schema_hash",
            "policy_hash",
        ):
            if column not in attempt_columns:
                conn.execute(f"ALTER TABLE curation_attempts ADD COLUMN {column} TEXT")

        collection_credit_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(collection_producer_credits)").fetchall()
        }
        if "in_recent_window" not in collection_credit_columns:
            conn.execute(
                "ALTER TABLE collection_producer_credits "
                "ADD COLUMN in_recent_window INTEGER NOT NULL DEFAULT 0"
            )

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

        # Preserve the legacy feedback log while projecting one current review per candidate.
        conn.execute(
            """
            INSERT OR IGNORE INTO candidate_review_events (
                candidate_id, state, source, created_at, legacy_feedback_event_id
            )
            SELECT candidate_id,
                   CASE
                       WHEN source = 'auto' THEN 'auto_expired'
                       WHEN direction > 0 THEN 'positive'
                       WHEN direction < 0 THEN 'negative'
                       ELSE 'dismissed'
                   END,
                   source, created_at, id
            FROM feedback_events
            """
        )
        conn.execute(
            """
            INSERT INTO candidate_review_events (candidate_id, state, source, created_at)
            SELECT c.id, 'pending', 'system', c.created_at
            FROM candidate_tracks c
            WHERE NOT EXISTS (
                SELECT 1 FROM candidate_review_events e WHERE e.candidate_id = c.id
            )
            """
        )
        conn.execute(
            """
            INSERT INTO candidate_reviews (candidate_id, state, source, updated_at, event_id)
            SELECT candidate_id, state, source, created_at, id
            FROM (
                SELECT candidate_id, state, source, created_at, id,
                       ROW_NUMBER() OVER (
                           PARTITION BY candidate_id ORDER BY created_at DESC, id DESC
                       ) AS rn
                FROM candidate_review_events
            )
            WHERE rn = 1
            ON CONFLICT(candidate_id) DO UPDATE SET
                state=excluded.state,
                source=excluded.source,
                updated_at=excluded.updated_at,
                event_id=excluded.event_id
            WHERE excluded.event_id > candidate_reviews.event_id
            """
        )
        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_playlist_entries_one_active_candidate
            ON playlist_entries(candidate_id, playlist_id) WHERE removed_at IS NULL
            """
        )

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
        # Phase 3 retains all historical observations. New ingestion enforces one candidate
        # observation per canonical source set without deleting older context variants.
        conn.execute("DROP INDEX IF EXISTS idx_discoveries_candidate_source_url")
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
        legacy_preferences_migrated = conn.execute(
            "SELECT 1 FROM schema_migrations WHERE key = 'manual-scores-to-role-preferences-v1'"
        ).fetchone()
        if not legacy_preferences_migrated:
            # Existing role preferences win and legacy rows remain historical after this point.
            conn.execute(
                """
                INSERT OR IGNORE INTO entities (name, canonical_name)
                SELECT name, canonical_name FROM manual_scores WHERE canonical_name != ''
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
            conn.execute(
                f"""
                INSERT OR IGNORE INTO entity_role_overrides (entity_id, role, preference, updated_at)
                SELECT e.id,
                       CASE WHEN ms.is_selector = 1 THEN 'selector' ELSE 'producer' END,
                       CASE
                           WHEN ms.search_modifier <= -100 OR ms.curation_modifier <= -5 THEN 'block'
                           WHEN ms.search_modifier < 0 OR ms.curation_modifier < 0 THEN 'less'
                           WHEN ms.search_modifier >= 100 OR ms.curation_modifier >= 10 THEN 'favorite'
                           WHEN ms.search_modifier > 0 OR ms.curation_modifier > 0 THEN 'more'
                       END,
                       COALESCE(ms.updated_at, {now})
                FROM manual_scores ms
                JOIN entities e ON e.canonical_name = ms.canonical_name
                WHERE ms.search_modifier != 0 OR ms.curation_modifier != 0
                """
            )
            conn.execute(
                f"""
                INSERT INTO schema_migrations (key, applied_at)
                VALUES ('manual-scores-to-role-preferences-v1', {now})
                """
            )
        self.evidence.backfill(conn)
        self.evidence.ensure_projections(conn)
        conn.execute(
            """
            UPDATE entity_roles
            SET first_seen_at=COALESCE(first_seen_at, created_at),
                last_seen_at=COALESCE(last_seen_at, updated_at)
            """
        )

    def status(self) -> dict[str, int]:
        return dict(self.diagnostics.snapshot()["tables"])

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
        sql = """
            SELECT DISTINCT ss.canonical_url AS source_url
            FROM source_sets ss
            JOIN source_families sf ON sf.id = ss.source_family_id
        """
        params: tuple[str, ...] = ()
        if source:
            from crate_digger.normalise import clean_token

            sql += " WHERE sf.canonical_name = ?"
            params = (clean_token(source),)
        with self.connect() as conn:
            return {row["source_url"] for row in conn.execute(sql, params)}
