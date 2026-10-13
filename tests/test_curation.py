import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from crate_digger.config import AppConfig
from crate_digger.curation.bifrost import (
    BatchCurationOutputItem,
    build_rerank_summaries,
    normalise_batch_ranks,
)
from crate_digger.curation.errors import CurationProviderFailure
from crate_digger.curation.prompts import SYSTEM_PROMPT
from crate_digger.db import Database
from crate_digger.models import CandidatePayload, CurationDecision, Discovery, RekordboxTrack
from crate_digger.pipeline import Pipeline
from crate_digger.track_utils import (
    AffinityArtist,
    extract_title_credits,
    is_unknown_track,
    match_title_credits,
    selector_from_tracklist_title,
)


def test_prompt_allows_recognisable_tracks_without_cheese() -> None:
    assert "final 0-100 score" in SYSTEM_PROMPT
    assert "distinct_sets" in SYSTEM_PROMPT
    assert "never trusted by implication" in SYSTEM_PROMPT
    assert "cheesy" not in SYSTEM_PROMPT.lower()


def test_scorecard_keeps_track_circulation_separate_from_selector_quality(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    for index, selector in enumerate(("Selector One", "Selector Two"), start=1):
        db.candidates.upsert_discovery(
            Discovery(
                artist="Producer One",
                title="Circulating Track",
                source="1001tracklists",
                source_url=f"https://example.test/set-{index}",
                context={"tracklist_title": f"{selector} @ Club"},
            )
        )

    candidate = db.candidates.unevaluated_candidates(1)[0]
    signal = db.candidates.candidate_signal(candidate["id"], candidate["title"])
    scorecard = db.candidates.candidate_scorecard(
        candidate["id"],
        signal,
        artist_priority=42.0,
        feedback={"track": 0, "producer": 0, "selector": 0},
    )

    assert scorecard["schema_version"] == "candidate-scorecard-v1"
    assert scorecard["circulation"]["distinct_sets"] == 2
    assert scorecard["circulation"]["distinct_selectors"] == 2
    assert scorecard["circulation"]["band"] == "supported"
    assert all(selector["score"] is None for selector in scorecard["selectors"])
    assert all(
        selector["availability"]["status"] == "missing" for selector in scorecard["selectors"]
    )


def test_candidate_scoring_does_not_rebuild_role_trust(tmp_path: Path) -> None:
    db = Database(tmp_path / "read-only-trust.sqlite")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Read Only Producer",
            title="Read Only Track",
            source="fixture",
            source_url="https://example.test/read-only",
            context={"tracklist_title": "Read Only Selector @ Club"},
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]
    with db.connect() as conn:
        conn.execute("DELETE FROM entity_role_evidence")

    signal = db.candidates.candidate_signal(candidate["id"], candidate["title"])
    db.candidates.candidate_scorecard(
        candidate["id"],
        signal,
        artist_priority=0,
        feedback={"track": 0, "producer": 0, "selector": 0},
    )

    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM entity_role_evidence").fetchone()[0] == 0


def test_blocked_role_excludes_candidate_from_curation(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Blocked Producer",
            title="Blocked Track",
            source="1001tracklists",
            source_url="https://example.test/blocked",
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]
    with db.connect() as conn:
        entity = conn.execute(
            "SELECT id FROM entities WHERE canonical_name = 'blocked producer'"
        ).fetchone()
    assert entity
    db.entities.set_preference(entity["id"], "producer", "block")

    assert db.candidates.candidate_has_blocked_role(candidate["id"])


def test_uncalibrated_selector_is_available_for_explicit_exploration(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Unknown Producer",
            title="Unknown Track",
            source="1001tracklists",
            source_url="https://example.test/unknown",
            context={"tracklist_title": "Alphabetical Selector @ Club"},
        )
    )

    anchors = db.library.anchor_candidates()

    assert [(anchor.name, anchor.evidence_state) for anchor in anchors] == [
        ("Alphabetical Selector", "uncalibrated")
    ]


def test_unfamiliar_producer_with_two_source_sets_is_exploration_eligible(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    for source in ("one", "two"):
        db.candidates.upsert_discovery(
            Discovery(
                artist="Unfamiliar Producer",
                title="Candidate Track",
                source="1001tracklists",
                source_url=f"https://example.test/{source}",
            )
        )

    producer = next(
        anchor
        for anchor in db.library.anchor_candidates()
        if anchor.name == "Unfamiliar Producer" and anchor.entity_type == "producer"
    )

    assert producer.collection_backed is False
    assert producer.unfamiliar_eligible is True
    assert producer.evidence["distinct_source_sets"] == 2


def test_selector_who_only_played_collection_producer_is_not_an_anchor(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist="Collection Producer",
                title="Owned Track",
                canonical_artist="collection producer",
                canonical_title="owned track",
                canonical_key="collection producer:owned track",
            )
        ]
    )
    db.candidates.upsert_discovery(
        Discovery(
            artist="Collection Producer",
            title="Discovered Track",
            source="1001tracklists",
            source_url="https://example.test/selector-only",
            context={"tracklist_title": "Unknown Selector @ Club"},
        )
    )

    assert all(anchor.name != "Unknown Selector" for anchor in db.library.anchor_candidates())


