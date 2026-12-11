"""Numbered schema migrations. Append new scripts; never edit an applied one."""

MIGRATIONS: list[str] = [
    # 1: initial schema
    """
    CREATE TABLE tracks (
        id INTEGER PRIMARY KEY,
        artist TEXT NOT NULL,
        title TEXT NOT NULL,
        canonical_key TEXT NOT NULL UNIQUE,
        owned INTEGER NOT NULL DEFAULT 0,
        genre TEXT,
        bpm REAL,
        musical_key TEXT,
        year INTEGER,
        date_added TEXT,
        play_count INTEGER NOT NULL DEFAULT 0,
        rating INTEGER NOT NULL DEFAULT 0,
        location TEXT,
        plays INTEGER,
        tidal_id TEXT,
        tidal_url TEXT,
        tidal_checked_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE people (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        canonical_name TEXT NOT NULL UNIQUE,
        anchor_checked_at TEXT,
        anchor_outcome TEXT
    );
    CREATE TABLE track_credits (
        track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
        person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
        role TEXT NOT NULL,
        PRIMARY KEY (track_id, person_id, role)
    );
    CREATE INDEX track_credits_person ON track_credits(person_id);
    CREATE TABLE person_prefs (
        person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
        role TEXT NOT NULL CHECK (role IN ('producer', 'dj')),
        preference TEXT NOT NULL CHECK (preference IN ('block', 'less', 'more', 'favourite')),
        updated_at TEXT NOT NULL,
        PRIMARY KEY (person_id, role)
    );
    CREATE TABLE sets (
        id INTEGER PRIMARY KEY,
        source TEXT NOT NULL,
        url TEXT NOT NULL UNIQUE,
        title TEXT NOT NULL,
        event TEXT,
        recorded_at TEXT,
        genres TEXT NOT NULL DEFAULT '[]',
        harvested_at TEXT NOT NULL
    );
    CREATE TABLE set_djs (
        set_id INTEGER NOT NULL REFERENCES sets(id) ON DELETE CASCADE,
        person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
        PRIMARY KEY (set_id, person_id)
    );
    CREATE TABLE set_tracks (
        set_id INTEGER NOT NULL REFERENCES sets(id) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
        cue TEXT,
        PRIMARY KEY (set_id, position)
    );
    CREATE INDEX set_tracks_track ON set_tracks(track_id);
    CREATE TABLE traits (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        question TEXT NOT NULL,
        weight REAL NOT NULL CHECK (weight BETWEEN -1 AND 1),
        exclude_above REAL CHECK (exclude_above BETWEEN 0 AND 1),
        require_above REAL CHECK (require_above BETWEEN 0 AND 1),
        updated_at TEXT NOT NULL
    );
    CREATE TABLE judgements (
        input_hash TEXT PRIMARY KEY,
        track_id INTEGER REFERENCES tracks(id) ON DELETE CASCADE,
        model TEXT NOT NULL,
        question TEXT NOT NULL,
        value REAL,
        input_tokens INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    );
    CREATE INDEX judgements_track ON judgements(track_id, question);
    CREATE TABLE reviews (
        track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
        verdict TEXT NOT NULL CHECK (verdict IN ('up', 'down', 'dismiss')),
        queue_slot TEXT CHECK (queue_slot IN ('top', 'exploration')),
        reviewed_at TEXT NOT NULL
    );
    CREATE TABLE settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE runs (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('running', 'done', 'blocked', 'failed')),
        params TEXT NOT NULL DEFAULT '{}',
        result TEXT NOT NULL DEFAULT '{}',
        error TEXT,
        started_at TEXT NOT NULL,
        finished_at TEXT
    );
    """,
    # 2: one name for fetching sets at every layer
    "ALTER TABLE sets RENAME COLUMN harvested_at TO fetched_at;",
    # 3: each collection's copy of a track; today's owned tracks count as 'legacy' until a
    # sync in which every enabled collection succeeds
    """
    CREATE TABLE owned_copies (
        track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
        collection TEXT NOT NULL,
        location TEXT,
        genre TEXT,
        bpm REAL,
        musical_key TEXT,
        year INTEGER,
        date_added TEXT,
        play_count INTEGER,
        rating INTEGER,
        synced_at TEXT NOT NULL,
        PRIMARY KEY (track_id, collection)
    );
    CREATE INDEX owned_copies_collection ON owned_copies(collection);
    INSERT INTO owned_copies (track_id, collection, location, genre, bpm, musical_key, year,
                              date_added, play_count, rating, synced_at)
    SELECT id, 'legacy', location, genre, bpm, musical_key, year, date_added, play_count,
           rating, updated_at
    FROM tracks WHERE owned = 1;
    """,
    # 4: the generic name for the fit and trait model is the judge
    "UPDATE settings SET key = 'judge_enabled' WHERE key = 'decisions_enabled';",
    # 5: per-source set sources: signals, anchor checks and kinds; dates no longer parsed later
    """
    CREATE TABLE track_signals (
        track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
        source TEXT NOT NULL,
        name TEXT NOT NULL,
        value REAL NOT NULL,
        observed_at TEXT NOT NULL,
        PRIMARY KEY (track_id, source, name)
    );
    INSERT INTO track_signals (track_id, source, name, value, observed_at)
    SELECT id, '1001tracklists', 'plays', plays, updated_at FROM tracks WHERE plays IS NOT NULL;
    ALTER TABLE tracks DROP COLUMN plays;

    CREATE TABLE anchor_checks (
        person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
        source TEXT NOT NULL,
        checked_at TEXT NOT NULL,
        outcome TEXT,
        PRIMARY KEY (person_id, source)
    );
    INSERT INTO anchor_checks (person_id, source, checked_at, outcome)
    SELECT id, '1001tracklists', anchor_checked_at, anchor_outcome
    FROM people WHERE anchor_checked_at IS NOT NULL;
    ALTER TABLE people DROP COLUMN anchor_checked_at;
    ALTER TABLE people DROP COLUMN anchor_outcome;

    ALTER TABLE sets ADD COLUMN kind TEXT NOT NULL DEFAULT 'set';
    -- Freshness used to fall back to the date ending a 1001tracklists title; sources now fill
    -- recorded_at themselves.
    UPDATE sets SET recorded_at = substr(title, -10)
    WHERE recorded_at IS NULL
      AND substr(title, -10) GLOB '20[0-9][0-9]-[0-9][0-9]-[0-9][0-9]';

    UPDATE settings
    SET value = json_remove(
        json_set(value, '$.weights.popularity_1001tracklists',
                 json_extract(value, '$.weights.popularity')),
        '$.weights.popularity')
    WHERE key = 'model' AND json_extract(value, '$.weights.popularity') IS NOT NULL;
    """,
    # 6: links to track providers; a row without an external ID records a miss
    """
    CREATE TABLE track_links (
        track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
        provider TEXT NOT NULL,
        external_id TEXT,
        url TEXT,
        score INTEGER,
        checked_at TEXT NOT NULL,
        PRIMARY KEY (track_id, provider)
    );
    INSERT INTO track_links (track_id, provider, external_id, url, checked_at)
    SELECT id, 'tidal', tidal_id, tidal_url, tidal_checked_at
    FROM tracks WHERE tidal_checked_at IS NOT NULL;
    ALTER TABLE tracks DROP COLUMN tidal_id;
    ALTER TABLE tracks DROP COLUMN tidal_url;
    ALTER TABLE tracks DROP COLUMN tidal_checked_at;
    """,
    # 7: sets, charts and playlists are all tracklists; feeds are lists the owner follows
    """
    ALTER TABLE sets RENAME TO tracklists;
    ALTER TABLE set_tracks RENAME TO tracklist_tracks;
    ALTER TABLE tracklist_tracks RENAME COLUMN set_id TO tracklist_id;
    ALTER TABLE set_djs RENAME TO tracklist_curators;
    ALTER TABLE tracklist_curators RENAME COLUMN set_id TO tracklist_id;
    DROP INDEX set_tracks_track;
    CREATE INDEX tracklist_tracks_track ON tracklist_tracks(track_id);
    ALTER TABLE tracklists ADD COLUMN feed TEXT;
    CREATE TABLE feeds (
        source TEXT NOT NULL,
        feed TEXT NOT NULL,
        label TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('set', 'chart', 'playlist')),
        followed_at TEXT NOT NULL,
        checked_at TEXT,
        outcome TEXT,
        PRIMARY KEY (source, feed)
    );
    """,
    # 8: immutable recommendation crates and append-only verdict events
    """
    CREATE TABLE crates (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('regular', 'requested')),
        request TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE crate_tracks (
        crate_id INTEGER NOT NULL REFERENCES crates(id),
        position INTEGER NOT NULL,
        track_id INTEGER NOT NULL REFERENCES tracks(id),
        snapshot TEXT NOT NULL,
        queue_slot TEXT CHECK (queue_slot IN ('top', 'exploration')),
        PRIMARY KEY (crate_id, position),
        UNIQUE (crate_id, track_id)
    );
    CREATE TABLE review_history (
        id INTEGER PRIMARY KEY,
        track_id INTEGER NOT NULL REFERENCES tracks(id),
        verdict TEXT NOT NULL CHECK (verdict IN ('up', 'down', 'dismiss', 'clear')),
        reviewed_at TEXT NOT NULL,
        queue_slot TEXT CHECK (queue_slot IN ('top', 'exploration')),
        crate_id INTEGER REFERENCES crates(id)
    );
    CREATE INDEX review_history_track ON review_history(track_id, id);
    CREATE INDEX review_history_time ON review_history(reviewed_at, id);
    INSERT INTO review_history (track_id, verdict, reviewed_at, queue_slot)
    SELECT track_id, verdict, reviewed_at, queue_slot FROM reviews ORDER BY reviewed_at, track_id;
    """,
    # 9: keep review examples stable between deliberate taste reassessments
    """
    CREATE TABLE taste_reviews (
        track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
        verdict TEXT NOT NULL CHECK (verdict IN ('up', 'down')),
        reviewed_at TEXT NOT NULL
    );
    INSERT INTO taste_reviews (track_id, verdict, reviewed_at)
    SELECT track_id, verdict, reviewed_at FROM reviews WHERE verdict IN ('up', 'down');
    """,
    # 10: retain raw identities; derived equivalence never rewrites historical references.
    """
    CREATE TABLE track_observations (
        track_id INTEGER NOT NULL REFERENCES tracks(id),
        source TEXT NOT NULL,
        artist TEXT NOT NULL,
        title TEXT NOT NULL,
        PRIMARY KEY (track_id, source, artist, title)
    );
    INSERT INTO track_observations SELECT id, 'legacy', artist, title FROM tracks;
    CREATE TABLE tracklist_observations (
        tracklist_id INTEGER NOT NULL REFERENCES tracklists(id),
        url TEXT NOT NULL,
        payload TEXT NOT NULL,
        PRIMARY KEY (tracklist_id, url, payload)
    );
    """,
    # 11: provider identity evidence and independent error attempts preserve working links.
    """
    ALTER TABLE track_links ADD COLUMN evidence TEXT;
    CREATE TABLE link_attempts (
        track_id INTEGER NOT NULL REFERENCES tracks(id),
        provider TEXT NOT NULL,
        outcome TEXT NOT NULL,
        error TEXT,
        attempted_at TEXT NOT NULL,
        PRIMARY KEY (track_id, provider)
    );
    CREATE TABLE media_references (
        track_id INTEGER NOT NULL REFERENCES tracks(id),
        tracklist_id INTEGER NOT NULL REFERENCES tracklists(id),
        provider TEXT NOT NULL,
        reference TEXT NOT NULL,
        PRIMARY KEY (track_id, tracklist_id, provider, reference)
    );
    """,
    # 12: page-reference refresh attempts have their own cooldown, separate from resolution.
    """
    CREATE TABLE media_checks (
        track_id INTEGER NOT NULL REFERENCES tracks(id),
        provider TEXT NOT NULL,
        outcome TEXT NOT NULL,
        checked_at TEXT NOT NULL,
        PRIMARY KEY (track_id, provider)
    );
    """,
    # 13: search targets name the people each source searches; retain values and history.
    """
    CREATE TEMP TRIGGER search_target_setting_conflict
    BEFORE UPDATE OF key ON settings
    WHEN NEW.key IN (
        'search_target_good_fit', 'search_target_prior_sets',
        'search_target_exploration_share', 'search_target_dj_adjustments'
    ) AND EXISTS (SELECT 1 FROM settings WHERE key = NEW.key)
    BEGIN
        SELECT RAISE(ABORT, 'Cannot rename discovery settings: both anchor_* and search_target_* keys exist; resolve duplicate settings before retrying');
    END;
    UPDATE settings SET key = CASE key
        WHEN 'anchor_good_fit' THEN 'search_target_good_fit'
        WHEN 'anchor_prior_sets' THEN 'search_target_prior_sets'
        WHEN 'anchor_exploration_share' THEN 'search_target_exploration_share'
        WHEN 'anchor_dj_adjustments' THEN 'search_target_dj_adjustments'
    END WHERE key IN (
        'anchor_good_fit', 'anchor_prior_sets', 'anchor_exploration_share', 'anchor_dj_adjustments'
    );
    DROP TRIGGER search_target_setting_conflict;
    ALTER TABLE anchor_checks RENAME TO search_target_checks;
    """,
    # 14: bounded, redacted progress tails survive process restarts under existing run IDs.
    """
    CREATE TABLE run_events (
        run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        sequence INTEGER NOT NULL,
        recorded_at TEXT NOT NULL,
        elapsed REAL NOT NULL,
        event TEXT NOT NULL,
        line TEXT NOT NULL,
        payload TEXT NOT NULL,
        PRIMARY KEY (run_id, sequence)
    );
    """,
    # 15: optional provider artwork, including durable misses and errors for people.
    """
    CREATE TABLE person_artwork (
        person_id INTEGER NOT NULL REFERENCES people(id),
        provider TEXT NOT NULL,
        external_id TEXT,
        matched_name TEXT,
        url TEXT,
        outcome TEXT NOT NULL,
        error TEXT,
        checked_at TEXT NOT NULL,
        PRIMARY KEY (person_id, provider)
    );
    """,
    # 16: prospective factual outcomes; no historical ownership or exposure backfill.
    """
    CREATE TABLE collection_observation_state (
        collection TEXT PRIMARY KEY,
        active INTEGER NOT NULL,
        baseline_at TEXT NOT NULL,
        checked_at TEXT NOT NULL
    );
    CREATE TABLE discovery_observations (
        track_id INTEGER PRIMARY KEY REFERENCES tracks(id),
        tracklist_id INTEGER NOT NULL REFERENCES tracklists(id),
        observed_at TEXT NOT NULL,
        unowned INTEGER NOT NULL,
        identity TEXT NOT NULL,
        run_id INTEGER REFERENCES runs(id)
    );
    CREATE TABLE collection_outcomes (
        id INTEGER PRIMARY KEY,
        track_id INTEGER NOT NULL REFERENCES tracks(id),
        collection TEXT NOT NULL,
        observed_at TEXT NOT NULL,
        collection_date TEXT,
        classification TEXT NOT NULL,
        discovery_track_id INTEGER REFERENCES discovery_observations(track_id),
        identity TEXT NOT NULL,
        run_id INTEGER REFERENCES runs(id),
        UNIQUE(track_id, collection)
    );
    CREATE TABLE recommendation_presentations (
        id TEXT PRIMARY KEY,
        surface TEXT NOT NULL,
        kind TEXT NOT NULL,
        crate_id INTEGER REFERENCES crates(id),
        run_id INTEGER REFERENCES runs(id),
        created_at TEXT NOT NULL
    );
    CREATE TABLE recommendation_exposures (
        presentation_id TEXT NOT NULL REFERENCES recommendation_presentations(id),
        track_id INTEGER NOT NULL REFERENCES tracks(id),
        stage TEXT NOT NULL CHECK(stage IN ('delivered', 'displayed')),
        observed_at TEXT NOT NULL,
        queue_slot TEXT,
        identity TEXT NOT NULL,
        PRIMARY KEY(presentation_id, track_id, stage)
    );
    CREATE TABLE successful_finds (
        id INTEGER PRIMARY KEY,
        track_id INTEGER NOT NULL REFERENCES tracks(id),
        tracklist_id INTEGER NOT NULL REFERENCES tracklists(id),
        source TEXT NOT NULL,
        observed_at TEXT NOT NULL,
        basis_key TEXT NOT NULL,
        basis TEXT NOT NULL,
        identity TEXT NOT NULL,
        run_id INTEGER REFERENCES runs(id),
        UNIQUE(track_id, source, basis_key)
    );
    """,
    # 17: source history and explicit production/remix preference scopes.
    """
    CREATE TABLE person_prefs_new (
        person_id INTEGER NOT NULL REFERENCES people(id),
        role TEXT NOT NULL CHECK(role IN ('producer', 'remixer', 'dj')),
        preference TEXT NOT NULL CHECK(preference IN ('block', 'less', 'more', 'favourite')),
        updated_at TEXT NOT NULL,
        scope TEXT NOT NULL DEFAULT 'original',
        PRIMARY KEY(person_id, role)
    );
    INSERT INTO person_prefs_new
        SELECT person_id, role, preference, updated_at,
            CASE WHEN role = 'producer' THEN 'all_credits' ELSE role END FROM person_prefs;
    DROP TABLE person_prefs;
    ALTER TABLE person_prefs_new RENAME TO person_prefs;
    CREATE TABLE listening_entries (
        collection TEXT NOT NULL,
        library_id TEXT NOT NULL,
        entry_id TEXT NOT NULL,
        session_id TEXT NOT NULL,
        source_track_id TEXT NOT NULL,
        track_id INTEGER REFERENCES tracks(id),
        position INTEGER NOT NULL,
        played_on TEXT,
        raw_date TEXT,
        date_precision TEXT NOT NULL,
        first_observed_at TEXT NOT NULL,
        last_observed_at TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 1,
        PRIMARY KEY(collection, library_id, entry_id)
    );
    CREATE TABLE listening_sources (
        collection TEXT PRIMARY KEY,
        library_id TEXT,
        status TEXT NOT NULL,
        observed_at TEXT NOT NULL
    );
    CREATE TABLE collection_credits (
        collection TEXT NOT NULL,
        track_id INTEGER NOT NULL REFERENCES tracks(id),
        person_id INTEGER NOT NULL REFERENCES people(id),
        role TEXT NOT NULL,
        PRIMARY KEY(collection, track_id, person_id, role)
    );
    """,
    # 18: exact per-search sets and frozen recommendation membership for dig history.
    """
    CREATE TABLE person_searches (
        id INTEGER PRIMARY KEY,
        person_id INTEGER NOT NULL REFERENCES people(id),
        source TEXT NOT NULL,
        checked_at TEXT NOT NULL,
        outcome TEXT NOT NULL,
        run_id INTEGER REFERENCES runs(id),
        sets TEXT,
        recommendations TEXT
    );
    CREATE INDEX person_searches_latest ON person_searches(person_id, source, checked_at DESC);
    """,
    # 19: retire saved selections; keep reviews and factual delivery receipts.
    """
    ALTER TABLE review_history DROP COLUMN crate_id;
    ALTER TABLE recommendation_presentations DROP COLUMN crate_id;
    DROP TABLE crate_tracks;
    DROP TABLE crates;
    UPDATE runs SET result = json_remove(result, '$.crate', '$.crate_skipped');
    UPDATE runs SET params = '{}', result = '{}' WHERE kind = 'crates-create';
    """,
    # 20: retire model-based selector ranking; song judgements and factual history remain.
    """
    DELETE FROM judgements WHERE question GLOB 'search_target_*';
    DELETE FROM settings WHERE key = 'search_target_notes';
    DELETE FROM run_events WHERE event = 'search_targets_judging';
    """,
    # 21: retire track traits while preserving fit/intent caches and saved taste notes.
    """
    UPDATE settings SET value = json_remove(value, '$.semantics')
        WHERE key = 'model' AND EXISTS (SELECT 1 FROM traits);
    UPDATE settings SET value = json_remove(value, '$.trait_suggestions')
        WHERE key = 'model' AND json_type(value, '$.trait_suggestions') IS NOT NULL;
    DELETE FROM settings WHERE key = 'trait_scale';
    DELETE FROM judgements WHERE question GLOB 'trait_*';
    DROP TABLE traits;
    """,
    # 22: the old Track age presets changed strength instead of their advertised decay time.
    # Convert only recognised presets with the old default half-life; retain custom settings.
    """
    CREATE TEMP TABLE freshness_preset AS
        SELECT CASE weight WHEN 0 THEN 0 WHEN 1 THEN 180 WHEN 2 THEN 90
                           WHEN 5 THEN 30 WHEN 10 THEN 14 END AS days
        FROM (
            SELECT COALESCE((SELECT json_extract(value, '$') FROM settings
                             WHERE key = 'freshness_weight'), 1) AS weight,
                   COALESCE((SELECT json_extract(value, '$') FROM settings
                             WHERE key = 'freshness_half_life_days'), 90) AS days
        ) WHERE days = 90 AND weight IN (0, 1, 2, 5, 10);
    INSERT INTO settings (key, value, updated_at)
        SELECT 'freshness_half_life_days', CAST(days AS TEXT), datetime('now')
        FROM freshness_preset WHERE true
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at;
    INSERT INTO settings (key, value, updated_at)
        SELECT 'freshness_weight', '1.0', datetime('now') FROM freshness_preset WHERE true
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at;
    DROP TABLE freshness_preset;
    INSERT INTO settings (key, value, updated_at)
        SELECT 'freshness_half_life_days', '90', datetime('now')
        WHERE EXISTS (SELECT 1 FROM settings WHERE key = 'freshness_weight')
        ON CONFLICT(key) DO NOTHING;
    """,
    # 23: prepared digs are separate from imported tracklists and search cooldowns.
    """
    CREATE TABLE dig_drafts (
        source TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        starting INTEGER NOT NULL DEFAULT 0,
        commit_result TEXT
    );
    CREATE TABLE dig_selectors (
        source TEXT NOT NULL REFERENCES dig_drafts(source) ON DELETE CASCADE,
        person_id INTEGER NOT NULL REFERENCES people(id),
        position INTEGER NOT NULL,
        manual INTEGER NOT NULL DEFAULT 0,
        included INTEGER NOT NULL DEFAULT 1,
        removed INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'queued',
        error TEXT,
        refresh INTEGER NOT NULL DEFAULT 0,
        verdict TEXT,
        feedback_before TEXT,
        profile_url TEXT,
        artwork TEXT,
        PRIMARY KEY(source, person_id)
    );
    CREATE TABLE dig_search_cache (
        source TEXT NOT NULL,
        person_id INTEGER NOT NULL REFERENCES people(id),
        checked_at TEXT NOT NULL,
        outcome TEXT NOT NULL,
        urls TEXT NOT NULL,
        config_hash TEXT NOT NULL,
        search_id INTEGER REFERENCES person_searches(id),
        PRIMARY KEY(source, person_id)
    );
    CREATE TABLE dig_set_cache (
        source TEXT NOT NULL,
        url TEXT NOT NULL,
        payload TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        config_hash TEXT NOT NULL,
        PRIMARY KEY(source, url)
    );
    CREATE TABLE selector_cooldowns (
        source TEXT NOT NULL,
        person_id INTEGER NOT NULL REFERENCES people(id),
        until TEXT NOT NULL,
        PRIMARY KEY(source, person_id)
    );
    """,
    # 24: freeze the ready subset when starting while other selectors are still preparing.
    """
    ALTER TABLE dig_drafts ADD COLUMN start_selection TEXT;
    """,
    # 25: cache provider biographies independently of portrait availability and failures.
    """
    CREATE TABLE person_biographies (
        person_id INTEGER NOT NULL REFERENCES people(id),
        provider TEXT NOT NULL,
        external_id TEXT NOT NULL,
        text TEXT,
        source TEXT,
        outcome TEXT NOT NULL,
        error TEXT,
        checked_at TEXT NOT NULL,
        PRIMARY KEY(person_id, provider)
    );
    """,
    # 26: remove source pause timers and release drafts stopped by the retired timer.
    """
    DELETE FROM settings WHERE key LIKE 'backoff:%';
    UPDATE dig_selectors SET status='queued', error=NULL
    WHERE status='blocked' AND error LIKE 'Searching is paused until %';
    """,
    # 27: supplementary covers do not create listening matches or bypass fallback-only policy.
    """
    CREATE TABLE track_artwork (
        track_id INTEGER NOT NULL REFERENCES tracks(id),
        provider TEXT NOT NULL,
        external_id TEXT,
        url TEXT,
        evidence TEXT,
        outcome TEXT NOT NULL,
        checked_at TEXT NOT NULL,
        PRIMARY KEY(track_id, provider)
    );
    """,
    # 28: absolute artist-role values are separate from legacy scoped score offsets.
    """
    CREATE TABLE artist_overrides (
        person_id INTEGER NOT NULL REFERENCES people(id),
        role TEXT NOT NULL CHECK(role IN ('producer', 'selector')),
        value TEXT NOT NULL CHECK(CAST(value AS REAL) BETWEEN -1 AND 1),
        updated_at TEXT NOT NULL,
        PRIMARY KEY(person_id, role)
    );
    CREATE TABLE artist_override_steps (
        operation_id TEXT PRIMARY KEY,
        person_id INTEGER NOT NULL REFERENCES people(id),
        role TEXT NOT NULL CHECK(role IN ('producer', 'selector')),
        direction INTEGER NOT NULL CHECK(direction IN (-1, 1))
    );
    """,
    # 29: duplicate source rows previously discarded larger lifetime observations.
    # Keep the historical merged play_count behaviour; artist aggregates use this maximum.
    """
    ALTER TABLE owned_copies ADD COLUMN aggregate_play_count INTEGER;
    UPDATE owned_copies SET aggregate_play_count=play_count;
    """,
    # 30: manual tuning shifts automatic affinity instead of pinning it.
    # Retain retired absolute overrides and receipts as historical data only.
    """
    CREATE TABLE artist_adjustments (
        person_id INTEGER NOT NULL REFERENCES people(id),
        role TEXT NOT NULL CHECK(role IN ('producer', 'selector')),
        value TEXT NOT NULL CHECK(CAST(value AS REAL) BETWEEN -2 AND 2),
        updated_at TEXT NOT NULL,
        PRIMARY KEY(person_id, role)
    );
    CREATE TABLE artist_adjustment_steps (
        operation_id TEXT PRIMARY KEY,
        person_id INTEGER NOT NULL REFERENCES people(id),
        role TEXT NOT NULL CHECK(role IN ('producer', 'selector')),
        direction INTEGER NOT NULL CHECK(direction IN (-1, 1))
    );
    """,
    # 31: stage summaries survive event-tail pruning and support resumable run streams.
    """
    CREATE TABLE run_progress (
        run_id INTEGER PRIMARY KEY REFERENCES runs(id),
        snapshot TEXT NOT NULL
    );
    """,
    # 32: usable assessments retain their exact source and per-context feedback baseline.
    """
    CREATE TABLE assessment_contexts (
        id TEXT PRIMARY KEY,
        taste_model TEXT NOT NULL,
        baseline TEXT NOT NULL
    );
    CREATE TABLE track_assessments (
        track_id INTEGER NOT NULL REFERENCES tracks(id),
        taste_model TEXT NOT NULL,
        model TEXT NOT NULL,
        input_hash TEXT NOT NULL REFERENCES judgements(input_hash),
        context_id TEXT NOT NULL REFERENCES assessment_contexts(id),
        assessed_at TEXT NOT NULL,
        PRIMARY KEY(track_id, taste_model, model)
    );
    """,
    # 33: persist consecutive provider lookup failures across runs and restarts.
    """
    ALTER TABLE link_attempts ADD COLUMN consecutive_failures INTEGER NOT NULL DEFAULT 0
        CHECK(consecutive_failures >= 0);
    UPDATE link_attempts SET consecutive_failures=1 WHERE outcome='failed';
    """,
    # 34: one song assessment engine; remove retired modes and inactive settings.
    """
    DELETE FROM track_assessments WHERE taste_model != 'activity';
    DELETE FROM assessment_contexts
        WHERE id NOT IN (SELECT context_id FROM track_assessments);
    ALTER TABLE track_assessments RENAME TO retired_track_assessments;
    CREATE TABLE track_assessments (
        track_id INTEGER NOT NULL REFERENCES tracks(id),
        model TEXT NOT NULL,
        input_hash TEXT NOT NULL REFERENCES judgements(input_hash),
        context_id TEXT NOT NULL REFERENCES assessment_contexts(id),
        assessed_at TEXT NOT NULL,
        PRIMARY KEY(track_id, model)
    );
    INSERT INTO track_assessments
        SELECT track_id, model, input_hash, context_id, assessed_at
        FROM retired_track_assessments;
    DROP TABLE retired_track_assessments;
    ALTER TABLE assessment_contexts DROP COLUMN taste_model;
    UPDATE settings SET key='affinity_collection_snapshot' WHERE key='artist_taste_snapshot';
    DELETE FROM settings WHERE key IN (
        'taste_model', 'fit_evidence_threshold', 'queue_size', 'exploration_share',
        'popularity_max_contribution', 'search_target_prior_sets', 'last_queue'
    );
    DROP TABLE artist_override_steps;
    DROP TABLE artist_overrides;
    """,
]

