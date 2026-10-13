"""Numbered schema migrations. Append new scripts; never edit an applied one."""

MIGRATIONS: list[str] = [
    # 1: initial v2 schema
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
        source TEXT NOT NULL DEFAULT 'user',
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
    # 2: v1 sets hold only unowned tracks, so they cannot show what was played alongside owned ones
    """
    ALTER TABLE sets ADD COLUMN complete INTEGER NOT NULL DEFAULT 1;
    UPDATE sets SET complete = 0 WHERE harvested_at <= (
        SELECT MAX(finished_at) FROM runs WHERE kind = 'import-v1' AND status = 'done'
    );
    """,
    # 3: where in the queue a reviewed track was shown, to compare exploration with the top band
    """
    ALTER TABLE reviews ADD COLUMN queue_slot TEXT CHECK (queue_slot IN ('top', 'exploration'));
    """,
]
