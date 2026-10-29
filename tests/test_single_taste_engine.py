import json

import pytest
from conftest import legacy_track

from crate_digger.db import Database, assessments
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.db.settings import TasteSettings


def test_retirement_preserves_song_receipts_and_removes_other_modes(tmp_path):
    db = Database(tmp_path / "previous.db")
    baseline = json.dumps({"recordings": [], "request_context": {"taste": "unchanged"}})
    with db.connect() as conn:
        for script in MIGRATIONS[:33]:
            conn.executescript(script)
        conn.execute("PRAGMA user_version=33")
        tid = legacy_track(conn, "Maker", "Song")
        pid = db.people.get_or_create(conn, "Maker")
        for mode in ("activity", "legacy", "artist"):
            db.judgements.put(conn, mode, track_id=tid, model="fixture", question="fit", value=0.8)
            conn.execute("INSERT INTO assessment_contexts VALUES (?, ?, ?)", (mode, mode, baseline))
            conn.execute(
                "INSERT INTO track_assessments VALUES (?, ?, 'fixture', ?, ?, 'original date')",
                (tid, mode, mode, mode),
            )
        conn.execute("INSERT INTO artist_overrides VALUES (?, 'producer', '0.8', 'old')", (pid,))
        for key, value in {
            "taste_model": "artist",
            "queue_size": 20,
            "exploration_share": 0.1,
            "fit_evidence_threshold": 0.5,
            "popularity_max_contribution": 0.5,
            "search_target_prior_sets": 3.0,
            "last_queue": {"obsolete": True},
            "artist_taste_snapshot": {"recordings": []},
            "more_of": "Keep this direction",
        }.items():
            db.settings.put(conn, key, value)
    db.migrate()
    db.migrate()
    with db.read() as conn:
        rows = assessments.load(conn, "fixture")
        assert len(rows) == 1
        assert rows[0]["input_hash"] == "activity"
        assert rows[0]["baseline"] == baseline
        assert rows[0]["assessed_at"] == "original date"
        assert db.settings.get(conn, "affinity_collection_snapshot") == {"recordings": []}
        assert db.settings.get(conn, "artist_taste_snapshot") is None
        assert db.settings.get(conn, "last_queue") is None
        assert db.settings.get(conn, "more_of") == "Keep this direction"
        assert (
            conn.execute("SELECT name FROM sqlite_master WHERE name='artist_overrides'").fetchone()
            is None
        )
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        for key in (
            "taste_model",
            "queue_size",
            "exploration_share",
            "fit_evidence_threshold",
            "popularity_max_contribution",
            "search_target_prior_sets",
        ):
            assert db.settings.get(conn, key) is None
            assert key not in TasteSettings.model_fields
    with db.connect() as conn, pytest.raises(ValueError, match="unknown setting"):
        db.settings.set_taste(conn, "taste_model", "legacy")