# 35: personal genre vocabulary and evidence; no seed taxonomy or network work in migration.
MIGRATIONS.append("""
CREATE TABLE genre_concepts (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL DEFAULT 'candidate', origin TEXT NOT NULL DEFAULT 'observed'
);
CREATE TABLE genre_buckets (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
    definition TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT 'active'
        CHECK(state IN ('active','retired')),
    kind TEXT NOT NULL DEFAULT 'musical' CHECK(kind IN ('musical','organisational')),
    origin TEXT NOT NULL DEFAULT 'owner', updated_at TEXT NOT NULL
);
CREATE TABLE genre_memberships (
    concept_id INTEGER PRIMARY KEY REFERENCES genre_concepts(id),
    bucket_id INTEGER NOT NULL REFERENCES genre_buckets(id), origin TEXT NOT NULL
);
CREATE TABLE genre_aliases (
    alias_key TEXT NOT NULL, scope TEXT NOT NULL DEFAULT '',
    concept_id INTEGER NOT NULL REFERENCES genre_concepts(id), origin TEXT NOT NULL,
    PRIMARY KEY(alias_key, scope)
);
CREATE TABLE genre_parents (
    child_id INTEGER NOT NULL REFERENCES genre_concepts(id),
    parent_id INTEGER NOT NULL REFERENCES genre_concepts(id), origin TEXT NOT NULL,
    PRIMARY KEY(child_id,parent_id), CHECK(child_id != parent_id)
);
CREATE TABLE genre_exclusions (concept_id INTEGER PRIMARY KEY REFERENCES genre_concepts(id));
CREATE TABLE genre_observations (
    track_id INTEGER NOT NULL REFERENCES tracks(id), provider TEXT NOT NULL,
    external_id TEXT NOT NULL, terms TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 0,
    observed_at TEXT NOT NULL, PRIMARY KEY(track_id,provider)
);
CREATE TABLE genre_attempts (
    track_id INTEGER NOT NULL REFERENCES tracks(id), provider TEXT NOT NULL,
    outcome TEXT NOT NULL, error TEXT, checked_at TEXT NOT NULL,
    PRIMARY KEY(track_id,provider)
);
CREATE TABLE genre_assignments (
    track_id INTEGER PRIMARY KEY REFERENCES tracks(id), bucket_id INTEGER REFERENCES genre_buckets(id),
    basis TEXT NOT NULL, detail TEXT NOT NULL, revision INTEGER NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE genre_overrides (
    track_id INTEGER PRIMARY KEY REFERENCES tracks(id), bucket_id INTEGER NOT NULL REFERENCES genre_buckets(id),
    updated_at TEXT NOT NULL
);
CREATE TABLE genre_answers (
    input_hash TEXT PRIMARY KEY, model TEXT NOT NULL, answer TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE genre_history (
    id INTEGER PRIMARY KEY, action TEXT NOT NULL, detail TEXT NOT NULL, recorded_at TEXT NOT NULL
);
CREATE TABLE genre_backfills (id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, scope TEXT NOT NULL);
CREATE TABLE genre_backfill_items (
    manifest_id INTEGER NOT NULL REFERENCES genre_backfills(id), track_id INTEGER NOT NULL REFERENCES tracks(id),
    state TEXT NOT NULL DEFAULT 'pending', error TEXT, updated_at TEXT,
    PRIMARY KEY(manifest_id,track_id)
);
""")

