from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class LibraryTrack(BaseModel):
    model_config = ConfigDict(frozen=True)

    artist: str
    title: str
    canonical_artist: str
    canonical_title: str
    canonical_key: str
    path: str
    album_artist: str | None = None
    year: str | None = None
    genre: str | None = None
    mtime: float | None = None
    size: int | None = None


class RekordboxTrack(BaseModel):
    model_config = ConfigDict(frozen=True)

    artist: str
    title: str
    canonical_artist: str
    canonical_title: str
    canonical_key: str
    track_id: str | None = None
    genre: str | None = None
    year: int | None = None
    bpm: float | None = None
    date_added: str | None = None
    play_count: int = 0
    rating: int = 0
    key: str | None = None
    comments: str | None = None
    location: str | None = None


class Discovery(BaseModel):
    model_config = ConfigDict(frozen=True)

    artist: str
    title: str
    source: str
    source_url: str
    context: dict[str, Any] = Field(default_factory=dict)
    media_references: dict[str, str] = Field(default_factory=dict)
    release_date: str | None = None
    bpm: float | None = Field(default=None, gt=0)
    key: str | None = None
    discovered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    parser_method: str = "discovery-input"
    parser_version: str = "1"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    verification_status: Literal["unverified", "parsed", "verified", "rejected"] = "parsed"


class CandidatePayload(BaseModel):
    model_config = ConfigDict(frozen=True)

    candidate_id: int
    artist: str
    title: str
    discovery_count: int = 0
    set_count: int = 0
    selectors: list[str] = Field(default_factory=list)
    tracklist_titles: list[str] = Field(default_factory=list)
    genres: list[str] = Field(default_factory=list)
    matched_remixers: list[dict[str, Any]] = Field(default_factory=list)
    recent_contexts: list[dict[str, Any]] = Field(default_factory=list)
    artist_priority_score: float = 0.0

    # Feedback data
    track_net_feedback: int = 0
    producer_net_feedback: int = 0
    selector_net_feedback: int = 0
    scorecard: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_db_row(
        cls,
        row: dict[str, Any],
        signal: dict[str, Any],
        artist_priority: float,
        feedback: dict[str, int] | None = None,
    ) -> CandidatePayload:
        feedback = feedback or {}
        return cls(
            candidate_id=row["id"],
            artist=row["artist"],
            title=row["title"],
            set_count=int(signal["set_count"]),
            selectors=signal["selectors"],
            tracklist_titles=signal["tracklist_titles"],
            matched_remixers=signal["matched_remixers"],
            artist_priority_score=artist_priority,
            track_net_feedback=feedback.get("track", 0),
            producer_net_feedback=feedback.get("producer", 0),
            selector_net_feedback=feedback.get("selector", 0),
            discovery_count=row["discovery_count"],
            genres=signal["genres"],
            recent_contexts=signal.get("recent_contexts", []),
        )


class EvidenceAvailability(BaseModel):
    status: Literal["present", "missing"]
    reason: str | None = None


class CandidateEligibility(BaseModel):
    eligible: bool
    owned: bool
    blocked: bool
    filtered_before_llm: bool = True


class CandidateRoleEvidence(BaseModel):
    entity_id: int
    name: str
    state: str | None = None
    score: float | None = None
    planning_score: float | None = None
    preference_points: float = 0.0
    projection_version: str | None = None
    preference: str = "default"
    availability: EvidenceAvailability
    candidate_credit_roles: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)


class CandidateCirculation(BaseModel):
    version: str
    band_version: str
    band: Literal["emerging", "supported", "current", "saturated"]
    distinct_sets: int
    distinct_selectors: int
    verified_selectors: int
    distinct_source_families: int
    source_family_concentration: float
    first_seen_at: str | None
    last_seen_at: str | None
    time_weighted_sets: float
    half_life_days: int
    availability: EvidenceAvailability


