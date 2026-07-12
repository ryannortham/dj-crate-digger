import json
import shutil
import sqlite3
from pathlib import Path

from crate_digger.db import Database
from crate_digger.models import Discovery, RekordboxTrack

PHASE0_FIXTURE = Path(__file__).parent / "fixtures" / "phase0_representative.sqlite"


def _legacy_fixture(path: Path) -> Database:
    db = Database(path)
    db.init()
    with db.connect() as conn:
        conn.execute("DELETE FROM candidate_evidence")
        conn.execute("DELETE FROM source_selectors")
        conn.execute("DELETE FROM candidate_producer_credits")
        conn.execute("DELETE FROM collection_producer_credits")
        conn.execute("DELETE FROM source_sets")
        conn.execute("DELETE FROM source_families")
        conn.execute(
            """
            INSERT INTO candidate_tracks (
                id, artist, title, canonical_artist, canonical_title, canonical_key,
                created_at, updated_at
            ) VALUES (1, 'Legacy Producer', 'Legacy Track (Credit Artist Remix)',
                      'legacy producer', 'legacy track credit artist remix',
                      'legacy producer:legacy track credit artist remix',
                      '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')
            """
        )
        conn.executemany(
            "INSERT INTO entities (id, name, canonical_name) VALUES (?, ?, ?)",
            [(1, "Legacy Producer", "legacy producer"), (2, "Legacy Selector", "legacy selector")],
        )
        conn.execute("INSERT INTO candidate_artists VALUES (1, 1, 'primary')")
        context = json.dumps({"tracklist_title": "Legacy Selector @ Club", "cue": "10:00"})
        for discovery_id, url, context_hash in (
            (1, "https://Example.test/set/?utm=old#cue", "hash-a"),
            (2, "https://example.test/set", "hash-b"),
        ):
            conn.execute(
                """
                INSERT INTO discoveries (
                    id, candidate_id, source, source_url, context_json, context_hash, discovered_at
                ) VALUES (?, 1, 'Fixture', ?, ?, ?, '2026-01-02T00:00:00+00:00')
                """,
                (discovery_id, url, context, context_hash),
            )
            conn.execute("INSERT INTO discovery_selectors VALUES (?, 2)", (discovery_id,))
        conn.execute(
            """
            INSERT INTO entity_roles (entity_id, role, source, created_at, updated_at)
            VALUES (1, 'producer', 'observed', '2026-01-01', '2026-01-01')
            """
        )
        conn.execute(
            """
            INSERT INTO entity_roles (entity_id, role, source, created_at, updated_at)
            VALUES (2, 'selector', 'observed', '2026-01-02', '2026-01-02')
            """
        )
        conn.execute(
            """
            INSERT INTO entity_role_overrides (entity_id, role, preference, updated_at)
            VALUES (2, 'selector', 'favorite', '2026-01-03')
            """
        )
        conn.execute(
            """
            INSERT INTO evaluations (
                candidate_id, approved, score, reason, tags_json, risk_flags_json,
                evaluated_at
            ) VALUES (1, 1, 80, 'keep', '[]', '[]', '2026-01-03')
            """
        )
    return db


def _counts(db: Database) -> dict[str, int]:
    tables = (
        "candidate_tracks",
        "discoveries",
        "evaluations",
        "entity_role_overrides",
        "source_families",
        "source_sets",
        "candidate_evidence",
        "candidate_producer_credits",
        "source_selectors",
    )
    with db.connect() as conn:
        return {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables
        }


def test_backfill_retains_history_and_is_idempotent(tmp_path: Path) -> None:
    db = _legacy_fixture(tmp_path / "legacy.sqlite")

    db.init()
    first = _counts(db)
    db.init()
    second = _counts(db)

    assert first == second
    assert first["discoveries"] == 2
    assert first["candidate_evidence"] == 2
    assert first["source_sets"] == 1
    assert first["source_selectors"] == 1
    assert first["candidate_producer_credits"] == 1
    with db.connect() as conn:
        assert (
            conn.execute("SELECT preference FROM entity_role_overrides").fetchone()[0] == "favorite"
        )
        lifecycle = conn.execute(
            "SELECT lifecycle_status, first_seen_at, last_seen_at FROM entity_roles WHERE entity_id = 2"
        ).fetchone()
        assert lifecycle["lifecycle_status"] == "active"
        assert lifecycle["first_seen_at"] == "2026-01-02"
        assert lifecycle["last_seen_at"] == "2026-01-02T00:00:00+00:00"