MIGRATIONS.append("""
CREATE TABLE genre_inference_retries (
    track_id INTEGER PRIMARY KEY REFERENCES tracks(id), input_hash TEXT NOT NULL,
    attempts INTEGER NOT NULL, retry_at TEXT NOT NULL
);
""")

# 37: genre terms no longer carry custom interpretation descriptions.
MIGRATIONS.append("""
ALTER TABLE genre_buckets DROP COLUMN definition;
""")

# 38: recover inference provenance obscured by earlier bucket merges.
MIGRATIONS.append("""
UPDATE genre_assignments SET basis='contextual_inference'
WHERE basis='owner_grouping'
    AND json_extract(detail,'$.status')='inferred'
    AND json_type(detail,'$.confidence') IN ('integer','real')
    AND json_type(detail,'$.probabilities')='object';
""")

# 39: remove retired free-text genre interpretation preferences.
MIGRATIONS.append("""
UPDATE settings SET value=json_remove(value,'$.instructions')
WHERE key='genre_policy' AND json_type(value,'$.instructions') IS NOT NULL;
""")

# 40: read projections are invalidated transactionally by their factual inputs.
# Operational logs, deliveries and provider attempts do not change a library view.
_LIBRARY_INPUTS = (
    "tracks",
    "people",
    "track_credits",
    "collection_credits",
    "owned_copies",
    "tracklists",
    "tracklist_tracks",
    "tracklist_curators",
    "track_signals",
    "person_prefs",
    "artist_adjustments",
    "reviews",
    "review_history",
    "taste_reviews",
    "settings",
    "feeds",
    "judgements",
    "track_assessments",
    "assessment_contexts",
    "track_links",
    "track_artwork",
    "person_artwork",
    "person_biographies",
    "listening_entries",
    "listening_sources",
    "collection_outcomes",
    "track_observations",
    "genre_assignments",
    "genre_overrides",
    "genre_buckets",
    "genre_memberships",
    "genre_concepts",
    "genre_aliases",
    "genre_parents",
    "genre_exclusions",
)
MIGRATIONS.append(
    "CREATE TABLE library_revision (id INTEGER PRIMARY KEY CHECK(id=1), value INTEGER NOT NULL);"  # noqa: S608 - Only fixed migration identifiers are interpolated.
    "INSERT INTO library_revision VALUES(1,0);"
    + "".join(
        f"CREATE TRIGGER library_{table}_{action.lower()} AFTER {action} ON {table} "  # noqa: S608 - Fixed identifiers above, never external input.
        "BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;"
        for table in _LIBRARY_INPUTS
        for action in ("INSERT", "UPDATE", "DELETE")
    )
)

