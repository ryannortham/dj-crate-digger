from pathlib import Path

import pytest

from crate_digger.config import AppConfig
from crate_digger.db import Database
from crate_digger.extractors.tracklists_1001 import ExtractionResult, ExtractionStats
from crate_digger.models import RekordboxTrack
from crate_digger.pipeline import Pipeline
from crate_digger.taste import AnchorCandidate, plan_discovery_sources
from crate_digger.workflow import DigOptions, WorkflowRunner


def _config(tmp_path: Path) -> AppConfig:
    config = AppConfig()
    config.database.path = tmp_path / "crate_digger.db"
    config.tracklists_1001.max_anchor_artists = 2
    config.tracklists_1001.max_anchor_backfill_artists = 1
    config.tracklists_1001.max_tracklists_per_search = 3
    config.playwright.headless = False
    return config


def _seed_artists(db: Database) -> None:
    tracks = []
    for index, name in enumerate(
        ("Primary One", "Primary Two", "Primary Three", "Older One", "Older Two")
    ):
        canonical = name.lower()
        tracks.append(
            RekordboxTrack(
                artist=name,
                title=f"Track {index}",
                canonical_artist=canonical,
                canonical_title=f"track {index}",
                canonical_key=f"{canonical}:track {index}",
                date_added=f"2026-01-{5 - index:02d}",
                play_count=10 - index,
                rating=3,
            )
        )
    db.library.upsert_rekordbox_tracks(tracks, recent_track_window=3)


def test_planner_orders_primary_then_conditional_backfill() -> None:
    candidates = [
        AnchorCandidate("Older", "older", "producer", 99, False),
        AnchorCandidate("Primary B", "primary-b", "producer", 70, True),
        AnchorCandidate("Primary A", "primary-a", "producer", 80, True),
    ]

    sources = plan_discovery_sources(candidates, 50, 50, 2, 1, 0)

    assert [(source.name, source.kind) for source in sources] == [
        ("Primary A", "primary"),
        ("Primary B", "primary"),
        ("Older", "backfill"),
    ]


def test_plan_filters_cooldown_before_primary_budget_and_persists_snapshot(
    tmp_path: Path,
) -> None:
    pipeline = Pipeline(_config(tmp_path))
    pipeline.init_db()
    _seed_artists(pipeline.db)
    pipeline.db.library.save_anchor_search_checks(
        "1001tracklists",
        [{"artist": "Primary One", "outcome": "productive", "loaded": 1}],
    )

    plan = pipeline.create_discovery_plan()
    fetched = pipeline.db.plans.get(int(plan["id"]))

    assert fetched == plan
    assert [source["name"] for source in plan["primary_sources"]] == [
        "Primary Two",
        "Primary Three",
    ]
    assert [source["name"] for source in plan["backfill_sources"]] == ["Older One"]
    assert plan["cooled_down_sources"] == 1
    assert plan["settings"]["tracklists_1001"]["max_tracklists_per_search"] == 3
    assert plan["settings"]["playwright"]["headless"] is False


def test_extraction_uses_exact_persisted_order_and_settings_without_replanning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pipeline = Pipeline(_config(tmp_path))
    pipeline.init_db()
    _seed_artists(pipeline.db)
    plan = pipeline.create_discovery_plan()
    expected_order = [source["name"] for source in plan["sources"]]
    observed: dict[str, object] = {}

    class Extractor:
        def __init__(self, config, anchors, playwright, **kwargs):  # type: ignore[no-untyped-def]
            observed["anchors"] = anchors
            observed["tracklists"] = config.model_dump(mode="json")
            observed["playwright"] = playwright.model_dump(mode="json")

        def extract_with_stats(self, progress=None):  # type: ignore[no-untyped-def]
            return ExtractionResult([], ExtractionStats())

    monkeypatch.setattr("crate_digger.pipeline.OneThousandOneTracklistsExtractor", Extractor)
    monkeypatch.setattr(
        pipeline.db.library,
        "eligible_anchor_artists",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("replanned")),
    )
    pipeline.config.tracklists_1001.max_tracklists_per_search = 99
    pipeline.config.playwright.headless = True

    pipeline.extract_1001tracklists_with_stats(plan=plan)

    assert observed["anchors"] == expected_order
    assert observed["tracklists"] == plan["settings"]["tracklists_1001"]
    assert observed["playwright"] == plan["settings"]["playwright"]


