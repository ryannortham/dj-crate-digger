import sqlite3
from pathlib import Path

import pytest

from crate_digger.config import AppConfig
from crate_digger.curation.errors import CurationProviderFailure
from crate_digger.db import Database
from crate_digger.extractors.tracklists_1001 import ExtractionStats
from crate_digger.loaders.soundcloud import SoundCloudLookupSummary
from crate_digger.pipeline import Pipeline as RealPipeline
from crate_digger.workflow import DigOptions, WorkflowRunner


class NullObserver:
    def __getattr__(self, name):  # type: ignore[no-untyped-def]
        return lambda *args, **kwargs: None


class FailingPipeline:
    def __init__(self, config: AppConfig, db: Database, error: BaseException):
        self.config = config
        self.db = db
        self.error = error

    def scan_library(self) -> int:
        raise self.error


def _run_status(db: Database) -> tuple[str, str | None, str | None]:
    with db.connect() as conn:
        row = conn.execute("SELECT status, finished_at, message FROM runs").fetchone()
    return row["status"], row["finished_at"], row["message"]


def test_failed_workflow_finishes_run_as_failed(tmp_path: Path) -> None:
    db = Database(tmp_path / "workflow.sqlite")
    db.init()
    config = AppConfig()
    runner = WorkflowRunner(
        FailingPipeline(config, db, RuntimeError("fixture failure")), NullObserver()
    )

    with pytest.raises(RuntimeError, match="fixture failure"):
        runner.run_dig(DigOptions())

    status, finished_at, message = _run_status(db)
    assert status == "failed"
    assert finished_at
    assert message == "fixture failure"


def test_interrupted_workflow_finishes_run_as_aborted(tmp_path: Path) -> None:
    db = Database(tmp_path / "workflow.sqlite")
    db.init()
    config = AppConfig()
    runner = WorkflowRunner(FailingPipeline(config, db, KeyboardInterrupt()), NullObserver())

    with pytest.raises(KeyboardInterrupt):
        runner.run_dig(DigOptions())

    status, finished_at, message = _run_status(db)
    assert status == "aborted"
    assert finished_at
    assert message == "Interrupted by user"


def test_successful_workflow_finishes_run_as_completed(tmp_path: Path, monkeypatch) -> None:
    db = Database(tmp_path / "workflow.sqlite")
    db.init()
    config = AppConfig()
    runner = WorkflowRunner(FailingPipeline(config, db, RuntimeError()), NullObserver())
    monkeypatch.setattr(runner, "_run_dig", lambda options, run_id: {"run_id": run_id})

    summary = runner.run_dig(DigOptions())

    status, finished_at, message = _run_status(db)
    assert summary["run_id"] > 0
    assert status == "completed"
    assert finished_at
    assert message == ""


@pytest.mark.parametrize("curation_fails", [False, True])
def test_anchor_cooldowns_are_saved_only_after_successful_nonempty_workflow(
    tmp_path: Path, curation_fails: bool
) -> None:
    db = Database(tmp_path / "cooldown.sqlite")
    db.init()
    config = AppConfig()
    config.database.path = db.path
    config.discogs.enabled = False
    config.tidal.lookup_during_dig = False

    class Pipeline:
        def __init__(self):
            self.config = config
            self.db = db
            self.loader = None
            self.enricher = type("Enricher", (), {"db": db})()

        def scan_library(self):  # type: ignore[no-untyped-def]
            return 0

        def import_rekordbox(self):  # type: ignore[no-untyped-def]
            return 0

        def extract_1001tracklists_with_stats(self, **kwargs):  # type: ignore[no-untyped-def]
            assert kwargs["persist_anchor_checks"] is False
            return 1, ExtractionStats(
                artist_checks=[{"artist": "Deferred Artist", "outcome": "productive", "loaded": 1}]
            )

        def curate(self, **kwargs):  # type: ignore[no-untyped-def]
            if curation_fails:
                raise RuntimeError("fixture curation failure")
            return []

    runner = WorkflowRunner(Pipeline(), NullObserver())  # type: ignore[arg-type]
    options = DigOptions(no_save_reports=True, no_html=True, skip_tidal_lookup=True)

    if curation_fails:
        with pytest.raises(RuntimeError, match="fixture curation failure"):
            runner.run_dig(options)
    else:
        runner.run_dig(options)

    with db.connect() as conn:
        checks = conn.execute("SELECT COUNT(*) FROM anchor_search_checks").fetchone()[0]
    assert checks == (0 if curation_fails else 1)