# 41: explicitly saved artist profiles remain visible without tracks or preferences.
MIGRATIONS.append("""
CREATE TABLE artist_profiles (
    person_id INTEGER PRIMARY KEY REFERENCES people(id), created_at TEXT NOT NULL
);
CREATE TRIGGER library_artist_profiles_insert AFTER INSERT ON artist_profiles
BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
CREATE TRIGGER library_artist_profiles_update AFTER UPDATE ON artist_profiles
BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
CREATE TRIGGER library_artist_profiles_delete AFTER DELETE ON artist_profiles
BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
""")

# 42: cached portrait geometry, independent of provider matches.
MIGRATIONS.append("""
CREATE TABLE portrait_crops (
    url TEXT PRIMARY KEY, geometry TEXT, error TEXT, checked_at TEXT NOT NULL
);
CREATE TRIGGER library_portrait_crops_insert AFTER INSERT ON portrait_crops
BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
CREATE TRIGGER library_portrait_crops_update AFTER UPDATE ON portrait_crops
BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;
""")


# 43: durable acquisitions and replayable progress, separate from recommendation runs.
MIGRATIONS.append("""
CREATE TABLE download_jobs (
 id TEXT PRIMARY KEY, track_id INTEGER NOT NULL REFERENCES tracks(id),
 provider TEXT NOT NULL, external_id TEXT NOT NULL, recording_key TEXT NOT NULL,
 status TEXT NOT NULL, stage TEXT NOT NULL DEFAULT 'download',
 revision INTEGER NOT NULL DEFAULT 1, again INTEGER NOT NULL DEFAULT 0,
 cancel_requested INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, finished_at TEXT,
 detail TEXT NOT NULL DEFAULT '{}', error TEXT
);
CREATE UNIQUE INDEX download_active_provider ON download_jobs(provider,external_id)
 WHERE status IN ('queued','running','blocked');
CREATE UNIQUE INDEX download_active_recording ON download_jobs(recording_key)
 WHERE status IN ('queued','running','blocked');
CREATE TABLE download_requests (
 key TEXT PRIMARY KEY, hash TEXT NOT NULL, result TEXT NOT NULL
);
CREATE TABLE download_events (
 sequence INTEGER PRIMARY KEY AUTOINCREMENT,
 job_id TEXT NOT NULL REFERENCES download_jobs(id), revision INTEGER NOT NULL,
 payload TEXT NOT NULL, recorded_at TEXT NOT NULL
);
CREATE TABLE download_epoch (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL);
INSERT INTO download_epoch VALUES(1,lower(hex(randomblob(16))));
""")