def test_pre_phase3_fixture_migrates_idempotently(tmp_path: Path) -> None:
    fixture = tmp_path / "phase0.sqlite"
    shutil.copyfile(PHASE0_FIXTURE, fixture)
    db = Database(fixture)
    before = db.diagnostics.snapshot()["tables"]

    db.init()
    first = _counts(db)
    db.init()

    assert _counts(db) == first
    assert first["candidate_evidence"] == before["discoveries"]
    assert first["candidate_producer_credits"] == before["candidate_artists"]
    with db.connect() as conn:
        role_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(entity_roles)").fetchall()
        }
    assert {"lifecycle_status", "first_seen_at", "last_seen_at", "deactivated_at"} <= role_columns


def test_ingestion_dual_writes_typed_normalized_evidence(tmp_path: Path) -> None:
    db = Database(tmp_path / "dual-write.sqlite")
    db.init()
    inserted = db.candidates.upsert_discovery(
        Discovery(
            artist="Primary & Collaborator",
            title="Track (Remixer Remix)",
            source="1001tracklists",
            source_url="HTTPS://Example.test/set/?utm=x#cue",
            context={"tracklist_title": "Selector @ Club", "cue": "12:00"},
            parser_method="synthetic-parser",
            parser_version="7",
            confidence=0.92,
        )
    )

    assert inserted
    with db.connect() as conn:
        source_set = conn.execute(
            "SELECT canonical_url, raw_title, parser_method, parser_version, confidence FROM source_sets"
        ).fetchone()
        assert tuple(source_set) == (
            "https://example.test/set",
            "Selector @ Club",
            "synthetic-parser",
            "7",
            0.92,
        )
        assert conn.execute("SELECT COUNT(*) FROM discoveries").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM candidate_evidence").fetchone()[0] == 1
        credit_types = {
            row[0] for row in conn.execute("SELECT credit_type FROM candidate_producer_credits")
        }
        assert credit_types == {"primary", "collaborator", "remix"}
        assert conn.execute("SELECT COUNT(*) FROM source_selectors").fetchone()[0] == 1

    duplicate = db.candidates.upsert_discovery(
        Discovery(
            artist="Primary & Collaborator",
            title="Track (Remixer Remix)",
            source="1001tracklists",
            source_url="https://example.test/set/",
            context={"tracklist_title": "Selector @ Club", "cue": "13:00"},
        )
    )
    assert not duplicate


def test_collection_ingestion_writes_primary_and_remix_credits(tmp_path: Path) -> None:
    db = Database(tmp_path / "collection.sqlite")
    db.init()
    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist="Collection Producer",
                title="Collection Track (Collection Remixer Remix)",
                canonical_artist="collection producer",
                canonical_title="collection track collection remixer remix",
                canonical_key="collection producer:collection track collection remixer remix",
            )
        ]
    )

    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT e.name, cpc.credit_type, cpc.parser_method
            FROM collection_producer_credits cpc
            JOIN entities e ON e.id = cpc.entity_id
            ORDER BY cpc.credit_type
            """
        ).fetchall()
    assert [tuple(row) for row in rows] == [
        ("Collection Producer", "primary", "rekordbox-credit-parser"),
        ("Collection Remixer", "remix", "rekordbox-credit-parser"),
    ]


def test_evidence_diagnostics_report_low_confidence_and_orphans(tmp_path: Path) -> None:
    db = _legacy_fixture(tmp_path / "diagnostics.sqlite")
    db.init()

    health = db.evidence.health()

    assert health["available"] is True
    assert health["low_confidence"] > 0
    assert health["suspicious"] == 0
    assert health["orphaned"] == 0


def test_schema_does_not_define_fuzzy_merge_artifacts(tmp_path: Path) -> None:
    db = Database(tmp_path / "schema.sqlite")
    db.init()
    with sqlite3.connect(db.path) as conn:
        names = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'trigger')"
            )
        }
    assert not any("fuzzy" in name or "merge" in name for name in names)