class CandidateExposure(BaseModel):
    version: str
    value: int
    posture: Literal["permissive", "open", "balanced", "selective", "strict"]
    instruction: str
    circulation_band: Literal["emerging", "supported", "current", "saturated"]


class CandidateProvenance(BaseModel):
    source_families: list[str] = Field(default_factory=list)
    source_sets: list[dict[str, Any]] = Field(default_factory=list)
    parser_versions: list[str] = Field(default_factory=list)
    verification_statuses: list[str] = Field(default_factory=list)
    availability: EvidenceAvailability


class CandidateScorecard(BaseModel):
    schema_version: Literal["candidate-scorecard-v1"] = "candidate-scorecard-v1"
    policy_version: str
    eligibility: CandidateEligibility
    producer_evidence_availability: EvidenceAvailability
    producers: list[CandidateRoleEvidence]
    producer_affinity: dict[str, Any]
    selector_evidence_availability: EvidenceAvailability
    selectors: list[CandidateRoleEvidence]
    circulation: CandidateCirculation
    exposure: CandidateExposure
    feedback: dict[str, int]
    provenance: CandidateProvenance
    preferences: dict[str, Any]
    taste_profile: dict[str, int]


type RecommendationLane = Literal[
    "collection_aligned",
    "trusted_selector",
    "adjacent_exploration",
    "wildcard_exploration",
]


class AlignmentComponent(BaseModel):
    """One independently inspectable alignment-policy component."""

    score: float = Field(ge=0.0, le=100.0)
    availability: EvidenceAvailability
    evidence_ids: list[str] = Field(default_factory=list)
    explanation: str


class CandidateAlignmentScorecardV2(BaseModel):
    """Complete deterministic feature and score snapshot for alignment v2."""

    schema_version: Literal["candidate-alignment-scorecard-v2"] = "candidate-alignment-scorecard-v2"
    policy_version: Literal["alignment-baseline-v1"] = "alignment-baseline-v1"
    collection_fit: AlignmentComponent
    selector_fit: AlignmentComponent
    circulation_quality: AlignmentComponent
    feedback_fit: AlignmentComponent
    uncertainty: AlignmentComponent
    penalties: AlignmentComponent
    penalty_breakdown: dict[str, float] = Field(default_factory=dict)
    exploitation_score: float = Field(ge=0.0, le=100.0)
    confidence: float = Field(ge=0.0, le=100.0)
    lane_eligibility: list[RecommendationLane] = Field(default_factory=list)
    evidence_registry: dict[str, Any] = Field(default_factory=dict)
    metadata_similarity: float | None = Field(default=None, ge=0.0, le=100.0)


class LLMModifierOutput(BaseModel):
    candidate_id: int
    modifier: int = Field(ge=-10, le=10)
    evidence_ids: list[str] = Field(default_factory=list)
    reason: str
    tags: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)


class RecommendationDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    candidate_id: int
    policy_version: Literal["alignment_v2"] = "alignment_v2"
    lane: RecommendationLane
    baseline_score: float = Field(ge=0.0, le=100.0)
    modifier: int = Field(ge=-10, le=10)
    final_score: float = Field(ge=0.0, le=100.0)
    final_rank: int = Field(ge=1)
    confidence: float = Field(ge=0.0, le=100.0)
    selection_probability: float = Field(ge=0.0, le=1.0)
    diversity_adjustments: list[str] = Field(default_factory=list)
    relaxations: list[str] = Field(default_factory=list)
    deterministic_explanation: str
    llm_explanation: str = ""
    evidence_ids: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)


class CurationDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    approved: bool
    score: int
    reason: str
    tags: list[str]
    risk_flags: list[str]
    scorecard: dict[str, Any] = Field(default_factory=dict)
    prompt_version: str | None = None
    model_id: str | None = None
    rank: int | None = Field(default=None, ge=1)
    ordering_rationale: str = ""
    material_deviations: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    musical_judgment: str = ""
    fallback: bool = False


class CurationResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    candidate_id: int
    artist: str
    title: str
    discovery_count: int
    decision: CurationDecision