# 44: acquisition activity summaries share the activity timeline, not the task runner.
MIGRATIONS.append("""
INSERT INTO runs(kind,status,params,started_at,finished_at,error)
SELECT 'downloads-add',
 CASE WHEN status IN ('succeeded','cancelled') THEN 'done'
      WHEN status IN ('failed','blocked') THEN status ELSE 'running' END,
 json_object('download_id',id,'provider',provider),created_at,finished_at,error
FROM download_jobs ORDER BY created_at,id;
CREATE UNIQUE INDEX runs_download_job ON runs(json_extract(params,'$.download_id'))
 WHERE kind='downloads-add';
CREATE INDEX runs_activity_order ON runs(started_at DESC,id DESC);
CREATE TRIGGER download_activity_insert AFTER INSERT ON download_jobs BEGIN
 INSERT INTO runs(kind,status,params,started_at,finished_at,error)
 VALUES('downloads-add',
  CASE WHEN NEW.status IN ('succeeded','cancelled') THEN 'done'
       WHEN NEW.status IN ('failed','blocked') THEN NEW.status ELSE 'running' END,
  json_object('download_id',NEW.id,'provider',NEW.provider),
  NEW.created_at,NEW.finished_at,NEW.error);
 DELETE FROM run_events WHERE run_id NOT IN (SELECT id FROM runs ORDER BY id DESC LIMIT 100);
END;
CREATE TRIGGER download_activity_update AFTER UPDATE ON download_jobs BEGIN
 UPDATE runs SET
  status=CASE WHEN NEW.status IN ('succeeded','cancelled') THEN 'done'
              WHEN NEW.status IN ('failed','blocked') THEN NEW.status ELSE 'running' END,
  finished_at=NEW.finished_at,error=NEW.error
 WHERE kind='downloads-add' AND json_extract(params,'$.download_id')=NEW.id;
END;
""")


