from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import asdict

import pytest
from conftest import add_set, track_id
from typer.testing import CliRunner

from crate_digger.app.config import AppConfig
from crate_digger.app.services import Services
from crate_digger.db.migrations import MIGRATIONS
from crate_digger.interfaces.cli.commands import app
from crate_digger.providers.provider import Candidate


def services(tmp_path, migrate=True):
    return Services(
        AppConfig.model_validate({"database": {"path": str(tmp_path / "db")}}), migrate=migrate
    )


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_diagnostics_are_read_only_and_report_stored_cache_coverage(tmp_path, monkeypatch):
    target = services(tmp_path)
    add_set(target.db, "https://example.test/set", ["DJ"], ["Artist - Track"])
    tid = track_id(target.db, "Artist - Track")
    with target.db.connect() as conn:
        target.db.judgements.put(
            conn, "past-input", track_id=tid, model="test", question="fit", value=0.8
        )
        target.db.judgements.put(
            conn, "null-input", track_id=tid, model="test", question="trait:test", value=None
        )
    with target.db.connect() as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    original = digest(target.db.path)

    def forbidden(*args, **kwargs):
        pytest.fail("Diagnostics used a write or external-operation route")

    for name in (
        "judge",
        "judge_backend",
        "providers",
        "collection_sources",
        "tracklist_sources",
        "ranker",
    ):
        monkeypatch.setattr(target, name, forbidden)
    monkeypatch.setattr(target.db, "connect", forbidden)
    monkeypatch.setattr(target.db, "migrate", forbidden)
    report = target.diagnostics_show()
    assert report["status"] == "ok", report
    checks = {c["name"]: c for c in report["checks"]}
    assert checks["cache_coverage"]["details"]["with_stored_fit"] == 1
    assert checks["cache_coverage"]["details"]["null_answers"] == 1
    assert "exact-current-input" in checks["cache_coverage"]["details"]["scope"]
    assert digest(target.db.path) == original


@pytest.mark.parametrize("version", [1, 13, 99])
def test_incompatible_schemas_are_reported_without_migration(tmp_path, version):
    target = services(tmp_path, migrate=False)
    with sqlite3.connect(target.db.path) as conn:
        conn.execute(f"PRAGMA user_version = {version}")
        conn.execute("CREATE TABLE marker (value TEXT)")
        conn.execute("INSERT INTO marker VALUES ('preserve')")
    before = digest(target.db.path)
    report = target.diagnostics_show()
    assert report["status"] == "incompatible"
    assert report["schema"] == version and report["expected_schema"] == len(MIGRATIONS)
    assert len(report["checks"]) == 1
    assert digest(target.db.path) == before


def test_missing_and_corrupt_databases_are_unavailable_without_creation(tmp_path):
    target = services(tmp_path, migrate=False)
    target.db.path = tmp_path / "missing-folder" / "db"
    assert target.diagnostics_show()["status"] == "unavailable"
    assert not target.db.path.parent.exists()
    target.db.path = tmp_path / "broken.db"
    target.db.path.write_bytes(b"not SQLite")
    assert target.diagnostics_show()["status"] == "unavailable"
    assert target.db.path.read_bytes() == b"not SQLite"


def test_diagnostics_find_ownership_credit_source_and_link_problems(tmp_path):
    target = services(tmp_path)
    url = "https://www.1001tracklists.com/tracklist/test/index.html"
    add_set(target.db, url, ["DJ"], ["Artist - Track (One Remix)"])
    tid = track_id(target.db, "Artist - Track (One Remix)")
    with target.db.connect() as conn:
        conn.execute("UPDATE tracks SET owned = 1 WHERE id = ?", (tid,))
        conn.execute("DELETE FROM track_credits WHERE track_id = ?", (tid,))
        conn.execute(
            "INSERT INTO tracklists (source,url,title,kind,recorded_at,fetched_at) VALUES ('1001tracklists',?,'Other edition','chart','2026-10-02','then')",
            (url + "?utm_source=test",),
        )
        candidate = Candidate("wrong", "https://store.test/wrong", "Track (Two Remix)", ["Artist"])
        target.db.links.set(
            conn,
            tid,
            "tidal",
            candidate.external_id,
            candidate.url,
            99,
            {"method": "search", "candidate": asdict(candidate)},
        )
    report = target.diagnostics_show()
    assert report["status"] == "issues"
    checks = {c["name"]: c for c in report["checks"]}
    assert checks["owned_copies"]["details"]["mismatches"][0]["id"] == tid
    assert checks["credits_and_sources"]["details"]["credit_changes"]
    assert checks["credits_and_sources"]["details"]["tracklist_conflicts"]
    assert checks["link_evidence"]["details"]["findings"][0]["issue"] == "recording_mismatch"


def test_orphans_are_reported_without_crashing_identity_checks(tmp_path):
    target = services(tmp_path)
    with sqlite3.connect(target.db.path) as conn:
        conn.execute("INSERT INTO track_credits VALUES (999, 998, 'artist')")
    checks = {c["name"]: c for c in target.diagnostics_show()["checks"]}
    assert checks["foreign_keys"]["status"] == "issues"
    assert checks["credits_and_sources"]["status"] == "unavailable"


@pytest.mark.parametrize(
    ("url", "evidence", "issue"),
    [
        ("https://store.test/1", None, "missing_evidence"),
        ("https://store.test/1", "not json", "malformed_evidence"),
        ("https://[invalid", None, "unsafe_or_missing_url"),
    ],
)
def test_bad_or_unverified_link_evidence_is_inspectable(tmp_path, url, evidence, issue):
    target = services(tmp_path)
    add_set(target.db, "u", ["DJ"], ["Artist - Track"])
    with target.db.connect() as conn:
        conn.execute(
            "INSERT INTO track_links (track_id,provider,external_id,url,checked_at,evidence) VALUES (1,'test','1',?,'then',?)",
            (url, evidence),
        )
    check = next(c for c in target.diagnostics_show()["checks"] if c["name"] == "link_evidence")
    assert check["details"]["findings"][0]["issue"] == issue


def test_equivalent_recordings_are_reported_without_merging_or_deleting_ids(tmp_path):
    target = services(tmp_path)
    with target.db.connect() as conn:
        for key, artist in [("raw-1", "Artist"), ("raw-2", "Artist feat. Guest")]:
            conn.execute(
                "INSERT INTO tracks (artist,title,canonical_key,created_at,updated_at) VALUES (?, 'Song', ?, 'then','then')",
                (artist, key),
            )
    check = next(
        c for c in target.diagnostics_show()["checks"] if c["name"] == "recording_identity"
    )
    assert check["details"]["equivalent_groups"] == [[1, 2]]
    with target.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0] == 2


def test_diagnostics_cli_preserves_old_schema_and_exit_contract(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version = 13")
    config = tmp_path / "config.yaml"
    config.write_text(f'database:\n  path: "{path}"\n')
    before = digest(path)
    result = CliRunner().invoke(app, ["--config", str(config), "diagnostics", "show", "--json"])
    assert result.exit_code == 2, result.output
    assert json.loads(result.stdout)["status"] == "incompatible"
    assert digest(path) == before
