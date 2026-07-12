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
CREATE TABLE IF NOT EXISTS rekordbox_imports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    imported_at TEXT NOT NULL,
    track_count INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS candidate_collection_matches (
    candidate_id INTEGER PRIMARY KEY,
    rekordbox_track_id TEXT,
    canonical_key TEXT NOT NULL,
    match_method TEXT NOT NULL CHECK(match_method IN ('exact')),
    confidence REAL NOT NULL,
    adopted_at TEXT NOT NULL,
    import_id INTEGER NOT NULL,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id) ON DELETE CASCADE,
    FOREIGN KEY(import_id) REFERENCES rekordbox_imports(id) ON DELETE CASCADE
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
    genre TEXT,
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
CREATE TABLE IF NOT EXISTS run_candidates (
    run_id INTEGER NOT NULL,
    candidate_id INTEGER NOT NULL,
    PRIMARY KEY (run_id, candidate_id),
    FOREIGN KEY(run_id) REFERENCES runs(id) ON DELETE CASCADE,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER NOT NULL UNIQUE,
    approved INTEGER NOT NULL,
    score INTEGER NOT NULL,
    reason TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    risk_flags_json TEXT NOT NULL,
    scorecard_json TEXT NOT NULL DEFAULT '{}',
    prompt_version TEXT,
    model_id TEXT,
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
CREATE TABLE IF NOT EXISTS entity_roles (
    entity_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('producer', 'selector')),
    source TEXT NOT NULL CHECK(source IN ('observed', 'manual')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (entity_id, role),
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS entity_role_overrides (
    entity_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('producer', 'selector')),
    preference TEXT NOT NULL CHECK(preference IN ('block', 'less', 'more', 'favorite')),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (entity_id, role),
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE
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
CREATE TABLE IF NOT EXISTS feedback_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER NOT NULL,
    direction INTEGER NOT NULL,
    source TEXT NOT NULL DEFAULT 'user',
    created_at TEXT NOT NULL,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS selector_scores (
    canonical_selector TEXT PRIMARY KEY,
    display_selector TEXT NOT NULL,
    approved_tracks INTEGER NOT NULL DEFAULT 0,
    priority_score REAL NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS manual_scores (
    name TEXT NOT NULL,
    canonical_name TEXT NOT NULL,
    is_selector INTEGER NOT NULL DEFAULT 0,
    search_modifier REAL NOT NULL DEFAULT 0.0,
    curation_modifier REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (canonical_name, is_selector)
);
"""