def test_dual_role_entity_is_deduplicated_after_role_allocation(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist="Dual Role",
                title="Owned Track",
                canonical_artist="dual role",
                canonical_title="owned track",
                canonical_key="dual role:owned track",
            )
        ]
    )
    db.candidates.upsert_discovery(
        Discovery(
            artist="Dual Role",
            title="New Track",
            source="1001tracklists",
            source_url="https://example.test/dual-role",
            context={"tracklist_title": "Dual Role @ Club"},
        )
    )
    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist="Dual Role",
                title="Owned Track",
                canonical_artist="dual role",
                canonical_title="owned track",
                canonical_key="dual role:owned track",
            )
        ]
    )

    anchors = db.library.anchor_candidates()
    from crate_digger.taste import plan_discovery_sources

    assert [anchor.canonical_name for anchor in anchors].count("dual role") == 2
    planned = plan_discovery_sources(anchors, 50, 50, 5, 0, 0)
    assert [source.canonical_name for source in planned].count("dual role") == 1


def test_run_curation_never_includes_historical_backlog(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Old Artist",
            title="Old Track",
            source="1001tracklists",
            source_url="https://example.test/old",
        )
    )
    run_id = db.candidates.start_dig_run()
    db.candidates.upsert_discovery(
        Discovery(
            artist="New Artist",
            title="New Track",
            source="1001tracklists",
            source_url="https://example.test/new",
        ),
        run_id=run_id,
    )

    rows = db.candidates.unevaluated_run_candidates(run_id)

    assert [(row["artist"], row["title"]) for row in rows] == [("New Artist", "New Track")]


def _seed_anchor_producers(db: Database, producers: list[tuple[str, int]]) -> None:
    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist=name,
                title=f"Owned Track {index}",
                canonical_artist=name.lower(),
                canonical_title=f"owned track {index}",
                canonical_key=f"{name.lower()}:owned track {index}",
                date_added=f"2026-07-{20 - index:02d}",
                play_count=plays,
                rating=3,
            )
            for index, (name, plays) in enumerate(producers)
        ],
        recent_track_window=len(producers),
    )


