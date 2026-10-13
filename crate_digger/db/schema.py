SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS schema_migrations (
    key TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    command TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    message TEXT
);
CREATE TABLE IF NOT EXISTS run_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    plan_id INTEGER,
    event_type TEXT NOT NULL,
    severity TEXT NOT NULL CHECK(severity IN ('info', 'warning', 'error')),
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(run_id) REFERENCES runs(id),
    FOREIGN KEY(plan_id) REFERENCES discovery_plans(id)
);
CREATE INDEX IF NOT EXISTS idx_run_events_run_created
ON run_events(run_id, created_at, id);
CREATE TABLE IF NOT EXISTS discovery_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('ready', 'running', 'completed', 'failed', 'aborted')),
    profile_json TEXT NOT NULL,
    effects_json TEXT NOT NULL,
    settings_json TEXT NOT NULL,
    taste_intent_json TEXT,
    taste_intent_hash TEXT,
    planning_diagnostics_json TEXT NOT NULL DEFAULT '{}',
    cooled_down_sources INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    run_id INTEGER UNIQUE,
    FOREIGN KEY(run_id) REFERENCES runs(id)
);
CREATE TABLE IF NOT EXISTS discovery_plan_sources (
    plan_id INTEGER NOT NULL,
    position INTEGER NOT NULL,
    name TEXT NOT NULL,
    canonical_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('producer', 'selector')),
    kind TEXT NOT NULL CHECK(kind IN ('primary', 'backfill')),
    evidence_kind TEXT NOT NULL,
    evidence_state TEXT NOT NULL DEFAULT '',
    evidence_json TEXT NOT NULL DEFAULT '{}',
    score REAL NOT NULL,
    reason TEXT NOT NULL,
    PRIMARY KEY(plan_id, position),
    FOREIGN KEY(plan_id) REFERENCES discovery_plans(id) ON DELETE CASCADE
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
CREATE TABLE IF NOT EXISTS collection_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_version TEXT NOT NULL,
    source_import_id INTEGER NOT NULL,
    profile_hash TEXT NOT NULL UNIQUE,
    profile_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(source_import_id) REFERENCES rekordbox_imports(id) ON DELETE CASCADE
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
    bpm REAL,
    key TEXT,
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
CREATE TABLE IF NOT EXISTS source_families (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    canonical_name TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS source_sets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_family_id INTEGER NOT NULL,
    canonical_url TEXT NOT NULL,
    raw_url TEXT NOT NULL,
    raw_title TEXT,
    raw_context_json TEXT NOT NULL,
    parser_method TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    confidence REAL NOT NULL CHECK(confidence >= 0 AND confidence <= 1),
    verification_status TEXT NOT NULL CHECK(verification_status IN ('unverified', 'parsed', 'verified', 'rejected')),
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    FOREIGN KEY(source_family_id) REFERENCES source_families(id),
    UNIQUE(source_family_id, canonical_url)
);
CREATE TABLE IF NOT EXISTS candidate_evidence (
    discovery_id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL,
    source_set_id INTEGER NOT NULL,
    raw_artist TEXT NOT NULL,
    raw_title TEXT NOT NULL,
    raw_context_json TEXT NOT NULL,
    parser_method TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    confidence REAL NOT NULL CHECK(confidence >= 0 AND confidence <= 1),
    verification_status TEXT NOT NULL CHECK(verification_status IN ('unverified', 'parsed', 'verified', 'rejected')),
    observed_at TEXT NOT NULL,
    FOREIGN KEY(discovery_id) REFERENCES discoveries(id) ON DELETE CASCADE,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id) ON DELETE CASCADE,
    FOREIGN KEY(source_set_id) REFERENCES source_sets(id)
);
CREATE TABLE IF NOT EXISTS candidate_producer_credits (
    candidate_id INTEGER NOT NULL,
    entity_id INTEGER NOT NULL,
    credit_type TEXT NOT NULL,
    raw_name TEXT NOT NULL,
    parser_method TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    confidence REAL NOT NULL CHECK(confidence >= 0 AND confidence <= 1),
    verification_status TEXT NOT NULL CHECK(verification_status IN ('unverified', 'parsed', 'verified', 'rejected')),
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id) ON DELETE CASCADE,
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE,
    UNIQUE(candidate_id, entity_id, credit_type)
);
CREATE TABLE IF NOT EXISTS collection_producer_credits (
    collection_track_key TEXT NOT NULL,
    entity_id INTEGER NOT NULL,
    credit_type TEXT NOT NULL,
    raw_name TEXT NOT NULL,
    parser_method TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    confidence REAL NOT NULL CHECK(confidence >= 0 AND confidence <= 1),
    verification_status TEXT NOT NULL CHECK(verification_status IN ('unverified', 'parsed', 'verified', 'rejected')),
    in_recent_window INTEGER NOT NULL DEFAULT 0,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE,
    UNIQUE(collection_track_key, entity_id, credit_type)
);
CREATE TABLE IF NOT EXISTS source_selectors (
    source_set_id INTEGER NOT NULL,
    entity_id INTEGER NOT NULL,
    raw_name TEXT NOT NULL,
    parser_method TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    confidence REAL NOT NULL CHECK(confidence >= 0 AND confidence <= 1),
    verification_status TEXT NOT NULL CHECK(verification_status IN ('unverified', 'parsed', 'verified', 'rejected')),
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    FOREIGN KEY(source_set_id) REFERENCES source_sets(id) ON DELETE CASCADE,
    FOREIGN KEY(entity_id) REFERENCES entities(id) ON DELETE CASCADE,
    UNIQUE(source_set_id, entity_id)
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
    cohort_id INTEGER,
    attempt_id INTEGER,
    cohort_rank INTEGER,
    ordering_rationale TEXT NOT NULL DEFAULT '',
    material_deviations_json TEXT NOT NULL DEFAULT '[]',
    fallback INTEGER NOT NULL DEFAULT 0,
    evaluated_at TEXT NOT NULL,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id)
);
CREATE TABLE IF NOT EXISTS curation_cohorts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER,
    contract_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('open', 'completed', 'fallback', 'failed')),
    max_size INTEGER NOT NULL,
    policy_version TEXT,
    policy_hash TEXT,
    scorecard_schema_version TEXT,
    scorecard_schema_hash TEXT,
    prompt_hash TEXT,
    context_hash TEXT,
    allocation_seed INTEGER,
    queue_capacity INTEGER,
    recommendation_score_cutoff INTEGER,
    shadow INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    FOREIGN KEY(run_id) REFERENCES runs(id)
);
CREATE TABLE IF NOT EXISTS curation_cohort_members (
    cohort_id INTEGER NOT NULL,
    candidate_id INTEGER NOT NULL,
    input_position INTEGER NOT NULL,
    scorecard_json TEXT NOT NULL,
    lane TEXT,
    baseline_score REAL,
    llm_modifier INTEGER NOT NULL DEFAULT 0,
    final_score REAL,
    confidence REAL,
    selection_probability REAL NOT NULL DEFAULT 1.0,
    pre_diversity_rank INTEGER,
    final_rank INTEGER,
    diversity_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    PRIMARY KEY(cohort_id, candidate_id),
    UNIQUE(cohort_id, input_position),
    FOREIGN KEY(cohort_id) REFERENCES curation_cohorts(id),
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id)
);
CREATE TABLE IF NOT EXISTS curation_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cohort_id INTEGER NOT NULL,
    attempt_number INTEGER NOT NULL,
    provider TEXT NOT NULL,
    model_id TEXT,
    policy_version TEXT,
    status TEXT NOT NULL CHECK(status IN ('started', 'completed', 'invalid', 'provider_failed', 'fallback')),
    fallback INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    request_json TEXT,
    request_hash TEXT,
    prompt_hash TEXT,
    context_hash TEXT,
    schema_hash TEXT,
    policy_hash TEXT,
    response_json TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(cohort_id, attempt_number),
    FOREIGN KEY(cohort_id) REFERENCES curation_cohorts(id)
);
CREATE TABLE IF NOT EXISTS curation_rank_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cohort_id INTEGER NOT NULL,
    attempt_id INTEGER NOT NULL,
    candidate_id INTEGER NOT NULL,
    rank INTEGER NOT NULL,
    score INTEGER NOT NULL,
    ordering_rationale TEXT NOT NULL,
    material_deviations_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(cohort_id, attempt_id, candidate_id),
    UNIQUE(cohort_id, attempt_id, rank),
    FOREIGN KEY(cohort_id) REFERENCES curation_cohorts(id),
    FOREIGN KEY(attempt_id) REFERENCES curation_attempts(id),
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id)
);
CREATE TABLE IF NOT EXISTS recommendation_exposures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cohort_id INTEGER NOT NULL,
    candidate_id INTEGER NOT NULL,
    policy_version TEXT NOT NULL,
    eligible INTEGER NOT NULL,
    selected INTEGER NOT NULL,
    lane_eligibility_json TEXT NOT NULL,
    lane TEXT,
    component_snapshot_json TEXT NOT NULL,
    pre_diversity_rank INTEGER,
    final_rank INTEGER,
    selection_probability REAL NOT NULL DEFAULT 0.0,
    allocation_seed INTEGER NOT NULL,
    adjustments_json TEXT NOT NULL DEFAULT '[]',
    relaxations_json TEXT NOT NULL DEFAULT '[]',
    considered_at TEXT NOT NULL,
    displayed_at TEXT,
    UNIQUE(cohort_id, candidate_id),
    FOREIGN KEY(cohort_id) REFERENCES curation_cohorts(id) ON DELETE CASCADE,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_recommendation_exposures_candidate_displayed
