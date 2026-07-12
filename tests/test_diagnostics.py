import hashlib
import shutil
import sqlite3
from pathlib import Path

import pytest

from crate_digger.db import Database

FIXTURE = Path(__file__).parent / "fixtures" / "phase0_representative.sqlite"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_diagnostic_totals_agree_with_direct_fixture_sql(tmp_path: Path) -> None:
    fixture = tmp_path / "fixture.sqlite"
    shutil.copyfile(FIXTURE, fixture)
    before = _digest(fixture)

    snapshot = Database(fixture).diagnostics.snapshot()

    with sqlite3.connect(f"{fixture.as_uri()}?mode=ro", uri=True) as conn:
        assert (
            snapshot["tables"]["candidate_tracks"]
            == conn.execute("SELECT COUNT(*) FROM candidate_tracks").fetchone()[0]
        )
        assert (
            snapshot["tables"]["discoveries"]
            == conn.execute("SELECT COUNT(*) FROM discoveries").fetchone()[0]
        )
        assert snapshot["tables"]["evaluations"] == 2
        assert snapshot["tables"]["entity_role_overrides"] == 3
        assert snapshot["adoptions"] == 2
    assert snapshot["rekordbox"] == {
        "tracks": 5,
        "parsed_artists": 4,
        "played_tracks": 5,
        "rated_tracks": 3,
    }
    assert snapshot["integrity"] == {"quick_check": "ok", "foreign_key_violations": 0}
    assert _digest(fixture) == before


def test_diagnostics_do_not_create_or_write_database(tmp_path: Path) -> None:
    missing = tmp_path / "missing.sqlite"
    db = Database(missing)

    with pytest.raises(FileNotFoundError):
        db.diagnostics.snapshot()
    assert not missing.exists()

    fixture = tmp_path / "fixture.sqlite"
    shutil.copyfile(FIXTURE, fixture)
    with Database(fixture).connect_read_only() as conn, pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM candidate_tracks")


def test_fixture_migration_preserves_history_and_preferences(tmp_path: Path) -> None:
    fixture = tmp_path / "fixture.sqlite"
    shutil.copyfile(FIXTURE, fixture)
    db = Database(fixture)
    before = db.diagnostics.snapshot()["tables"]

    db.init()

    after = db.diagnostics.snapshot()["tables"]
    for table in (
        "candidate_tracks",
        "discoveries",
        "evaluations",
        "entity_role_overrides",
        "candidate_collection_matches",
    ):
        assert after[table] == before[table]
