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

class SchemaManager:
    def __init__(self, connect_fn):
        self.connect = connect_fn

    def init(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            self._migrate(conn)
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