# Persistent owner credentials, setup claims, browser sessions and key migration marker.
MIGRATIONS.append("""
CREATE TABLE auth_owner (
 id INTEGER PRIMARY KEY CHECK(id=1), username TEXT NOT NULL, password TEXT NOT NULL
);
CREATE TABLE auth_setup (
 id INTEGER PRIMARY KEY CHECK(id=1), verifier TEXT NOT NULL, expires REAL NOT NULL
);
CREATE TABLE auth_sessions (
 verifier TEXT PRIMARY KEY, expires REAL NOT NULL, verified_until REAL NOT NULL
);
CREATE TABLE auth_attempts (key TEXT PRIMARY KEY, count INTEGER NOT NULL, expires REAL NOT NULL);
CREATE TABLE auth_key_migration (id INTEGER PRIMARY KEY CHECK(id=1));
""")

# Collection host enrolment and stable local ownership instances.
MIGRATIONS.append("""
CREATE TABLE collection_hosts (
 id TEXT PRIMARY KEY, host_id TEXT NOT NULL, label TEXT NOT NULL,
 certificate TEXT NOT NULL, address TEXT,
 status TEXT NOT NULL DEFAULT 'registered', tested_address TEXT,
 discovered TEXT, error TEXT, revoke_attempts INTEGER NOT NULL DEFAULT 0,
 retry_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE collection_host_attempts (
 id TEXT PRIMARY KEY, token_hash TEXT NOT NULL, expires_at REAL NOT NULL,
 connection_id TEXT NOT NULL, binding TEXT
);
CREATE TABLE collection_instances (
 id TEXT PRIMARY KEY, connection_id TEXT NOT NULL REFERENCES collection_hosts(id),
 host_id TEXT NOT NULL, collection_id TEXT NOT NULL, label TEXT NOT NULL,
 enabled INTEGER NOT NULL DEFAULT 1, replaces_plugin TEXT UNIQUE,
 last_capture TEXT, snapshot_id TEXT, error TEXT,
 UNIQUE(host_id, collection_id)
);
CREATE TABLE collection_host_migrations (
 instance_id TEXT PRIMARY KEY, previous_library TEXT, backup TEXT NOT NULL,
 migrated_at TEXT NOT NULL
);
""")

