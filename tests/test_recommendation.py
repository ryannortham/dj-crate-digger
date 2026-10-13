from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

from crate_digger.config import AlignmentPolicyConfig, AppConfig
from crate_digger.curation.bifrost import (
    BatchModifierOutput,
    EvidenceScoreOutput,
    StructuredLLMCurator,
    build_modifier_request,
    validate_modifier_output,
)
from crate_digger.curation.errors import CurationProviderFailure
from crate_digger.curation.evidence import SCORER_POLICY_VERSION
from crate_digger.db import Database
from crate_digger.models import (
    CandidateAlignmentScorecardV2,
    CurationDecision,
    Discovery,
    LLMModifierOutput,
    RekordboxTrack,
)
from crate_digger.pipeline import Pipeline
from crate_digger.recommendation import (
    AllocatedCandidate,
    ScoredCandidate,
    allocate_lane_counts,
    assign_lanes,
    build_collection_profile,
    canonical_work_key,
    derive_exploration_seed,
    effective_lane_shares,
    rerank_queue,
    score_candidate,
)


def _snapshot(candidate_id: int = 1) -> dict[str, object]:
    return {
        "candidate_id": candidate_id,
        "genres": ["house"],
        "producers": [
            {
                "entity_id": 10,
                "score": 80,
                "projection_version": "producer-v1",
                "preference": "default",
            }
        ],
        "selectors": [
            {
                "entity_id": 20,
                "score": 70,
                "state": "proven",
                "projection_version": "selector-v1",
                "preference": "default",
            }
        ],
        "circulation": {
            "distinct_sets": 2,
            "distinct_selectors": 2,
            "distinct_source_families": 2,
            "source_family_concentration": 0.5,
            "last_seen_at": "2026-07-26T00:00:00+00:00",
            "band": "supported",
            "source_sets": [{"id": 30}],
        },
        "feedback": {"track": 0, "producer": 1, "selector": 0},
        "has_feedback": True,
        "exposure": {"saturation_penalty": 0.5},
    }


def _scored(candidate_id: int, lanes: list[str], score: float = 50) -> ScoredCandidate:
    card = score_candidate(
        _snapshot(candidate_id), {"genre_distribution": {"house": 1}}, AlignmentPolicyConfig()
    )
    card = CandidateAlignmentScorecardV2.model_validate(
        {
            **card.model_dump(),
            "exploitation_score": score,
            "lane_eligibility": lanes,
        }
    )
    return ScoredCandidate(
        candidate_id=candidate_id,
        artist=f"Artist {candidate_id}",
        title="Shared Track" if candidate_id < 3 else f"Track {candidate_id}",
        scorecard=card,
        primary_producers=(f"producer-{candidate_id // 3}",),
        selectors=(f"selector-{candidate_id // 5}",),
        source_sets=(f"set-{candidate_id // 4}",),
        canonical_work_key=canonical_work_key(
            f"Artist {candidate_id}",
            "Shared Track" if candidate_id < 3 else f"Track {candidate_id}",
        ),
    )


class _EvidenceScorer:
    def __init__(self, model_id: str, scores: dict[int, int] | None = None) -> None:
        self.model_id = model_id
        self.scores = scores or {}

    def evaluate_scores(self, packets):  # type: ignore[no-untyped-def]
        return {
            int(packet["candidate_id"]): EvidenceScoreOutput(
                candidate_id=int(packet["candidate_id"]),
                score=self.scores.get(int(packet["candidate_id"]), 75),
                evidence_ids=[f"candidate:{packet['candidate_id']}"],
                reason="Candidate identity is confirmed by the supplied evidence.",
                musical_judgment="Model judgment: suitable for review.",
            )
            for packet in packets
        }

    def calibrate_scores(self, packets, scores):  # type: ignore[no-untyped-def]
        return scores