def test_dry_run_passes_through_to_tidal_lookup(tmp_path: Path, monkeypatch) -> None:
    db = Database(tmp_path / "workflow.sqlite")
    db.init()
    observed: dict[str, bool] = {}

    class Pipeline:
        def __init__(self):
            self.config = config
            self.db = db
            self.loader = self
            self.enricher = type("Enricher", (), {"db": db})()

        def scan_library(self):
            return 0

        def import_rekordbox(self):
            return 0

        def curate(self, **kwargs):
            return []

        def lookup_candidates(self, candidate_ids, dry_run=False, **kwargs):
            observed["dry_run"] = dry_run
            return 0

    monkeypatch.setattr("crate_digger.workflow.investigation_rows", lambda *args, **kwargs: [])
    config = AppConfig()
    config.database.path = db.path
    config.discogs.enabled = False
    runner = WorkflowRunner(Pipeline(), NullObserver())

    runner.run_dig(DigOptions(dry_run=True, skip_extract=True, no_save_reports=True, no_html=True))

    assert observed == {"dry_run": True}


def test_dry_run_leaves_all_database_tables_unchanged(tmp_path: Path, monkeypatch) -> None:
    db = Database(tmp_path / "workflow.sqlite")
    db.init()
    config = AppConfig()
    config.database.path = db.path
    config.discogs.enabled = False

    class Pipeline:
        def __init__(self):
            self.config = config
            self.db = db
            self.loader = None
            self.enricher = type("Enricher", (), {"db": db})()

        def scan_library(self):
            with self.db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO library_tracks (
                        artist, title, path, canonical_artist, canonical_title,
                        canonical_key, scanned_at
                    ) VALUES ('Dry', 'Run', '/fixture/dry.flac', 'dry', 'run', 'dry:run', 'now')
                    """
                )
            return 1

        def import_rekordbox(self):
            return 0

        def curate(self, **kwargs):
            return []

    monkeypatch.setattr("crate_digger.workflow.investigation_rows", lambda *args, **kwargs: [])
    with sqlite3.connect(db.path) as conn:
        before = {
            row[0]: conn.execute(f"SELECT COUNT(*) FROM {row[0]}").fetchone()[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }

    WorkflowRunner(Pipeline(), NullObserver()).run_dig(
        DigOptions(
            dry_run=True,
            skip_extract=True,
            skip_tidal_lookup=True,
            no_save_reports=True,
            no_html=True,
        )
    )

    with sqlite3.connect(db.path) as conn:
        after = {
            row[0]: conn.execute(f"SELECT COUNT(*) FROM {row[0]}").fetchone()[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
    assert after == before


def test_soundcloud_receives_only_final_candidates_missing_tidal(
    tmp_path: Path, monkeypatch
) -> None:
    db = Database(tmp_path / "workflow.sqlite")
    db.init()
    config = AppConfig()
    config.database.path = db.path
    config.discogs.enabled = False
    observed: list[int] = []

    class Resolver:
        def lookup_candidates(self, candidate_ids):  # type: ignore[no-untyped-def]
            observed.extend(candidate_ids)
            return SoundCloudLookupSummary(matched=1)

    class Pipeline:
        def __init__(self):
            self.config = config
            self.db = db
            self.loader = None
            self.enricher = type("Enricher", (), {"db": db})()
            self.soundcloud = Resolver()

        def scan_library(self):  # type: ignore[no-untyped-def]
            return 0

        def import_rekordbox(self):  # type: ignore[no-untyped-def]
            return 0

        def curate(self, **kwargs):  # type: ignore[no-untyped-def]
            return []

    monkeypatch.setattr(
        "crate_digger.workflow.investigation_rows",
        lambda *args, **kwargs: [
            {"candidate_id": 1, "tidal_track_id": "tidal-1"},
            {"candidate_id": 2, "tidal_track_id": None},
        ],
    )

    WorkflowRunner(Pipeline(), NullObserver()).run_dig(  # type: ignore[arg-type]
        DigOptions(
            skip_extract=True,
            skip_tidal_lookup=True,
            no_save_reports=True,
            no_html=True,
        )
    )

    assert observed == [2]


def test_enrichment_precedes_curation_and_plan_taste_is_exact(
    tmp_path: Path,
    monkeypatch,
) -> None:
    config = AppConfig()
    config.database.path = tmp_path / "ordered.sqlite"
    config.discogs.enabled = True
    config.discogs.token_env = "FIXTURE_DISCOGS_TOKEN"
    config.tracklists_1001.soundcloud_lookup_during_dig = False
    monkeypatch.setenv("FIXTURE_DISCOGS_TOKEN", "fixture")
    pipeline = RealPipeline(config)
    pipeline.init_db()
    plan = pipeline.create_discovery_plan(
        profile={
            "familiarity": 75,
            "selector_trust": 25,
            "exposure": 75,
            "freshness": 0,
        }
    )
    calls: list[str] = []
    observed: dict[str, object] = {}
    monkeypatch.setattr(pipeline, "scan_library", lambda: 0)
    monkeypatch.setattr(pipeline, "import_rekordbox", lambda: 0)
    monkeypatch.setattr(
        pipeline,
        "enrich_genres",
        lambda **kwargs: calls.append("enrich") or 0,
    )

    def curate(**kwargs):  # type: ignore[no-untyped-def]
        calls.append("curate")
        observed.update(kwargs)
        return []

    monkeypatch.setattr(pipeline, "curate", curate)
    monkeypatch.setattr("crate_digger.workflow.investigation_rows", lambda *args, **kwargs: [])

    WorkflowRunner(pipeline, NullObserver()).run_dig(
        DigOptions(
            plan_id=plan["id"],
            skip_extract=True,
            skip_tidal_lookup=True,
            no_save_reports=True,
            no_html=True,
        )
    )

    assert calls == ["enrich", "curate"]
    assert observed["taste_intent"] == plan["taste_intent"]
    assert observed["taste_intent_hash"] == plan["taste_intent_hash"]


def test_llm_failure_finishes_with_warning_and_durable_events(tmp_path: Path) -> None:
    db = Database(tmp_path / "failed-curation.sqlite")
    db.init()
    config = AppConfig()
    config.database.path = db.path
    config.discogs.enabled = False

    class Pipeline:
        def __init__(self) -> None:
            self.config = config
            self.db = db
            self.loader = None
            self.enricher = type("Enricher", (), {"db": db})()

        def scan_library(self) -> int:
            return 0

        def import_rekordbox(self) -> int:
            return 0

        def curate(self, **kwargs):  # type: ignore[no-untyped-def]
            raise CurationProviderFailure(
                "fixture provider outage",
                policy_version="cohort_ranker_v1",
                cohort_id=7,
            )

    summary = WorkflowRunner(Pipeline(), NullObserver()).run_dig(  # type: ignore[arg-type]
        DigOptions(
            skip_extract=True,
            skip_tidal_lookup=True,
            no_save_reports=True,
            no_html=True,
        )
    )

    assert summary["status"] == "completed_with_warnings"
    assert summary["curation_status"] == "failed"
    assert summary["curated"] == 0
    assert summary["report_tracks"] == 0
    assert summary["warnings"][0]["cohort_id"] == 7
    with db.connect() as conn:
        run = conn.execute("SELECT id, status FROM runs").fetchone()
        assert run["status"] == "completed_with_warnings"
        assert conn.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0] == 0
    events = db.observability.run_events(int(run["id"]))
    assert any(
        event["event_type"] == "curation_progress"
        and event["severity"] == "error"
        and event["payload"]["status"] == "failed"
        for event in events
    )
    assert events[-1]["event_type"] == "run_finished"
    assert events[-1]["severity"] == "warning"