# Track independent changes to votes and to display-only metadata. The existing
# library revision still advances for every change, including changes from other processes.
MIGRATIONS.append(
    "ALTER TABLE library_revision ADD COLUMN reviews INTEGER NOT NULL DEFAULT 0;"  # noqa: S608 - Static migration identifiers.
    "ALTER TABLE library_revision ADD COLUMN presentation INTEGER NOT NULL DEFAULT 0;"
    "CREATE TRIGGER library_portrait_crops_delete AFTER DELETE ON portrait_crops "
    "BEGIN UPDATE library_revision SET value=value+1 WHERE id=1; END;"
    "CREATE TABLE prepared_queue (id INTEGER PRIMARY KEY CHECK (id=1), signature TEXT NOT NULL,"
    " payload BLOB NOT NULL, evidence TEXT NOT NULL, ranking BLOB NOT NULL);"
    + "".join(
        f"CREATE TRIGGER revision_{table}_{action.lower()} AFTER {action} ON {table} "  # noqa: S608 - Static migration identifiers.
        f"BEGIN UPDATE library_revision SET {column}={column}+1 WHERE id=1; END;"
        for column, tables in (
            ("reviews", ("reviews", "review_history")),
            (
                "presentation",
                (
                    "track_links",
                    "track_artwork",
                    "person_artwork",
                    "person_biographies",
                    "portrait_crops",
                    "genre_assignments",
                    "genre_overrides",
                    "genre_buckets",
                    "genre_memberships",
                    "genre_concepts",
                    "genre_aliases",
                    "genre_parents",
                    "genre_exclusions",
                ),
            ),
        )
        for table in tables
        for action in ("INSERT", "UPDATE", "DELETE")
    )
)