ON recommendation_exposures(candidate_id, displayed_at DESC);
CREATE TABLE IF NOT EXISTS recommendation_outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exposure_id INTEGER NOT NULL,
    outcome_type TEXT NOT NULL CHECK(outcome_type IN (
        'positive', 'negative', 'dismissed', 'adopted'
    )),
    source_key TEXT NOT NULL UNIQUE,
    occurred_at TEXT NOT NULL,
    FOREIGN KEY(exposure_id) REFERENCES recommendation_exposures(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS evaluation_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER NOT NULL,
    cohort_id INTEGER,
    attempt_id INTEGER,
    approved INTEGER NOT NULL,
    score INTEGER NOT NULL,
    rank INTEGER,
    reason TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    risk_flags_json TEXT NOT NULL,
    scorecard_json TEXT NOT NULL,
    prompt_version TEXT,
    model_id TEXT,
    ordering_rationale TEXT NOT NULL,
    material_deviations_json TEXT NOT NULL,
    fallback INTEGER NOT NULL,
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
    lifecycle_status TEXT NOT NULL DEFAULT 'active' CHECK(lifecycle_status IN ('active', 'inactive')),
    first_seen_at TEXT,
    last_seen_at TEXT,
    deactivated_at TEXT,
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
CREATE TABLE IF NOT EXISTS entity_role_evidence (
    entity_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('producer', 'selector')),
    projection_version TEXT NOT NULL,
    state TEXT NOT NULL,
    score REAL NOT NULL,
    in_recent_window INTEGER NOT NULL DEFAULT 0,
    anchor_eligible INTEGER NOT NULL DEFAULT 0,
    evidence_json TEXT NOT NULL,
    projected_at TEXT NOT NULL,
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
    album_art_url TEXT,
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
CREATE TABLE IF NOT EXISTS candidate_media_references (
    candidate_id INTEGER NOT NULL,
    provider TEXT NOT NULL,
    source_url TEXT NOT NULL,
    source_item_id TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    PRIMARY KEY (candidate_id, provider, source_url),
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS soundcloud_matches (
    candidate_id INTEGER PRIMARY KEY,
    soundcloud_track_id TEXT NOT NULL,
    soundcloud_account TEXT,
    duration_seconds INTEGER,
    source_url TEXT NOT NULL,
    resolved_at TEXT NOT NULL,
    last_attempted_at TEXT NOT NULL,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS soundcloud_search_attempts (
    candidate_id INTEGER PRIMARY KEY,
    last_attempted_at TEXT NOT NULL,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS feedback_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER NOT NULL,
    direction INTEGER NOT NULL,
    source TEXT NOT NULL DEFAULT 'user',
    created_at TEXT NOT NULL,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS candidate_review_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER NOT NULL,
    state TEXT NOT NULL CHECK(state IN (
        'positive', 'negative', 'dismissed', 'auto_expired', 'pending'
    )),
    source TEXT NOT NULL DEFAULT 'user',
    created_at TEXT NOT NULL,
    evidence_snapshot_json TEXT,
    legacy_feedback_event_id INTEGER UNIQUE,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_candidate_review_events_candidate
ON candidate_review_events(candidate_id, id DESC);
CREATE TABLE IF NOT EXISTS candidate_reviews (
    candidate_id INTEGER PRIMARY KEY,
    state TEXT NOT NULL CHECK(state IN (
        'positive', 'negative', 'dismissed', 'auto_expired', 'pending'
    )),
    source TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    event_id INTEGER NOT NULL UNIQUE,
    FOREIGN KEY(candidate_id) REFERENCES candidate_tracks(id) ON DELETE CASCADE,
    FOREIGN KEY(event_id) REFERENCES candidate_review_events(id)
);
CREATE INDEX IF NOT EXISTS idx_candidate_reviews_state_updated
ON candidate_reviews(state, updated_at DESC);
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