def test_component_scores_are_bounded_and_versioned() -> None:
    scorecard = score_candidate(
        _snapshot(),
        {
            "id": 1,
            "genre_distribution": {"house": 10.0, "techno": 2.0},
            "bpm_distribution": {},
        },
        AlignmentPolicyConfig(),
    )

    assert scorecard.schema_version == "candidate-alignment-scorecard-v2"
    assert scorecard.policy_version == "alignment-baseline-v1"
    assert 0 <= scorecard.exploitation_score <= 100
    assert scorecard.selector_fit.score == 70
    assert scorecard.collection_fit.score > 0
    assert "trusted_selector" in scorecard.lane_eligibility


def test_missing_evidence_increases_uncertainty_without_trust() -> None:
    scorecard = score_candidate(
        {
            "producers": [],
            "selectors": [],
            "circulation": {},
            "feedback": {},
            "genres": [],
        },
        None,
        AlignmentPolicyConfig(),
    )

    assert scorecard.uncertainty.score == 100
    assert scorecard.confidence == 0
    assert scorecard.selector_fit.score == 0
    assert scorecard.lane_eligibility == ["wildcard_exploration"]


def test_lane_counts_sum_for_every_queue_size() -> None:
    shares = effective_lane_shares(
        {
            "collection_aligned": 0.55,
            "trusted_selector": 0.25,
            "adjacent_exploration": 0.15,
            "wildcard_exploration": 0.05,
        },
        familiarity=50,
        selector_trust=50,
        minimum_exploration_share=0.10,
    )

    for capacity in range(1, 101):
        assert sum(allocate_lane_counts(capacity, shares).values()) == capacity
    assert allocate_lane_counts(50, shares) == {
        "trusted_selector": 12,
        "collection_aligned": 28,
        "adjacent_exploration": 8,
        "wildcard_exploration": 2,
    }


def test_taste_adjustment_preserves_exploration_floor() -> None:
    shares = effective_lane_shares(
        {
            "collection_aligned": 0.55,
            "trusted_selector": 0.25,
            "adjacent_exploration": 0.15,
            "wildcard_exploration": 0.05,
        },
        familiarity=100,
        selector_trust=50,
        minimum_exploration_share=0.10,
    )

    assert round(sum(shares.values()), 8) == 1
    assert shares["adjacent_exploration"] + shares["wildcard_exploration"] >= 0.10


def test_exploration_selection_is_reproducible() -> None:
    candidates = [_scored(index, ["wildcard_exploration"], score=0) for index in range(1, 11)]
    counts = {
        "trusted_selector": 0,
        "collection_aligned": 0,
        "adjacent_exploration": 0,
        "wildcard_exploration": 3,
    }
    seed = derive_exploration_seed("alignment-baseline-v1", 4, candidates)

    first = assign_lanes(candidates, counts, seed)
    second = assign_lanes(candidates, counts, seed)

    assert [item.candidate.candidate_id for item in first.selected] == [
        item.candidate.candidate_id for item in second.selected
    ]
    assert all(item.selection_probability == 0.3 for item in first.selected)


def test_reranker_is_deterministic_and_keeps_modifiers_within_lane() -> None:
    candidates = [
        _scored(1, ["collection_aligned"], 70),
        _scored(2, ["collection_aligned"], 69),
        _scored(3, ["wildcard_exploration"], 10),
    ]
    allocated = [
        AllocatedCandidate(candidates[0], "collection_aligned"),
        AllocatedCandidate(candidates[1], "collection_aligned"),
        AllocatedCandidate(candidates[2], "wildcard_exploration"),
    ]

    result = rerank_queue(
        allocated,
        {
            2: LLMModifierOutput(
                candidate_id=2,
                modifier=10,
                evidence_ids=[],
                reason="Grounded adjustment.",
            )
        },
        AlignmentPolicyConfig(),
    )

    assert [decision.candidate_id for decision in result.decisions] == [2, 3, 1]
    assert result.decisions[0].lane == "collection_aligned"
    assert result.decisions[1].lane == "wildcard_exploration"