# Completed dig history only needs the recorded search receipts and the frozen ordering
# and fit of its recommendations. Keep the full run result available for run details.
MIGRATIONS.append("""
CREATE TABLE completed_dig_history (
    id INTEGER PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
    finished_at TEXT NOT NULL,
    sources TEXT,
    queue TEXT
);
CREATE VIEW completed_dig_projection AS
SELECT id,finished_at,json_extract(result,'$.tracklists.sources') AS sources,
       CASE WHEN json_type(result,'$.queue.items')='array' THEN (
           SELECT json_group_array(json_object(
               'track_id',json_extract(item.value,'$.track_id'),
               'model_fit',json_extract(item.value,'$.model_fit')
           )) FROM json_each(result,'$.queue.items') item
       ) END AS queue
FROM runs
WHERE kind IN ('sync','digs-start') AND status='done' AND finished_at IS NOT NULL
  AND COALESCE(json_extract(result,'$.prepared'),0)=0;
INSERT INTO completed_dig_history SELECT * FROM completed_dig_projection;
CREATE TRIGGER completed_dig_insert AFTER INSERT ON runs
WHEN NEW.kind IN ('sync','digs-start') AND NEW.status='done'
BEGIN
    INSERT INTO completed_dig_history SELECT * FROM completed_dig_projection WHERE id=NEW.id;
END;
CREATE TRIGGER completed_dig_update AFTER UPDATE OF kind,status,finished_at,result ON runs
WHEN (NEW.kind IN ('sync','digs-start') AND NEW.status='done')
  OR (OLD.kind IN ('sync','digs-start') AND OLD.status='done')
BEGIN
    DELETE FROM completed_dig_history WHERE id=OLD.id;
    INSERT INTO completed_dig_history SELECT * FROM completed_dig_projection WHERE id=NEW.id;
END;
""")