def test_plan_lifecycle_is_linked_to_completed_run(tmp_path: Path, monkeypatch) -> None:
    pipeline = Pipeline(_config(tmp_path))
    pipeline.init_db()
    _seed_artists(pipeline.db)
    plan = pipeline.create_discovery_plan()
    runner = WorkflowRunner(pipeline, object())  # type: ignore[arg-type]
    monkeypatch.setattr(
        runner,
        "_run_dig",
        lambda options, run_id, persisted_plan: {
            "run_id": run_id,
            "plan_id": persisted_plan["id"],
        },
    )

    summary = runner.run_dig(DigOptions(plan_id=plan["id"]))
    finished = pipeline.db.plans.get(int(plan["id"]))

    assert summary["plan_id"] == plan["id"]
    assert finished["status"] == "completed"
    assert finished["run_id"] == summary["run_id"]
    assert finished["started_at"]
    assert finished["finished_at"]


def test_failed_plan_run_updates_both_plan_and_run(tmp_path: Path, monkeypatch) -> None:
    pipeline = Pipeline(_config(tmp_path))
    pipeline.init_db()
    plan = pipeline.create_discovery_plan()
    runner = WorkflowRunner(pipeline, object())  # type: ignore[arg-type]

    def fail(*args):  # type: ignore[no-untyped-def]
        raise RuntimeError("planned failure")

    monkeypatch.setattr(runner, "_run_dig", fail)

    with pytest.raises(RuntimeError, match="planned failure"):
        runner.run_dig(DigOptions(plan_id=plan["id"]))

    failed = pipeline.db.plans.get(int(plan["id"]))
    with pipeline.db.connect() as conn:
        run = conn.execute(
            "SELECT status, message FROM runs WHERE id = ?", (failed["run_id"],)
        ).fetchone()
    assert failed["status"] == "failed"
    assert run["status"] == "failed"
    assert run["message"] == "planned failure"


def test_plan_cannot_be_started_twice(tmp_path: Path) -> None:
    pipeline = Pipeline(_config(tmp_path))
    pipeline.init_db()
    plan = pipeline.create_discovery_plan()

    pipeline.db.plans.start_run(int(plan["id"]))

    with pytest.raises(ValueError, match="already been started"):
        pipeline.db.plans.start_run(int(plan["id"]))


def test_rotation_uses_only_completed_plans_and_respects_cap(tmp_path: Path) -> None:
    config = _config(tmp_path)
    config.tracklists_1001.respect_anchor_cooldown = False
    config.tracklists_1001.completed_plan_rotation_window = 3
    config.tracklists_1001.max_source_appearances_in_window = 1
    pipeline = Pipeline(config)
    pipeline.init_db()
    _seed_artists(pipeline.db)

    abandoned = pipeline.create_discovery_plan()
    assert pipeline.db.plans.completed_source_appearances(window=3) == {}

    run_id = pipeline.db.plans.start_run(int(abandoned["id"]))
    pipeline.db.plans.finish_run(int(abandoned["id"]), run_id, "completed")
    appearances = pipeline.db.plans.completed_source_appearances(window=3)
    first_keys = {(source["canonical_name"], source["role"]) for source in abandoned["sources"]}
    assert all(appearances[key] == 1 for key in first_keys)

    next_plan = pipeline.create_discovery_plan()
    next_keys = {(source["canonical_name"], source["role"]) for source in next_plan["sources"]}
    assert first_keys.isdisjoint(next_keys)
    assert next_plan["planning_diagnostics"]["rotation_exclusions"]