def test_recent_empty_anchor_check_is_cooled_down(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    _seed_anchor_producers(db, [("Empty Artist", 3)])
    db.library.save_anchor_search_checks(
        "1001tracklists",
        [{"artist": "Empty Artist", "outcome": "empty", "loaded": 0}],
    )

    eligible, cooled_down = db.library.eligible_anchor_artists(
        "1001tracklists", {"empty": 72}, respect_cooldown=True
    )

    assert eligible == []
    assert cooled_down == 1


def test_cooldowned_top_sources_are_replaced_by_collection_backfill(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    now = datetime.now(UTC).isoformat()
    _seed_anchor_producers(
        db,
        [("Producer 1", 10), ("Producer 2", 9), ("Producer 3", 8), ("Producer 4", 7)],
    )
    with db.connect() as conn:
        for index in (1, 2):
            conn.execute(
                """
                INSERT INTO anchor_search_checks (
                    source, canonical_artist, display_artist, checked_at, outcome
                ) VALUES ('1001tracklists', ?, ?, ?, 'productive')
                """,
                (f"producer {index}", f"Producer {index}", now),
            )

    eligible, cooled_down = db.library.eligible_anchor_artists(
        "1001tracklists", {"productive": 12}, limit=2, backfill_cap=2
    )

    assert eligible == ["Producer 3", "Producer 4"]
    assert cooled_down == 2


def test_ignore_anchor_cooldown_returns_recently_checked_anchor(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    _seed_anchor_producers(db, [("Empty Artist", 3)])
    db.library.save_anchor_search_checks(
        "1001tracklists",
        [{"artist": "Empty Artist", "outcome": "empty", "loaded": 0}],
    )

    eligible, cooled_down = db.library.eligible_anchor_artists(
        "1001tracklists", {"empty": 72}, respect_cooldown=False
    )

    assert eligible == ["Empty Artist"]
    assert cooled_down == 0


def test_stale_anchor_check_is_eligible(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    old = (datetime.now(UTC) - timedelta(hours=73)).isoformat()
    _seed_anchor_producers(db, [("Empty Artist", 3)])
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO anchor_search_checks (
                source, canonical_artist, display_artist, checked_at, outcome
            ) VALUES (?, ?, ?, ?, ?)
            """,
            ("1001tracklists", "empty artist", "Empty Artist", old, "empty"),
        )

    eligible, cooled_down = db.library.eligible_anchor_artists(
        "1001tracklists", {"empty": 72}, respect_cooldown=True
    )

    assert eligible == ["Empty Artist"]
    assert cooled_down == 0


def test_unknown_id_tracks_are_detected() -> None:
    assert is_unknown_track("Sammy Virji", "ID")
    assert is_unknown_track("ID", "ID")
    assert not is_unknown_track("Artist", "ID Remix")
    assert not is_unknown_track("Artist", "Identity")


def test_selector_is_extracted_from_tracklist_titles() -> None:
    assert selector_from_tracklist_title("Sammy Virji @ circuitGROUNDS") == "Sammy Virji"
    assert selector_from_tracklist_title("John Summit - Experts Only Radio 056") == "John Summit"


def test_title_credit_matches_high_affinity_artist() -> None:
    matches = match_title_credits(
        "Back Seat (Chris Lorenzo Remix)",
        [
            AffinityArtist("Chris Lorenzo", "chris lorenzo", 27.25),
            AffinityArtist("Chris Lorenzo & Fly With Us", "chris lorenzo fly with us", 18.0),
        ],
    )

    assert extract_title_credits("Back Seat (Chris Lorenzo Remix)") == [("Chris Lorenzo", "remix")]
    assert [match.matched_artist for match in matches] == ["Chris Lorenzo"]
    assert matches[0].credit_type == "remix"


def test_title_credit_preserves_catz_n_dogz() -> None:
    matches = match_title_credits(
        "Classic Vocal (Catz 'n Dogz Remix)",
        [AffinityArtist("Catz 'n Dogz", "catz n dogz", 15.5)],
    )

    assert matches[0].matched_artist == "Catz 'n Dogz"


def test_save_evaluation_updates_existing_decision(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Recognisable Artist",
            title="Useful Club Mix",
            source="test",
            source_url="test://tracklist",
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]

    db.candidates.save_evaluation(
        candidate["id"],
        CurationDecision(
            approved=False,
            score=30,
            reason="Old harsh decision.",
            tags=[],
            risk_flags=["too-known"],
        ),
    )
    db.candidates.save_evaluation(
        candidate["id"],
        CurationDecision(
            approved=True,
            score=70,
            reason="Recognisable but useful.",
            tags=["review"],
            risk_flags=[],
        ),
    )

    approved = db.candidates.candidate_report_rows("approved", 10)

    assert len(approved) == 1
    assert approved[0]["score"] == 70
    assert approved[0]["reason"] == "Recognisable but useful."


def test_same_candidate_in_same_set_is_not_counted_twice(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()

    assert db.candidates.upsert_discovery(
        Discovery(
            artist="Repeat Producer",
            title="Useful Track",
            source="1001tracklists",
            source_url="https://example.test/set-1",
            context={"cue": "01", "tracklist_title": "Selector @ Club"},
        )
    )
    assert not db.candidates.upsert_discovery(
        Discovery(
            artist="Repeat Producer",
            title="Useful Track",
            source="1001tracklists",
            source_url="https://example.test/set-1",
            context={"cue": "02", "tracklist_title": "Selector @ Club"},
        )
    )

    summary = db.reports.source_summary()

    assert summary["discoveries"] == 1
    assert summary["candidates"] == 1
    assert summary["sets"] == 1


def test_rejected_candidates_can_be_selected_for_recuration(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Popular Producer",
            title="Not Cheesy Remix",
            source="test",
            source_url="test://tracklist",
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]
    db.candidates.save_evaluation(
        candidate["id"],
        CurationDecision(
            approved=False,
            score=42,
            reason="Rejected by old prompt.",
            tags=[],
            risk_flags=[],
        ),
    )

    rejected = db.candidates.rejected_candidates(10)

    assert len(rejected) == 1
    assert rejected[0]["artist"] == "Popular Producer"


def test_candidate_signal_counts_sets_and_matches_remixer(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.library.upsert_rekordbox_tracks(
        [
            RekordboxTrack(
                artist="Chris Lorenzo",
                title="Owned Tune",
                canonical_artist="chris lorenzo",
                canonical_title="owned tune",
                canonical_key="chris lorenzo:owned tune",
                date_added="2026-01-01",
            )
        ]
    )
    for source_url, tracklist_title in (
        ("https://example.test/set-a", "Sammy Virji @ circuitGROUNDS"),
        ("https://example.test/set-b", "John Summit - Experts Only Radio 056"),
    ):
        db.candidates.upsert_discovery(
            Discovery(
                artist="Anna Lunoe",
                title="Back Seat (Chris Lorenzo Remix)",
                source="1001tracklists",
                source_url=source_url,
                context={"tracklist_title": tracklist_title, "genres": ["Tech House"]},
            )
        )
    candidate = db.candidates.unevaluated_candidates(1)[0]

    signal = db.candidates.candidate_signal(candidate["id"], candidate["title"])

    assert signal["set_count"] == 2
    assert set(signal["selectors"]) == {"Sammy Virji", "John Summit"}
    assert signal["genres"] == ["Tech House"]
    assert signal["matched_remixers_summary"] == "Chris Lorenzo remix"


def test_source_summary_and_trends_count_distinct_sets(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    for source_url, tracklist_title in (
        ("https://example.test/set-a", "Sammy Virji @ circuitGROUNDS"),
        ("https://example.test/set-b", "John Summit - Experts Only Radio 056"),
    ):
        db.candidates.upsert_discovery(
            Discovery(
                artist="Trend Artist",
                title="Trend Track",
                source="1001tracklists",
                source_url=source_url,
                context={"tracklist_title": tracklist_title},
            )
        )

    summary = db.reports.source_summary()
    trends = db.candidates.trend_rows(10)

    assert summary["sets"] == 2
    assert summary["tracks_seen_in_2_plus_sets"] == 1
    assert trends[0]["sets"] == 2
    assert trends[0]["discoveries"] == 2


@pytest.mark.parametrize(
    ("set_count", "verified_selector_count", "expected_band"),
    [(1, 0, "emerging"), (2, 0, "supported"), (4, 2, "current"), (8, 2, "saturated")],
)
def test_normalized_circulation_band_boundaries(
    tmp_path: Path,
    set_count: int,
    verified_selector_count: int,
    expected_band: str,
) -> None:
    db = Database(tmp_path / f"circulation-{set_count}.sqlite")
    db.init()
    for index in range(set_count):
        db.candidates.upsert_discovery(
            Discovery(
                artist="Boundary Producer",
                title="Boundary Track",
                source="family-a" if index % 2 == 0 else "family-b",
                source_url=f"https://example.test/boundary-{index}",
                context={"tracklist_title": f"Selector {index} @ Club"},
            )
        )
    candidate = db.candidates.unevaluated_candidates(1)[0]
    with db.connect() as conn:
        selector_ids = [
            row["entity_id"]
            for row in conn.execute(
                "SELECT DISTINCT entity_id FROM source_selectors ORDER BY entity_id"
            ).fetchall()
        ]
        for selector_id in selector_ids[:verified_selector_count]:
            conn.execute(
                "UPDATE source_selectors SET verification_status='verified' WHERE entity_id=?",
                (selector_id,),
            )

    circulation = db.candidates.candidate_circulation(candidate["id"])

    assert circulation["band"] == expected_band
    assert circulation["distinct_sets"] == set_count
    assert circulation["distinct_source_families"] == min(set_count, 2)
    assert circulation["source_family_concentration"] >= 0.5
    assert circulation["first_seen_at"] is not None
    assert circulation["last_seen_at"] is not None


def test_closed_cohort_is_bounded_and_excess_remains_unevaluated(tmp_path: Path) -> None:
    class RankedCurator:
        def evaluate_batch(self, candidates):  # type: ignore[no-untyped-def]
            assert len(candidates) == 2
            return {
                candidate.candidate_id: CurationDecision(
                    approved=True,
                    score=80 - index,
                    reason="Ranked fixture",
                    tags=[],
                    risk_flags=[],
                    rank=index,
                    ordering_rationale="Fixture ordering",
                )
                for index, candidate in enumerate(candidates, start=1)
            }

    db_path = tmp_path / "bounded.sqlite"
    config = AppConfig()
    config.database.path = db_path
    db = Database(db_path)
    db.init()
    for index in range(3):
        db.candidates.upsert_discovery(
            Discovery(
                artist=f"Bounded Artist {index}",
                title=f"Bounded Track {index}",
                source="fixture",
                source_url=f"https://example.test/bounded-{index}",
            )
        )

    results = Pipeline(config).curate(limit=2, curator=RankedCurator())  # type: ignore[arg-type]

    assert [result.decision.rank for result in results] == [1, 2]
    assert len(db.candidates.unevaluated_candidates(10)) == 1
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM curation_cohort_members").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM curation_rank_history").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM evaluation_history").fetchone()[0] == 2


def test_provider_failure_preserves_queue_without_polluting_history(tmp_path: Path) -> None:
    class FailingCurator:
        def evaluate_batch(self, candidates):  # type: ignore[no-untyped-def]
            raise RuntimeError("fixture outage")

    db_path = tmp_path / "fallback.sqlite"
    config = AppConfig()
    config.database.path = db_path
    db = Database(db_path)
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Fallback Artist",
            title="Fallback Track",
            source="fixture",
            source_url="https://example.test/fallback",
        )
    )

    with pytest.raises(CurationProviderFailure, match="queue was preserved"):
        Pipeline(config).curate(limit=1, curator=FailingCurator())  # type: ignore[arg-type]

    with db.connect() as conn:
        attempts = conn.execute(
            "SELECT status, fallback FROM curation_attempts ORDER BY attempt_number"
        ).fetchall()
        cohort = conn.execute("SELECT status FROM curation_cohorts").fetchone()
        evaluations = conn.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0]
        history = conn.execute("SELECT COUNT(*) FROM evaluation_history").fetchone()[0]
        exposures = conn.execute("SELECT COUNT(*) FROM recommendation_exposures").fetchone()[0]
    assert [(row["status"], row["fallback"]) for row in attempts] == [
        ("provider_failed", 0),
    ]
    assert cohort["status"] == "failed"
    assert evaluations == 0
    assert history == 0
    assert exposures == 0
    assert len(db.candidates.unevaluated_candidates(10)) == 1


def test_partial_provider_response_fails_closed_for_the_complete_cohort(tmp_path: Path) -> None:
    class PartialCurator:
        def evaluate_batch(self, candidates):  # type: ignore[no-untyped-def]
            candidate = candidates[0]
            return {
                candidate.candidate_id: CurationDecision(
                    approved=True,
                    score=90,
                    reason="Incomplete response",
                    tags=[],
                    risk_flags=[],
                    rank=1,
                )
            }

    db_path = tmp_path / "partial.sqlite"
    config = AppConfig()
    config.database.path = db_path
    db = Database(db_path)
    db.init()
    for index in range(2):
        db.candidates.upsert_discovery(
            Discovery(
                artist=f"Partial Artist {index}",
                title=f"Partial Track {index}",
                source="fixture",
                source_url=f"https://example.test/partial-{index}",
            )
        )

    with pytest.raises(CurationProviderFailure, match="no scores were published"):
        Pipeline(config).curate(limit=2, curator=PartialCurator())  # type: ignore[arg-type]

    with db.connect() as conn:
        attempts = conn.execute(
            "SELECT status FROM curation_attempts ORDER BY attempt_number"
        ).fetchall()
        evaluations = conn.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0]
        history = conn.execute("SELECT COUNT(*) FROM evaluation_history").fetchone()[0]
    assert [row["status"] for row in attempts] == ["provider_failed"]
    assert evaluations == 0
    assert history == 0
    assert len(db.candidates.unevaluated_candidates(10)) == 2


def test_invalid_structured_batch_retries_once_before_success(tmp_path: Path) -> None:
    class PartialThenCompleteCurator:
        def __init__(self) -> None:
            self.calls = 0
            self.repair_calls = 0
            self.repair_error: ValueError | None = None

        def evaluate_batch(self, candidates):  # type: ignore[no-untyped-def]
            self.calls += 1
            selected = candidates[:1]
            return {
                candidate.candidate_id: CurationDecision(
                    approved=True,
                    score=80,
                    reason="Recovered structured output",
                    tags=[],
                    risk_flags=[],
                    rank=index,
                )
                for index, candidate in enumerate(selected, start=1)
            }

        def repair_batch(self, candidates, error):  # type: ignore[no-untyped-def]
            self.repair_calls += 1
            self.repair_error = error
            return {
                candidate.candidate_id: CurationDecision(
                    approved=True,
                    score=80,
                    reason="Recovered structured output",
                    tags=[],
                    risk_flags=[],
                    rank=index,
                )
                for index, candidate in enumerate(candidates, start=1)
            }

    db_path = tmp_path / "validation-retry.sqlite"
    config = AppConfig()
    config.database.path = db_path
    db = Database(db_path)
    db.init()
    for index in range(2):
        db.candidates.upsert_discovery(
            Discovery(
                artist=f"Retry Artist {index}",
                title=f"Retry Track {index}",
                source="fixture",
                source_url=f"https://example.test/retry-{index}",
            )
        )
    curator = PartialThenCompleteCurator()

    results = Pipeline(config).curate(limit=2, curator=curator)  # type: ignore[arg-type]

    assert curator.calls == 1
    assert curator.repair_calls == 1
    assert isinstance(curator.repair_error, ValueError)
    assert len(results) == 2
    assert all(not result.decision.fallback for result in results)


def test_pipeline_derives_approval_from_configured_cutoff(tmp_path: Path) -> None:
    class ConflictingCurator:
        def evaluate_batch(self, candidates):  # type: ignore[no-untyped-def]
            candidate = candidates[0]
            return {
                candidate.candidate_id: CurationDecision(
                    approved=True,
                    score=64,
                    reason="Provider approval conflicts with the configured cutoff",
                    tags=[],
                    risk_flags=[],
                    rank=1,
                )
            }

    config = AppConfig()
    config.database.path = tmp_path / "cutoff.sqlite"
    Database(config.database.path).init()
    Database(config.database.path).candidates.upsert_discovery(
        Discovery(
            artist="Cutoff Artist",
            title="Cutoff Track",
            source="fixture",
            source_url="https://example.test/cutoff",
        )
    )

    result = Pipeline(config).curate(limit=1, curator=ConflictingCurator())[0]  # type: ignore[arg-type]

    assert result.decision.score == 64
    assert result.decision.approved is False
    assert result.decision.fallback is False


def test_duplicate_provider_ranks_are_repaired_without_losing_decisions() -> None:
    items = [
        BatchCurationOutputItem(
            candidate_id=1,
            approved=True,
            score=70,
            reason="First",
            rank=1,
        ),
        BatchCurationOutputItem(
            candidate_id=2,
            approved=True,
            score=90,
            reason="Higher-scored duplicate rank",
            rank=1,
        ),
        BatchCurationOutputItem(
            candidate_id=3,
            approved=False,
            score=40,
            reason="Gap",
            rank=4,
        ),
    ]

    ranked, repaired = normalise_batch_ranks(items)

    assert repaired
    assert [(rank, item.candidate_id) for rank, item in ranked] == [(1, 2), (2, 1), (3, 3)]


def test_global_rerank_summary_includes_selector_trust_and_preferences() -> None:
    candidate = CandidatePayload(
        candidate_id=7,
        artist="Preferred Artist",
        title="Preferred Track",
        scorecard={
            "selectors": [
                {
                    "name": "Wongo",
                    "state": "uncalibrated",
                    "score": 30,
                    "preference": "favorite",
                    "availability": {"status": "present"},
                }
            ],
            "preferences": {"selectors": {"42": "favorite"}, "producers": {}},
            "circulation": {"band": "supported", "distinct_selectors": 2},
            "exposure": {"posture": "selective"},
            "taste_profile": {"selector_trust": 75},
        },
    )
    decision = CurationDecision(
        approved=True,
        score=82,
        reason="Strong candidate",
        tags=[],
        risk_flags=[],
        rank=1,
    )

    summary = build_rerank_summaries([candidate], {7: decision})[0]

    assert summary["selectors"] == [
        {
            "name": "Wongo",
            "state": "uncalibrated",
            "score": 30,
            "preference": "favorite",
            "availability": {"status": "present"},
        }
    ]
    assert summary["selector_preferences"] == {"42": "favorite"}
    assert summary["circulation"]["band"] == "supported"
    assert summary["exposure"]["posture"] == "selective"


def test_curation_context_uses_human_reviews_not_model_decisions(tmp_path: Path) -> None:
    db = Database(tmp_path / "human-context.sqlite")
    db.init()
    candidate_ids = {}
    for label in ("Model Only Reject", "Human Positive", "Human Negative"):
        db.candidates.upsert_discovery(
            Discovery(
                artist=label,
                title="Context Track",
                source="fixture",
                source_url=f"https://example.test/{label.lower().replace(' ', '-')}",
            )
        )
        row = next(
            row for row in db.candidates.unevaluated_candidates(10) if row["artist"] == label
        )
        candidate_ids[label] = int(row["id"])
        db.candidates.save_evaluation(
            int(row["id"]),
            CurationDecision(
                approved=False,
                score=20,
                reason="Model rejection",
                tags=[],
                risk_flags=[],
            ),
        )

    db.feedback.set_review(candidate_ids["Human Positive"], "positive")
    db.feedback.set_review(candidate_ids["Human Negative"], "negative")

    context = db.reports.curation_context(recent_examples=10)

    assert {
        (row["track"]["artist"], row["user_outcome"]) for row in context["recent_outcomes"]
    } == {
        ("Human Positive", "positive"),
        ("Human Negative", "negative"),
    }
    assert all("score" not in row for row in context["recent_outcomes"])
    assert all("reason" not in row for row in context["recent_outcomes"])
    assert context["selector_coverage_diagnostics"]["quality_signal"] is False
    assert "top_selectors" not in context
    assert "top_trends" not in context


def test_related_feedback_uses_latest_review_once_per_candidate(tmp_path: Path) -> None:
    db = Database(tmp_path / "related-feedback.sqlite")
    db.init()
    for title in ("Target Track", "Reviewed Track"):
        db.candidates.upsert_discovery(
            Discovery(
                artist="Shared Producer",
                title=title,
                source="fixture",
                source_url=f"https://example.test/{title.lower().replace(' ', '-')}",
                context={"tracklist_title": "Shared Selector @ Club"},
            )
        )
    rows = {row["title"]: row for row in db.candidates.unevaluated_candidates(10)}
    target_id = int(rows["Target Track"]["id"])
    reviewed_id = int(rows["Reviewed Track"]["id"])

    db.feedback.set_review(reviewed_id, "positive")
    db.feedback.set_review(reviewed_id, "positive")
    db.feedback.set_review(reviewed_id, "negative")

    assert db.feedback.get_candidate_producer_feedback(target_id) == -1
    assert db.feedback.get_candidate_selector_feedback(target_id) == -1


def test_manual_selector_preference_is_not_double_counted_as_trust(tmp_path: Path) -> None:
    db = Database(tmp_path / "selector-preference-scorecard.sqlite")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Preference Producer",
            title="Preference Track",
            source="fixture",
            source_url="https://example.test/preference",
            context={"tracklist_title": "Preferred Selector @ Club"},
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]
    with db.connect() as conn:
        selector = conn.execute(
            "SELECT e.id FROM entities e JOIN entity_roles er ON er.entity_id=e.id "
            "WHERE e.canonical_name='preferred selector' AND er.role='selector'"
        ).fetchone()
    db.entities.set_preference(int(selector["id"]), "selector", "favorite")
    signal = db.candidates.candidate_signal(candidate["id"], candidate["title"])

    scorecard = db.candidates.candidate_scorecard(
        candidate["id"],
        signal,
        artist_priority=0,
        feedback={"track": 0, "producer": 0, "selector": 0},
    )

    selector_evidence = scorecard["selectors"][0]
    assert selector_evidence["state"] == "uncalibrated"
    assert selector_evidence["score"] == 0
    assert selector_evidence["planning_score"] == 30
    assert selector_evidence["preference"] == "favorite"
    assert selector_evidence["preference_points"] == 30


def test_cohort_completion_rolls_back_when_an_evaluation_cannot_persist(
    tmp_path: Path, monkeypatch
) -> None:
    class RankedCurator:
        def evaluate_batch(self, candidates):  # type: ignore[no-untyped-def]
            return {
                candidate.candidate_id: CurationDecision(
                    approved=True,
                    score=80,
                    reason="Valid response",
                    tags=[],
                    risk_flags=[],
                    rank=index,
                )
                for index, candidate in enumerate(candidates, start=1)
            }

    db_path = tmp_path / "atomic.sqlite"
    config = AppConfig()
    config.database.path = db_path
    db = Database(db_path)
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Atomic Artist",
            title="Atomic Track",
            source="fixture",
            source_url="https://example.test/atomic",
        )
    )
    pipeline = Pipeline(config)

    def fail_save(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise sqlite3.IntegrityError("fixture persistence failure")

    monkeypatch.setattr(pipeline.db.candidates, "_save_evaluation", fail_save)

    with pytest.raises(sqlite3.IntegrityError, match="fixture persistence failure"):
        pipeline.curate(limit=1, curator=RankedCurator())  # type: ignore[arg-type]

    with db.connect() as conn:
        cohort = conn.execute("SELECT status FROM curation_cohorts").fetchone()
        attempt = conn.execute("SELECT status FROM curation_attempts").fetchone()
        evaluations = conn.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0]
        ranks = conn.execute("SELECT COUNT(*) FROM curation_rank_history").fetchone()[0]
    assert cohort["status"] == "failed"
    assert attempt["status"] == "invalid"
    assert evaluations == 0
    assert ranks == 0


def test_owned_and_blocked_candidates_are_filtered_before_cohort_limit(tmp_path: Path) -> None:
    class CapturingCurator:
        def __init__(self) -> None:
            self.ids: list[int] = []

        def evaluate_batch(self, candidates):  # type: ignore[no-untyped-def]
            self.ids = [candidate.candidate_id for candidate in candidates]
            return {
                candidate.candidate_id: CurationDecision(
                    approved=True,
                    score=75,
                    reason="Eligible",
                    tags=[],
                    risk_flags=[],
                    rank=index,
                    ordering_rationale="Eligible order",
                )
                for index, candidate in enumerate(candidates, start=1)
            }

    db_path = tmp_path / "filter.sqlite"
    config = AppConfig()
    config.database.path = db_path
    db = Database(db_path)
    db.init()
    for name in ("Blocked", "Eligible One", "Eligible Two"):
        db.candidates.upsert_discovery(
            Discovery(
                artist=f"{name} Producer",
                title=f"{name} Track",
                source="fixture",
                source_url=f"https://example.test/{name.lower().replace(' ', '-')}",
            )
        )
    with db.connect() as conn:
        blocked = conn.execute(
            "SELECT id FROM entities WHERE canonical_name='blocked producer'"
        ).fetchone()
    db.entities.set_preference(blocked["id"], "producer", "block")
    curator = CapturingCurator()

    results = Pipeline(config).curate(limit=2, curator=curator)  # type: ignore[arg-type]

    assert len(results) == 2
    assert len(curator.ids) == 2
    assert all("Blocked" not in result.artist for result in results)


def test_recent_trends_ignore_stale_discoveries(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Entrenched Artist",
            title="Old Dominant Track",
            source="1001tracklists",
            source_url="https://example.test/old-a",
            context={"tracklist_title": "Old Selector @ Archive"},
            discovered_at=datetime.now(UTC) - timedelta(days=180),
        )
    )
    db.candidates.upsert_discovery(
        Discovery(
            artist="Entrenched Artist",
            title="Old Dominant Track",
            source="1001tracklists",
            source_url="https://example.test/old-b",
            context={"tracklist_title": "Old Selector @ Archive"},
            discovered_at=datetime.now(UTC) - timedelta(days=180),
        )
    )
    db.candidates.upsert_discovery(
        Discovery(
            artist="Fresh Artist",
            title="Fresh Track",
            source="1001tracklists",
            source_url="https://example.test/fresh",
            context={"tracklist_title": "Fresh Selector @ Club"},
        )
    )

    trends = db.candidates.trend_rows(10, recent_days=90)
    summary = db.reports.source_summary(recent_days=90)

    assert [row["title"] for row in trends] == ["Fresh Track"]
    assert summary["sets"] == 1
    assert summary["tracks_seen_in_2_plus_sets"] == 0


def test_feedback_suppresses_track_from_queue(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Report Artist",
            title="Report Track",
            source="1001tracklists",
            source_url="https://example.test/report",
        )
    )
    candidate = db.candidates.unevaluated_candidates(1)[0]

    assert len(db.candidates.unevaluated_candidates(10)) == 1

    db.feedback.record_feedback(candidate["id"], 0)  # Dismiss

    assert len(db.candidates.unevaluated_candidates(10)) == 0


def test_report_snapshots_can_be_listed_and_loaded(tmp_path: Path) -> None:
    db = Database(tmp_path / "crate_digger.db")
    db.init()

    report_id = db.reports.save_report_snapshot(
        "source-summary",
        "Source Summary",
        "table",
        {"window_days": 120},
        {"rows": [{"metric": "sets", "value": 2}]},
    )

    reports = db.reports.report_snapshot_rows(10)
    report = db.reports.report_snapshot(report_id)

    assert reports[0]["id"] == report_id
    assert report is not None
    assert report["payload"] == {"rows": [{"metric": "sets", "value": 2}]}


def test_run_scoped_curation_honors_limit(tmp_path: Path) -> None:
    class ApprovingCurator:
        def evaluate_batch(self, candidates):  # type: ignore[no-untyped-def]
            return {
                candidate.candidate_id: CurationDecision(
                    approved=True,
                    score=75,
                    reason="Fixture approval",
                    tags=[],
                    risk_flags=[],
                    rank=index,
                    ordering_rationale="Fixture order",
                )
                for index, candidate in enumerate(candidates, start=1)
            }

    db_path = tmp_path / "crate_digger.db"
    cfg = AppConfig()
    cfg.database.path = db_path
    db = Database(db_path)
    db.init()
    run_id = db.candidates.start_dig_run()
    for index in range(3):
        db.candidates.upsert_discovery(
            Discovery(
                artist=f"Limited Artist {index}",
                title=f"Limited Track {index}",
                source="fixture",
                source_url=f"https://example.test/limited-{index}",
            ),
            run_id=run_id,
        )

    results = Pipeline(cfg).curate(run_id=run_id, limit=1, curator=ApprovingCurator())  # type: ignore[arg-type]

    assert len(results) == 1
    assert len(db.candidates.candidate_report_rows("evaluated", 10)) == 1


def test_run_scoped_curation_caps_cohort_and_leaves_overflow_queued(
    tmp_path: Path,
) -> None:
    class ApprovingCurator:
        def __init__(self) -> None:
            self.chunk_sizes: list[int] = []
            self.rerank_ids: list[int] = []

        def evaluate_batch(self, candidates):  # type: ignore[no-untyped-def]
            self.chunk_sizes.append(len(candidates))
            return {
                candidate.candidate_id: CurationDecision(
                    approved=True,
                    score=75,
                    reason="Fixture approval",
                    tags=[],
                    risk_flags=[],
                    rank=index,
                )
                for index, candidate in enumerate(candidates, start=1)
            }

        def rerank_batch(self, candidates, decisions):  # type: ignore[no-untyped-def]
            self.rerank_ids = [candidate.candidate_id for candidate in candidates]
            ordered = list(reversed(self.rerank_ids))
            return (
                {candidate_id: rank for rank, candidate_id in enumerate(ordered, 1)},
                {candidate_id: f"Global rationale {candidate_id}" for candidate_id in ordered},
                False,
            )

    db_path = tmp_path / "default-run-limit.sqlite"
    config = AppConfig()
    config.database.path = db_path
    config.curation.max_candidates_per_run = 2
    config.curation.queue_capacity = 3
    db = Database(db_path)
    db.init()
    run_id = db.candidates.start_dig_run()
    for index in range(5):
        db.candidates.upsert_discovery(
            Discovery(
                artist=f"Default Limit Artist {index}",
                title=f"Default Limit Track {index}",
                source="fixture",
                source_url=f"https://example.test/default-limit-{index}",
            ),
            run_id=run_id,
        )

    curator = ApprovingCurator()
    results = Pipeline(config).curate(
        run_id=run_id,
        curator=curator,  # type: ignore[arg-type]
    )

    assert len(results) == 3
    assert curator.chunk_sizes == [2, 1]
    assert len(curator.rerank_ids) == 3
    assert sorted(result.decision.rank for result in results) == [1, 2, 3]
    assert all(
        result.decision.ordering_rationale.startswith("Global rationale") for result in results
    )
    assert len(db.candidates.unevaluated_run_candidates(run_id)) == 2


def test_chunk_failure_discards_entire_cohort_and_preserves_queue(tmp_path: Path) -> None:
    class FailingMiddleCurator:
        def __init__(self) -> None:
            self.calls = 0

        def evaluate_batch(self, candidates):  # type: ignore[no-untyped-def]
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("middle chunk failed")
            return {
                candidate.candidate_id: CurationDecision(
                    approved=True,
                    score=80,
                    reason="LLM decision",
                    tags=[],
                    risk_flags=[],
                    rank=index,
                )
                for index, candidate in enumerate(candidates, start=1)
            }

        def rerank_batch(self, candidates, decisions):  # type: ignore[no-untyped-def]
            ordered = sorted(
                decisions, key=lambda candidate_id: (-decisions[candidate_id].score, candidate_id)
            )
            return (
                {candidate_id: rank for rank, candidate_id in enumerate(ordered, 1)},
                {candidate_id: "Global chunk comparison" for candidate_id in ordered},
                False,
            )

    db_path = tmp_path / "chunk-failure.sqlite"
    config = AppConfig()
    config.database.path = db_path
    config.curation.max_candidates_per_run = 2
    db = Database(db_path)
    db.init()
    run_id = db.candidates.start_dig_run()
    for index in range(5):
        db.candidates.upsert_discovery(
            Discovery(
                artist=f"Chunk Artist {index}",
                title=f"Chunk Track {index}",
                source="fixture",
                source_url=f"https://example.test/chunk-{index}",
            ),
            run_id=run_id,
        )

    with pytest.raises(CurationProviderFailure, match="middle chunk failed"):
        Pipeline(config).curate(
            run_id=run_id,
            curator=FailingMiddleCurator(),  # type: ignore[arg-type]
        )

    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM evaluation_history").fetchone()[0] == 0
        assert conn.execute("SELECT status FROM curation_cohorts").fetchone()[0] == "failed"
    assert len(db.candidates.unevaluated_run_candidates(run_id)) == 5
