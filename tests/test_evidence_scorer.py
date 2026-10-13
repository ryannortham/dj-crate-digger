from __future__ import annotations

import pytest
from pydantic import ValidationError

from crate_digger.config import AppConfig
from crate_digger.curation.bifrost import (
    BatchEvidenceScoreOutput,
    EvidenceScoreOutput,
    StructuredLLMCurator,
    validate_evidence_scores,
)
from crate_digger.curation.evidence import (
    SCORER_POLICY_VERSION,
    build_candidate_evidence_packet,
    circulation_interpretation,
)
from crate_digger.db import Database
from crate_digger.models import CurationDecision, Discovery
from crate_digger.pipeline import Pipeline


def _packet(candidate_id: int = 1) -> dict[str, object]:
    return {
        "candidate_id": candidate_id,
        "identity": {"artist": "Artist", "title": "Track"},
        "metadata": {
            field: {
                "value": [] if field == "genres" else None,
                "availability": {"status": "unavailable"},
            }
            for field in ("genres", "bpm", "key", "release_date")
        },
        "evidence_registry": {f"candidate:{candidate_id}": {"kind": "identity"}},
    }


def test_circulation_interpretation_boundaries() -> None:
    assert circulation_interpretation(1)["label"] == "initial_discovery"
    assert circulation_interpretation(3)["label"] == "positive_corroboration"
    assert circulation_interpretation(7)["label"] == "strong_circulation"
    assert circulation_interpretation(8)["label"] == "potential_overexposure"
    assert circulation_interpretation(1)["overexposure_applicable"] is False


def test_scorer_contract_rejects_provider_approval_and_rank() -> None:
    with pytest.raises(ValidationError):
        BatchEvidenceScoreOutput.model_validate(
            {
                "results": [
                    {
                        "candidate_id": 1,
                        "score": 75,
                        "approval": True,
                        "rank": 1,
                        "evidence_ids": ["candidate:1"],
                        "reason": "Identity evidence.",
                    }
                ]
            }
        )


def test_scorer_validation_rejects_unknown_evidence_and_unavailable_claims() -> None:
    output = BatchEvidenceScoreOutput(
        results=[
            EvidenceScoreOutput(
                candidate_id=1,
                score=75,
                evidence_ids=["candidate:1", "invented:genre"],
                reason="The genre is house at 128 BPM.",
            )
        ]
    )

    with pytest.raises(ValueError, match="unknown evidence.*unavailable"):
        validate_evidence_scores(output, [_packet()])


def test_provider_repairs_once_without_changing_evidence_payload() -> None:
    class Structured:
        def __init__(self) -> None:
            self.requests: list[list[list[str]]] = []

        def invoke(self, messages):  # type: ignore[no-untyped-def]
            self.requests.append(messages)
            if len(self.requests) == 1:
                return {
                    "results": [
                        {
                            "candidate_id": 1,
                            "score": 75,
                            "approval": True,
                            "evidence_ids": ["candidate:1"],
                            "reason": "Identity evidence.",
                        }
                    ]
                }
            return {
                "results": [
                    {
                        "candidate_id": 1,
                        "score": 75,
                        "evidence_ids": ["candidate:1"],
                        "reason": "Identity evidence.",
                    }
                ]
            }

    curator = StructuredLLMCurator.__new__(StructuredLLMCurator)
    curator.structured_scorer = Structured()
    curator.last_scorer_requests = []
    curator.last_scorer_responses = []
    curator.last_scorer_repairs = []

    result = curator.evaluate_scores([_packet()])

    assert result[1].score == 75
    assert curator.last_scorer_repairs == [True]
    first, second = curator.last_scorer_requests
    assert first["evidence_hash"] == second["evidence_hash"]
    assert first["messages"] == second["messages"][:-1]


def test_evidence_packet_keeps_missing_metadata_unavailable() -> None:
    signal = {
        "genres": [],
        "circulation": {
            "version": "candidate-circulation-v1",
            "band_version": "circulation-bands-v1",
            "band": "emerging",
            "distinct_sets": 1,
            "distinct_selectors": 1,
            "verified_selectors": 0,
            "distinct_source_families": 1,
            "source_family_concentration": 1.0,
            "first_seen_at": "2026-07-01T00:00:00+00:00",
            "last_seen_at": "2026-07-01T00:00:00+00:00",
            "time_weighted_sets": 1.0,
            "half_life_days": 45,
            "availability": {"status": "present", "reason": None},
            "source_sets": [
                {
                    "source_set_id": 3,
                    "title": "Example Set",
                    "canonical_url": "https://example.test/set",
                }
            ],
            "source_families": ["fixture"],
        },
    }
    packet = build_candidate_evidence_packet(
        row={
            "id": 1,
            "artist": "Artist",
            "title": "Track",
            "canonical_key": "artist:track",
            "genre": None,
            "bpm": None,
            "key": None,
            "release_date": None,
        },
        signal=signal,
        role_evidence={"producers": [], "selectors": [], "feedback": {}},
        taste_intent={
            "familiarity": 50,
            "selector_trust": 50,
            "exposure_preference": {"value": 50, "posture": "balanced"},
            "freshness": {"value": 50, "max_tracklist_age_days": 90},
        },
        taste_intent_hash="taste-hash",
        prior_display_count=0,
        model_id="fixture",
    )

    assert all(
        field["availability"]["status"] == "unavailable" for field in packet["metadata"].values()
    )
    assert packet["circulation"]["interpretation"]["label"] == "initial_discovery"
    assert packet["circulation"]["interpretation"]["exposure_preference_application"] == {
        "applicable": False,
        "instruction": (
            "Exposure preference is not applicable to this candidate; "
            "independent circulation remains positive evidence."
        ),
    }