def test_canonical_work_groups_named_versions() -> None:
    expected = canonical_work_key("Artist", "Track")
    assert canonical_work_key("Artist", "Track (Extended Mix)") == expected
    assert canonical_work_key("Artist", "Track [Club Remix]") == expected
    assert canonical_work_key("Artist", "Track - VIP") == expected
    assert canonical_work_key("Artist", "Track Bootleg") == expected
    assert canonical_work_key("Artist", "Track Original Mix") == expected


def test_collection_profile_is_stable_and_metadata_only() -> None:
    track = RekordboxTrack(
        artist="Profile Artist",
        title="Profile Track",
        canonical_artist="profile artist",
        canonical_title="profile track",
        canonical_key="profile artist:profile track",
        genre="House",
        bpm=124.5,
        key="8A",
        date_added="2026-01-01",
        play_count=10,
        rating=5,
    )
    generated_at = datetime(2026, 7, 26, tzinfo=UTC)

    first = build_collection_profile([track], generated_at=generated_at)
    second = build_collection_profile([track], generated_at=generated_at)

    assert first == second
    assert first["version"] == "collection-profile-v1"
    assert first["genre_distribution"]["house"] > 0
    assert first["bpm_distribution"]["124"] > 0
    assert first["key_distribution"]["8a"] > 0
    assert first["lifetime"]["track_count"] == 1
    assert first["recent"]["track_count"] == 1


def test_collection_fit_uses_rekordbox_producer_affinity() -> None:
    profile = build_collection_profile(
        [
            RekordboxTrack(
                artist="Profile Producer",
                title="Owned Track",
                canonical_artist="profile producer",
                canonical_title="owned track",
                canonical_key="profile producer:owned track",
                play_count=10,
                rating=4,
            )
        ],
        generated_at=datetime(2026, 7, 26, tzinfo=UTC),
    )
    snapshot = _snapshot()
    snapshot["genres"] = []
    snapshot["producers"] = [
        {
            "entity_id": 10,
            "name": "Profile Producer",
            "score": 5,
            "projection_version": "producer-v1",
            "preference": "default",
        }
    ]

    scorecard = score_candidate(snapshot, profile, AlignmentPolicyConfig())

    assert scorecard.collection_fit.score == 100
    assert any(
        evidence_id.endswith(":producer:profile producer")
        for evidence_id in scorecard.collection_fit.evidence_ids
    )


def test_manual_less_is_penalty_only_for_selector_fit() -> None:
    snapshot = _snapshot()
    snapshot["selectors"] = [
        {
            "entity_id": 20,
            "score": 95,
            "state": "trusted",
            "projection_version": "selector-v1",
            "preference": "less",
        }
    ]

    scorecard = score_candidate(snapshot, None, AlignmentPolicyConfig())

    assert scorecard.selector_fit.score == 0
    assert scorecard.penalty_breakdown["selector_less"] == 15
    assert "trusted_selector" not in scorecard.lane_eligibility


def test_evidence_pipeline_derives_cutoff_and_score_order(
    tmp_path,
) -> None:
    config = AppConfig()
    config.database.path = tmp_path / "evidence.sqlite"
    config.curation.policy = SCORER_POLICY_VERSION
    config.curation.recommendation_score_cutoff = 65
    db = Database(config.database.path)
    db.init()
    for index in range(3):
        db.candidates.upsert_discovery(
            Discovery(
                artist=f"Evidence Artist {index}",
                title=f"Evidence Track {index}",
                source="fixture",
                source_url=f"https://example.test/evidence-{index}",
            )
        )
    with db.connect() as conn:
        candidate_ids = [
            int(row["id"]) for row in conn.execute("SELECT id FROM candidate_tracks ORDER BY id")
        ]

    progress_messages: list[str] = []
    scores = dict(zip(candidate_ids, (65, 90, 64), strict=True))
    results = Pipeline(config).curate(
        curator=_EvidenceScorer(config.google_ai.model, scores),
        progress=lambda _current, _total, _outcome, message: progress_messages.append(message),
    )

    assert [result.decision.score for result in results] == [90, 65, 64]
    assert [result.decision.approved for result in results] == [True, True, False]
    assert [result.decision.rank for result in results] == [1, 2, 3]
    with db.connect() as conn:
        cohort = conn.execute(
            "SELECT policy_version, queue_capacity, shadow FROM curation_cohorts"
        ).fetchone()
        exposures = conn.execute(
            "SELECT selected, lane FROM recommendation_exposures ORDER BY candidate_id"
        ).fetchall()
        members = conn.execute(
            "SELECT lane, baseline_score, final_rank FROM curation_cohort_members"
        ).fetchall()
        attempt_policy = conn.execute("SELECT policy_version FROM curation_attempts").fetchone()[
            "policy_version"
        ]
    assert dict(cohort) == {
        "policy_version": SCORER_POLICY_VERSION,
        "queue_capacity": 50,
        "shadow": 0,
    }
    assert len(exposures) == 3
    assert sum(row["selected"] for row in exposures) == 2
    assert len(members) == 3
    assert all(row["lane"] is None for row in members)
    assert all(row["baseline_score"] is None for row in members)
    assert attempt_policy == SCORER_POLICY_VERSION
    assert all("score=" in message for message in progress_messages)