def test_provider_failure_preserves_previous_live_queue(tmp_path) -> None:
    class Live:
        def evaluate_batch(self, candidates):  # type: ignore[no-untyped-def]
            return {
                candidate.candidate_id: CurationDecision(
                    approved=True,
                    score=80,
                    reason="Existing live result.",
                    tags=[],
                    risk_flags=[],
                    rank=index,
                )
                for index, candidate in enumerate(candidates, start=1)
            }

    class Failing:
        model_id = "failing-model"

        def evaluate_scores(self, packets):  # type: ignore[no-untyped-def]
            raise RuntimeError("provider unavailable")

    config = AppConfig()
    config.database.path = tmp_path / "failure.sqlite"
    db = Database(config.database.path)
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Existing",
            title="Queue",
            source="fixture",
            source_url="https://example.test/existing",
        )
    )
    Pipeline(config).curate(curator=Live())
    with db.connect() as conn:
        before = (
            conn.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM recommendation_exposures").fetchone()[0],
        )
    db.candidates.upsert_discovery(
        Discovery(
            artist="New",
            title="Candidate",
            source="fixture",
            source_url="https://example.test/new",
        )
    )
    config.curation.policy = SCORER_POLICY_VERSION

    with pytest.raises(RuntimeError, match="provider unavailable"):
        Pipeline(config).curate(curator=Failing())

    with db.connect() as conn:
        after = (
            conn.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM recommendation_exposures").fetchone()[0],
        )
        failed = conn.execute(
            "SELECT status FROM curation_cohorts ORDER BY id DESC LIMIT 1"
        ).fetchone()["status"]
    assert after == before
    assert failed == "failed"


def test_multi_batch_scores_receive_complete_cohort_calibration(tmp_path) -> None:
    class Calibrating:
        model_id = "calibration-model"

        def __init__(self) -> None:
            self.calibration_candidate_ids: list[int] = []

        def evaluate_scores(self, packets):  # type: ignore[no-untyped-def]
            return {
                int(packet["candidate_id"]): EvidenceScoreOutput(
                    candidate_id=int(packet["candidate_id"]),
                    score=70,
                    evidence_ids=[f"candidate:{packet['candidate_id']}"],
                    reason="Candidate identity evidence.",
                )
                for packet in packets
            }

        def calibrate_scores(self, packets, scores):  # type: ignore[no-untyped-def]
            self.calibration_candidate_ids = [int(packet["candidate_id"]) for packet in packets]
            return {
                candidate_id: score.model_copy(update={"score": 90 if index == 0 else 65})
                for index, (candidate_id, score) in enumerate(sorted(scores.items()))
            }

    config = AppConfig()
    config.database.path = tmp_path / "calibration.sqlite"
    config.curation.policy = SCORER_POLICY_VERSION
    config.curation.provider_batch_size = 1
    db = Database(config.database.path)
    db.init()
    for index in range(2):
        db.candidates.upsert_discovery(
            Discovery(
                artist=f"Artist {index}",
                title=f"Track {index}",
                source="fixture",
                source_url=f"https://example.test/{index}",
            )
        )
    scorer = Calibrating()

    results = Pipeline(config).curate(curator=scorer)

    assert len(scorer.calibration_candidate_ids) == 2
    assert [result.decision.score for result in results] == [90, 65]
    assert [result.decision.rank for result in results] == [1, 2]


def test_evidence_cohort_never_exceeds_queue_capacity(tmp_path) -> None:
    class Scorer:
        model_id = "capacity-model"

        def evaluate_scores(self, packets):  # type: ignore[no-untyped-def]
            return {
                int(packet["candidate_id"]): EvidenceScoreOutput(
                    candidate_id=int(packet["candidate_id"]),
                    score=70,
                    evidence_ids=[f"candidate:{packet['candidate_id']}"],
                    reason="Candidate identity evidence.",
                )
                for packet in packets
            }

    config = AppConfig()
    config.database.path = tmp_path / "capacity.sqlite"
    config.curation.policy = SCORER_POLICY_VERSION
    config.curation.queue_capacity = 2
    config.curation.provider_batch_size = 2
    db = Database(config.database.path)
    db.init()
    run_id = db.candidates.start_dig_run()
    for index in range(5):
        db.candidates.upsert_discovery(
            Discovery(
                artist=f"Capacity Artist {index}",
                title=f"Capacity Track {index}",
                source="fixture",
                source_url=f"https://example.test/capacity-{index}",
            ),
            run_id=run_id,
        )

    results = Pipeline(config).curate(run_id=run_id, curator=Scorer())

    assert len(results) == 2
    assert len(db.candidates.unevaluated_run_candidates(run_id)) == 3
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM curation_cohort_members").fetchone()[0] == 2