def test_modifier_validation_rejects_unknown_evidence_ids() -> None:
    candidates = [
        {
            "candidate_id": 1,
            "scorecard": {"evidence_registry": {"selector:1:v1": {}}},
        }
    ]
    output = BatchModifierOutput(
        results=[
            LLMModifierOutput(
                candidate_id=1,
                modifier=2,
                evidence_ids=["invented:genre"],
                reason="Unsupported claim.",
            )
        ]
    )

    import pytest

    with pytest.raises(ValueError, match="unknown evidence"):
        validate_modifier_output(output, candidates)


def test_context_preview_matches_persisted_live_request(tmp_path) -> None:
    config = AppConfig()
    config.database.path = tmp_path / "request-parity.sqlite"
    config.curation.policy = SCORER_POLICY_VERSION
    db = Database(config.database.path)
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Request Artist",
            title="Request Track",
            source="fixture",
            source_url="https://example.test/request",
        )
    )
    pipeline = Pipeline(config)
    preview = pipeline.evidence_request_preview()

    pipeline.curate(curator=_EvidenceScorer(config.google_ai.model))

    with db.connect() as conn:
        persisted = conn.execute(
            """
            SELECT cohort_id, request_json
            FROM curation_attempts
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()
    import json

    persisted_request = json.loads(persisted["request_json"])
    assert persisted_request["requests"] == [preview]
    assert pipeline.evidence_request_preview(cohort_id=persisted["cohort_id"]) == persisted_request


def test_displayed_review_links_outcome_and_review_evidence(tmp_path) -> None:
    config = AppConfig()
    config.database.path = tmp_path / "outcome.sqlite"
    config.curation.policy = SCORER_POLICY_VERSION
    db = Database(config.database.path)
    db.init()
    candidate_id = db.candidates.upsert_discovery(
        Discovery(
            artist="Outcome Artist",
            title="Outcome Track",
            source="fixture",
            source_url="https://example.test/outcome",
        )
    )
    Pipeline(config).curate(curator=_EvidenceScorer(config.google_ai.model))
    db.recommendations.mark_displayed([candidate_id])

    review = db.feedback.set_review(candidate_id, "positive")

    with db.connect() as conn:
        event = conn.execute(
            "SELECT evidence_snapshot_json FROM candidate_review_events WHERE id = ?",
            (review["event_id"],),
        ).fetchone()
        outcome = conn.execute(
            "SELECT outcome_type, source_key FROM recommendation_outcomes"
        ).fetchone()
    assert "candidate-evidence-packet-v1" in event["evidence_snapshot_json"]
    assert dict(outcome) == {
        "outcome_type": "positive",
        "source_key": f"review:{review['event_id']}",
    }


def test_replay_rejects_evidence_after_cohort_boundary(tmp_path) -> None:
    config = AppConfig()
    config.database.path = tmp_path / "future-evidence.sqlite"
    config.curation.policy = SCORER_POLICY_VERSION
    db = Database(config.database.path)
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Replay Artist",
            title="Replay Track",
            source="fixture",
            source_url="https://example.test/replay",
        )
    )
    Pipeline(config).curate(curator=_EvidenceScorer(config.google_ai.model))
    with db.connect() as conn:
        cohort_id = int(conn.execute("SELECT id FROM curation_cohorts").fetchone()["id"])
        exposure = conn.execute(
            """
            SELECT id, component_snapshot_json
            FROM recommendation_exposures
            WHERE cohort_id = ?
            LIMIT 1
            """,
            (cohort_id,),
        ).fetchone()
        import json

        snapshot = json.loads(exposure["component_snapshot_json"])
        snapshot["evidence_registry"]["feedback:future"] = {
            "occurred_at": "2999-01-01T00:00:00+00:00"
        }
        conn.execute(
            """
            UPDATE recommendation_exposures
            SET component_snapshot_json = ?
            WHERE id = ?
            """,
            (json.dumps(snapshot), exposure["id"]),
        )

    import pytest

    with pytest.raises(ValueError, match="timestamped after cohort"):
        db.recommendations.replay_comparison(cohort_id)


def test_modifier_request_is_canonical() -> None:
    candidates = [
        {
            "candidate_id": 1,
            "scorecard": {"evidence_registry": {}},
        }
    ]
    first = build_modifier_request(candidates, {"stable": True})
    second = build_modifier_request(candidates, {"stable": True})
    assert first == second


def test_modifier_validation_retries_once_with_unchanged_evidence() -> None:
    class FakeStructuredModifier:
        def __init__(self) -> None:
            self.requests: list[list[object]] = []

        def invoke(self, messages):  # type: ignore[no-untyped-def]
            self.requests.append(messages)
            if len(self.requests) == 1:
                return {"results": []}
            return {
                "results": [
                    {
                        "candidate_id": 1,
                        "modifier": 3,
                        "evidence_ids": ["source-set:30"],
                        "reason": "Independent source-set evidence supports a small lift.",
                        "tags": ["multi-source"],
                        "risk_flags": [],
                    }
                ]
            }

    curator = StructuredLLMCurator.__new__(StructuredLLMCurator)
    curator.structured_modifier = FakeStructuredModifier()
    curator.last_modifier_request = None
    curator.last_modifier_response = None
    candidates = [
        {
            "candidate_id": 1,
            "scorecard": {
                "evidence_registry": {
                    "source-set:30": {
                        "kind": "circulation",
                        "summary": "Independent source set.",
                    }
                }
            },
        }
    ]

    result = curator.evaluate_modifiers(candidates, {"stable": True})

    assert result[1].modifier == 3
    assert len(curator.structured_modifier.requests) == 2
    assert curator.structured_modifier.requests[0] == curator.structured_modifier.requests[1][:-1]


def test_diversity_relaxation_order_is_stable_when_pool_is_insufficient() -> None:
    candidates = [
        replace(
            _scored(index, ["collection_aligned"], 80 - index),
            primary_producers=("same-producer",),
        )
        for index in range(1, 5)
    ]
    allocated = [AllocatedCandidate(candidate, "collection_aligned") for candidate in candidates]

    result = rerank_queue(allocated, {}, AlignmentPolicyConfig())

    assert len(result.decisions) == 4
    assert result.relaxations[:3] == [
        "Relaxed source_set constraint at queue position 3.",
        "Relaxed selector constraint at queue position 3.",
        "Relaxed producer constraint at queue position 3.",
    ]


def test_evidence_shadow_does_not_write_live_evaluations(tmp_path) -> None:
    call_order: list[str] = []

    class LiveCurator:
        model_id = "fixture-model"

        def evaluate_batch(self, candidates):  # type: ignore[no-untyped-def]
            call_order.append("live")
            return {
                candidate.candidate_id: CurationDecision(
                    approved=True,
                    score=75,
                    reason="Live fixture",
                    tags=[],
                    risk_flags=[],
                    rank=index,
                )
                for index, candidate in enumerate(candidates, start=1)
            }

        def evaluate_scores(self, packets):  # type: ignore[no-untyped-def]
            call_order.append("shadow")
            return _EvidenceScorer(self.model_id).evaluate_scores(packets)

    config = AppConfig()
    config.database.path = tmp_path / "shadow.sqlite"
    config.curation.shadow_policy = SCORER_POLICY_VERSION
    db = Database(config.database.path)
    db.init()
    run_id = db.candidates.start_dig_run()
    for index in range(2):
        db.candidates.upsert_discovery(
            Discovery(
                artist=f"Shadow Artist {index}",
                title=f"Shadow Track {index}",
                source="fixture",
                source_url=f"https://example.test/shadow-{index}",
            ),
            run_id=run_id,
        )

    results = Pipeline(config).curate(run_id=run_id, curator=LiveCurator())

    assert len(results) == 2
    assert call_order == ["live", "shadow"]
    with db.connect() as conn:
        cohorts = conn.execute("SELECT id, shadow FROM curation_cohorts ORDER BY shadow").fetchall()
        evaluation_history = conn.execute("SELECT COUNT(*) FROM evaluation_history").fetchone()[0]
        shadow_exposures = conn.execute(
            """
            SELECT COUNT(*) FROM recommendation_exposures re
            JOIN curation_cohorts cc ON cc.id = re.cohort_id
            WHERE cc.shadow = 1
            """
        ).fetchone()[0]
        live_exposures = conn.execute(
            """
            SELECT COUNT(*) FROM recommendation_exposures re
            JOIN curation_cohorts cc ON cc.id = re.cohort_id
            WHERE cc.shadow = 0
            """
        ).fetchone()[0]
    comparison = db.recommendations.replay_comparison(cohorts[0]["id"])
    activation = db.recommendations.shadow_activation_assertions()
    assert [row["shadow"] for row in cohorts] == [0, 1]
    assert evaluation_history == 2
    assert shadow_exposures == 2
    assert live_exposures == 2
    assert comparison is not None
    assert {(cohort["policy_version"], cohort["shadow"]) for cohort in comparison["cohorts"]} == {
        ("cohort_ranker_v1", False),
        (SCORER_POLICY_VERSION, True),
    }
    shadow_metrics = next(cohort for cohort in comparison["cohorts"] if cohort["shadow"])
    assert shadow_metrics["reviewed_candidates"] == 0
    assert shadow_metrics["unreviewed_candidates"] == 2
    assert activation["technical_gates_pass"] is True
    assert activation["coverage_gate_pass"] is False
    assert activation["review_gate_pass"] is False
    assert activation["activation_ready"] is False


def test_alignment_provider_failure_does_not_publish_baseline_scores(tmp_path) -> None:
    import pytest

    class FailingModifier:
        model_id = "failing-modifier"

        def evaluate_modifiers(self, candidates, context):  # type: ignore[no-untyped-def]
            raise RuntimeError("modifier provider unavailable")

    config = AppConfig()
    config.database.path = tmp_path / "alignment-provider-failure.sqlite"
    db = Database(config.database.path)
    db.init()
    db.candidates.upsert_discovery(
        Discovery(
            artist="Alignment Failure Artist",
            title="Alignment Failure Track",
            source="fixture",
            source_url="https://example.test/alignment-provider-failure",
        )
    )

    with pytest.raises(CurationProviderFailure, match="queue was preserved"):
        Pipeline(config)._curate_alignment(  # noqa: SLF001
            dry_run=False,
            limit=None,
            run_id=None,
            recurate_rejected=False,
            curator=FailingModifier(),
            progress=None,
            shadow=False,
        )

    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM evaluation_history").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM recommendation_exposures").fetchone()[0] == 0
        assert conn.execute("SELECT status FROM curation_cohorts").fetchone()["status"] == "failed"
        assert (
            conn.execute("SELECT status FROM curation_attempts").fetchone()["status"]
            == "provider_failed"
        )
