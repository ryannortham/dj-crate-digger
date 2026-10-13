from __future__ import annotations

import hashlib
import json
import math
import random
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from crate_digger.config import AlignmentPolicyConfig
from crate_digger.models import (
    AlignmentComponent,
    CandidateAlignmentScorecardV2,
    EvidenceAvailability,
    LLMModifierOutput,
    RecommendationDecision,
    RecommendationLane,
    RekordboxTrack,
)
from crate_digger.normalise import clean_token, normalise_artist
from crate_digger.rekordbox import canonical_rekordbox_artist, split_rekordbox_artists

LANE_ORDER: tuple[RecommendationLane, ...] = (
    "trusted_selector",
    "collection_aligned",
    "adjacent_exploration",
    "wildcard_exploration",
)
EXPLORATION_LANES = {"adjacent_exploration", "wildcard_exploration"}
BRACKETED_VERSION_SUFFIX_RE = re.compile(
    r"\s*[\[(][^\])]*(?:mix|remix|edit|vip|bootleg|version|dub|rework|flip|refix)"
    r"[^\])]*[\])]\s*$",
    re.IGNORECASE,
)
DASHED_VERSION_SUFFIX_RE = re.compile(
    r"\s*[-–—]\s*[^\n]*(?:mix|remix|edit|vip|bootleg|version|dub|rework|flip|refix)"
    r"[^\n]*$",
    re.IGNORECASE,
)
BARE_VERSION_SUFFIX_RE = re.compile(
    r"\s+(?:(?:original|extended|club|radio|festival|album)\s+)?"
    r"(?:mix|remix|edit|vip|bootleg|version|dub|rework|flip|refix)\s*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ScoredCandidate:
    candidate_id: int
    artist: str
    title: str
    scorecard: CandidateAlignmentScorecardV2
    primary_producers: tuple[str, ...] = ()
    selectors: tuple[str, ...] = ()
    source_sets: tuple[str, ...] = ()
    canonical_work_key: str = ""


@dataclass
class AllocatedCandidate:
    candidate: ScoredCandidate
    lane: RecommendationLane
    selection_probability: float = 1.0
    pre_diversity_rank: int = 0
    adjustments: list[str] = field(default_factory=list)
    relaxations: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class LaneAllocation:
    selected: list[AllocatedCandidate]
    seed: int
    shortages: list[dict[str, Any]]


@dataclass(frozen=True)
class RecommendationQueue:
    decisions: list[RecommendationDecision]
    relaxations: list[str]


def clamp(value: float, lower: float = 0.0, upper: float = 100.0) -> float:
    return min(upper, max(lower, value))


def build_collection_profile(
    tracks: list[RekordboxTrack],
    *,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Build a canonical metadata-only Rekordbox taste profile."""
    now = generated_at or datetime.now(UTC)
    genre_weights: defaultdict[str, float] = defaultdict(float)
    bpm_weights: defaultdict[str, float] = defaultdict(float)
    key_weights: defaultdict[str, float] = defaultdict(float)
    producer_weights: defaultdict[str, float] = defaultdict(float)
    recent_genre_weights: defaultdict[str, float] = defaultdict(float)
    recent_bpm_weights: defaultdict[str, float] = defaultdict(float)
    recent_key_weights: defaultdict[str, float] = defaultdict(float)
    recent_producer_weights: defaultdict[str, float] = defaultdict(float)
    weighted_tracks: list[tuple[float, RekordboxTrack]] = []
    recent_track_count = 0

    for track in tracks:
        added_at = _parse_datetime(track.date_added)
        is_recent = added_at is not None and max(0, (now - added_at).days) <= 365
        if is_recent:
            recent_track_count += 1
        recency_multiplier = (
            1.0 if added_at is None else 1.0 + math.exp(-max(0, (now - added_at).days) / 365)
        )
        weight = (
            1.0 + min(track.play_count, 20) / 20 + max(0, track.rating) / 5
        ) * recency_multiplier
        weighted_tracks.append((weight, track))
        if track.genre and track.genre.strip():
            genre = track.genre.strip().casefold()
            genre_weights[genre] += weight
            if is_recent:
                recent_genre_weights[genre] += weight
        if track.bpm is not None and track.bpm > 0:
            bpm_bin = str(int(track.bpm // 2 * 2))
            bpm_weights[bpm_bin] += weight
            if is_recent:
                recent_bpm_weights[bpm_bin] += weight
        if track.key and track.key.strip():
            musical_key = track.key.strip().casefold()
            key_weights[musical_key] += weight
            if is_recent:
                recent_key_weights[musical_key] += weight
        for artist in split_rekordbox_artists(track.artist):
            canonical = canonical_rekordbox_artist(artist)
            if canonical:
                producer_weights[canonical] += weight
                if is_recent:
                    recent_producer_weights[canonical] += weight

    representatives = [
        {
            "artist": track.artist,
            "title": track.title,
            "genre": track.genre,
            "bpm": track.bpm,
            "key": track.key,
            "weight": round(weight, 6),
        }
        for weight, track in sorted(
            weighted_tracks,
            key=lambda item: (-item[0], item[1].canonical_key),
        )[:25]
    ]
    lifetime = {
        "genre_distribution": {
            key: round(value, 6) for key, value in sorted(genre_weights.items())
        },
        "bpm_distribution": {
            key: round(value, 6)
            for key, value in sorted(bpm_weights.items(), key=lambda item: int(item[0]))
        },
        "key_distribution": {key: round(value, 6) for key, value in sorted(key_weights.items())},
        "producer_affinity": {
            key: round(value, 6) for key, value in sorted(producer_weights.items())
        },
    }
    recent = {
        "track_count": recent_track_count,
        "genre_distribution": {
            key: round(value, 6) for key, value in sorted(recent_genre_weights.items())
        },
        "bpm_distribution": {
            key: round(value, 6)
            for key, value in sorted(recent_bpm_weights.items(), key=lambda item: int(item[0]))
        },
        "key_distribution": {
            key: round(value, 6) for key, value in sorted(recent_key_weights.items())
        },
        "producer_affinity": {
            key: round(value, 6) for key, value in sorted(recent_producer_weights.items())
        },
    }
    profile = {
        "version": "collection-profile-v1",
        "generated_at": now.isoformat(),
        "track_count": len(tracks),
        "recent_track_count": recent_track_count,
        **lifetime,
        "lifetime": {"track_count": len(tracks), **lifetime},
        "recent": recent,
        "representative_tracks": representatives,
    }
    profile["profile_hash"] = hashlib.sha256(
        json.dumps(profile, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return profile


def canonical_work_key(artist: str, title: str) -> str:
    """Group named versions of the same work without changing the track canonical key."""
    base = title.strip()
    previous = None
    while previous != base:
        previous = base
        base = BRACKETED_VERSION_SUFFIX_RE.sub("", base)
        base = DASHED_VERSION_SUFFIX_RE.sub("", base).strip(" -–—()[]")
        base = BARE_VERSION_SUFFIX_RE.sub("", base).strip(" -–—()[]")
    return f"{normalise_artist(artist)}:{clean_token(base)}"


def effective_lane_shares(
    base_shares: dict[RecommendationLane, float],
    familiarity: int,
    selector_trust: int,
    minimum_exploration_share: float,
) -> dict[RecommendationLane, float]:
    shares = dict(base_shares)
    familiarity_shift = (clamp(float(familiarity), 0, 100) - 50.0) / 500.0
    selector_shift = (clamp(float(selector_trust), 0, 100) - 50.0) / 500.0

    shares["collection_aligned"] += familiarity_shift - selector_shift
    shares["adjacent_exploration"] -= familiarity_shift
    shares["trusted_selector"] += selector_shift

    exploration = shares["adjacent_exploration"] + shares["wildcard_exploration"]
    if exploration < minimum_exploration_share:
        deficit = minimum_exploration_share - exploration
        transfer = min(deficit, shares["collection_aligned"])
        shares["collection_aligned"] -= transfer
        shares["adjacent_exploration"] += transfer

    for lane in LANE_ORDER:
        shares[lane] = max(0.0, shares[lane])
    total = sum(shares.values())
    return {lane: shares[lane] / total for lane in LANE_ORDER}


def allocate_lane_counts(
    capacity: int,
    effective_shares: dict[RecommendationLane, float],
) -> dict[RecommendationLane, int]:
    """Use largest-remainder rounding with stable lane-name tie-breaking."""
    if capacity < 1:
        raise ValueError("capacity must be positive")
    raw = {lane: capacity * effective_shares.get(lane, 0.0) for lane in LANE_ORDER}
    counts = {lane: math.floor(value) for lane, value in raw.items()}
    remaining = capacity - sum(counts.values())
    remainders = sorted(
        LANE_ORDER,
        key=lambda lane: (-(raw[lane] - counts[lane]), lane),
    )
    for lane in remainders[:remaining]:
        counts[lane] += 1
    return counts


def derive_exploration_seed(
    policy_version: str,
    run_id: int | None,
    candidates: list[ScoredCandidate],
) -> int:
    payload = {
        "policy_version": policy_version,
        "run_id": run_id,
        "candidates": [
            {
                "candidate_id": candidate.candidate_id,
                "scorecard_hash": hashlib.sha256(
                    candidate.scorecard.model_dump_json().encode("utf-8")
                ).hexdigest(),
            }
            for candidate in sorted(candidates, key=lambda item: item.candidate_id)
        ],
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return int(digest[:16], 16) & ((1 << 63) - 1)


def _availability(present: bool, missing_reason: str) -> EvidenceAvailability:
    return EvidenceAvailability(
        status="present" if present else "missing",
        reason=None if present else missing_reason,
    )


def _register(
    registry: dict[str, Any],
    evidence_id: str,
    value: Any,
) -> str:
    registry[evidence_id] = value
    return evidence_id


def _parse_datetime(value: object) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed


def _metadata_similarity(
    snapshot: dict[str, Any],
    collection_profile: dict[str, Any] | None,
    registry: dict[str, Any],
) -> tuple[float | None, list[str]]:
    if not collection_profile:
        return None, []
    genres = [
        str(value).strip().casefold() for value in snapshot.get("genres", []) if str(value).strip()
    ]
    bpm = snapshot.get("bpm")
    scores: list[tuple[float, float]] = []
    evidence_ids: list[str] = []

    genre_distribution = collection_profile.get("genre_distribution", {})
    max_genre = max((float(value) for value in genre_distribution.values()), default=0.0)
    if genres and max_genre > 0:
        genre_score = max(
            float(genre_distribution.get(genre, 0.0)) / max_genre * 100.0 for genre in genres
        )
        scores.append((genre_score, 0.60))
        profile_id = collection_profile.get("id", collection_profile.get("profile_hash", "v1"))
        for genre in genres:
            evidence_ids.append(
                _register(
                    registry,
                    f"collection-profile:{profile_id}:genre:{genre}",
                    {"genre": genre, "weighted_density": genre_distribution.get(genre, 0.0)},
                )
            )

    bpm_distribution = collection_profile.get("bpm_distribution", {})
    if bpm is not None and bpm_distribution:
        bpm_bin = str(int(float(bpm) // 2 * 2))
        max_bpm = max((float(value) for value in bpm_distribution.values()), default=0.0)
        if max_bpm > 0:
            bpm_score = float(bpm_distribution.get(bpm_bin, 0.0)) / max_bpm * 100.0
            scores.append((bpm_score, 0.40))
            profile_id = collection_profile.get("id", collection_profile.get("profile_hash", "v1"))
            evidence_ids.append(
                _register(
                    registry,
                    f"collection-profile:{profile_id}:bpm:{bpm_bin}",
                    {"bpm_bin": bpm_bin, "weighted_density": bpm_distribution.get(bpm_bin, 0.0)},
                )
            )

    if not scores:
        return None, []
    weight = sum(item[1] for item in scores)
    return round(sum(score * share for score, share in scores) / weight, 2), evidence_ids


def score_candidate(
    snapshot: dict[str, Any],
    collection_profile: dict[str, Any] | None,
    policy: AlignmentPolicyConfig,
) -> CandidateAlignmentScorecardV2:
    registry: dict[str, Any] = {}
    producers = list(snapshot.get("producers", []))
    producer_distribution = (
        collection_profile.get("producer_affinity", {}) if collection_profile else {}
    )
    max_producer_weight = max(
        (float(value) for value in producer_distribution.values()),
        default=0.0,
    )
    producer_names = [
        canonical_rekordbox_artist(str(row.get("name", "")))
        for row in producers
        if str(row.get("name", "")).strip()
    ]
    producer_available = bool(producer_names and max_producer_weight > 0)
    producer_score = (
        max(
            float(producer_distribution.get(name, 0.0)) / max_producer_weight * 100.0
            for name in producer_names
        )
        if producer_available
        else 0.0
    )
    profile_id = (
        collection_profile.get("id", collection_profile.get("profile_hash", "v1"))
        if collection_profile
        else "unavailable"
    )
    producer_ids = [
        _register(
            registry,
            f"collection-profile:{profile_id}:producer:{name}",
            {
                "producer": name,
                "weighted_density": producer_distribution.get(name, 0.0),
            },
        )
        for name in producer_names
        if producer_available
    ]
    for row in producers:
        if row.get("entity_id") is not None:
            _register(
                registry,
                f"producer:{row.get('entity_id')}:{row.get('projection_version') or 'unavailable'}",
                row,
            )

    metadata_score, metadata_ids = _metadata_similarity(snapshot, collection_profile, registry)
    collection_parts: list[tuple[float, float]] = []
    if producer_available:
        collection_parts.append((producer_score, 0.70))
    if metadata_score is not None:
        collection_parts.append((metadata_score, 0.30))
    collection_weight = sum(weight for _, weight in collection_parts)
    collection_score = (
        sum(score * weight for score, weight in collection_parts) / collection_weight
        if collection_weight
        else 0.0
    )

    selectors = list(snapshot.get("selectors", []))
    selector_score = 0.0
    selector_available = False
    trusted_selector = False
    adjacent_selector = False
    selector_ids: list[str] = []
    for row in selectors:
        evidence_id = _register(
            registry,
            f"selector:{row.get('entity_id')}:{row.get('projection_version') or 'unavailable'}",
            row,
        )
        selector_ids.append(evidence_id)
        preference = row.get("preference", "default")
        state = row.get("state")
        if preference == "favorite":
            selector_score = max(selector_score, 100.0)
            selector_available = True
            trusted_selector = True
        elif (
            preference != "less" and state in {"trusted", "proven"} and row.get("score") is not None
        ):
            selector_score = max(selector_score, float(row["score"]))
            selector_available = True
            trusted_selector = True
        elif preference != "less" and state == "promising" and row.get("score") is not None:
            selector_score = max(selector_score, float(row["score"]))
            selector_available = True
            adjacent_selector = True
        if preference == "more":
            adjacent_selector = True

    circulation = dict(snapshot.get("circulation", {}))
    distinct_sets = int(circulation.get("distinct_sets", 0))
    distinct_selectors = int(circulation.get("distinct_selectors", 0))
    distinct_families = int(
        circulation.get(
            "distinct_source_families",
            len(circulation.get("source_families", [])),
        )
    )
    concentration = clamp(float(circulation.get("source_family_concentration", 1.0)), 0.0, 1.0)
    last_seen = _parse_datetime(circulation.get("last_seen_at"))
    days_since = max(0, (datetime.now(UTC) - last_seen).days) if last_seen else None
    recency = math.exp(-days_since / 120) if days_since is not None else 0.0
    circulation_score = clamp(
        40 * min(distinct_sets, 4) / 4
        + 25 * min(distinct_selectors, 3) / 3
        + 20 * (1 - concentration)
        + 15 * recency
    )
    circulation_ids = []
    source_sets = circulation.get("source_sets") or snapshot.get("provenance", {}).get(
        "source_sets", []
    )
    for source_set in source_sets:
        source_id = source_set.get("id") or source_set.get("source_set_id") or source_set.get("url")
        circulation_ids.append(_register(registry, f"source-set:{source_id}", source_set))

    feedback = dict(snapshot.get("feedback", {}))
    feedback_available = bool(snapshot.get("has_feedback")) or any(
        int(feedback.get(key, 0)) != 0 for key in ("track", "producer", "selector")
    )
    feedback_signal = (
        3 * int(feedback.get("track", 0))
        + int(feedback.get("producer", 0))
        + int(feedback.get("selector", 0))
    )
    feedback_score = clamp(50 + 10 * feedback_signal) if feedback_available else 0.0
    feedback_ids = [
        _register(registry, str(item["evidence_id"]), item)
        for item in snapshot.get("feedback_evidence", [])
        if item.get("evidence_id")
    ]

    producer_less = any(row.get("preference") == "less" for row in producers)
    selector_less = any(row.get("preference") == "less" for row in selectors)
    recent_display_count = min(4, int(snapshot.get("recent_display_count", 0)))
    posture_penalty = float(snapshot.get("exposure", {}).get("saturation_penalty", 0.0))
    band_severity = {
        "emerging": 0.0,
        "supported": 0.25,
        "current": 0.50,
        "saturated": 1.0,
    }.get(str(circulation.get("band", "emerging")), 0.0)
    penalty_breakdown = {
        "producer_less": 20.0 if producer_less else 0.0,
        "selector_less": 15.0 if selector_less else 0.0,
        "recent_exposure": float(recent_display_count * 5),
        "saturation": round(20.0 * posture_penalty * band_severity, 2),
    }
    penalty_score = min(40.0, sum(penalty_breakdown.values()))

    metadata_available = metadata_score is not None
    circulation_available = distinct_sets >= 2 or distinct_families >= 2
    unavailable = sum(
        not available
        for available in (
            producer_available,
            metadata_available,
            selector_available,
            circulation_available,
            feedback_available,
        )
    )
    uncertainty_score = float(unavailable * 20)
    weights = policy.weights
    exploitation_score = clamp(
        weights.collection_fit * collection_score
        + weights.selector_fit * selector_score
        + weights.circulation_quality * circulation_score
        + weights.feedback_fit * feedback_score
        - penalty_score
    )

    unfamiliar_producer = not producer_available or producer_score <= 0
    adjacent = unfamiliar_producer and (
        adjacent_selector
        or (metadata_score is not None and metadata_score >= 25)
        or distinct_sets >= 2
        or distinct_families >= 2
    )
    eligibility: list[RecommendationLane] = []
    if trusted_selector:
        eligibility.append("trusted_selector")
    if collection_score > 0:
        eligibility.append("collection_aligned")
    if adjacent:
        eligibility.append("adjacent_exploration")
    if not eligibility or (collection_score == 0 and not trusted_selector and not adjacent):
        eligibility.append("wildcard_exploration")

    return CandidateAlignmentScorecardV2(
        collection_fit=AlignmentComponent(
            score=round(collection_score, 2),
            availability=_availability(
                bool(collection_parts), "No collection producer or metadata evidence."
            ),
            evidence_ids=producer_ids + metadata_ids,
            explanation="Weighted producer affinity and supplied metadata similarity.",
        ),
        selector_fit=AlignmentComponent(
            score=round(selector_score, 2),
            availability=_availability(selector_available, "No trusted selector evidence."),
            evidence_ids=selector_ids,
            explanation="Best relevant selector; selector counts are never additive.",
        ),
        circulation_quality=AlignmentComponent(
            score=round(circulation_score, 2),
            availability=_availability(
                bool(distinct_sets), "No normalized source-set circulation evidence."
            ),
            evidence_ids=circulation_ids,
            explanation="Independent sets, selectors, source diversity, and recency.",
        ),
        feedback_fit=AlignmentComponent(
            score=round(feedback_score, 2),
            availability=_availability(
                feedback_available, "No attributable review or adoption outcome."
            ),
            evidence_ids=feedback_ids,
            explanation="Direct outcomes are weighted above related producer or selector outcomes.",
        ),
        uncertainty=AlignmentComponent(
            score=uncertainty_score,
            availability=EvidenceAvailability(status="present"),
            explanation=f"{unavailable} of 5 evidence dimensions are unavailable.",
        ),
        penalties=AlignmentComponent(
            score=round(penalty_score, 2),
            availability=EvidenceAvailability(status="present"),
            explanation="Explicit less preferences, recent displays, and saturation.",
        ),
        penalty_breakdown=penalty_breakdown,
        exploitation_score=round(exploitation_score, 2),
        confidence=100.0 - uncertainty_score,
        lane_eligibility=eligibility,
        evidence_registry=registry,
        metadata_similarity=metadata_score,
    )


def _rank_for_lane(
    candidates: list[ScoredCandidate],
    lane: RecommendationLane,
    rng: random.Random,
) -> list[ScoredCandidate]:
    ranked = sorted(
        candidates,
        key=lambda item: (-item.scorecard.exploitation_score, item.candidate_id),
    )
    if lane == "wildcard_exploration":
        rng.shuffle(ranked)
    return ranked


def assign_lanes(
    scored_candidates: list[ScoredCandidate],
    counts: dict[RecommendationLane, int],
    seed: int,
) -> LaneAllocation:
    rng = random.Random(seed)
    selected_ids: set[int] = set()
    selected: list[AllocatedCandidate] = []
    shortages: list[dict[str, Any]] = []
    pools: dict[RecommendationLane, list[ScoredCandidate]] = {
        lane: _rank_for_lane(
            [
                candidate
                for candidate in scored_candidates
                if lane in candidate.scorecard.lane_eligibility
            ],
            lane,
            rng,
        )
        for lane in LANE_ORDER
    }

    def fill(
        target: RecommendationLane,
        sources: tuple[RecommendationLane, ...],
        reason: str | None = None,
    ) -> None:
        needed = counts[target] - sum(item.lane == target for item in selected)
        if needed <= 0:
            return
        for source in sources:
            available = [item for item in pools[source] if item.candidate_id not in selected_ids]
            pool_size = len(available)
            probability = (
                min(1.0, needed / pool_size)
                if source == "wildcard_exploration" and pool_size
                else 1.0
            )
            for candidate in available[:needed]:
                allocated = AllocatedCandidate(
                    candidate=candidate,
                    lane=target,
                    selection_probability=probability,
                    pre_diversity_rank=len(selected) + 1,
                )
                if reason and source != target:
                    allocated.adjustments.append(f"{source} backfilled {target}: {reason}")
                selected.append(allocated)
                selected_ids.add(candidate.candidate_id)
                needed -= 1
                if needed == 0:
                    return

    for lane in LANE_ORDER:
        fill(lane, (lane,))

    same_objective: dict[RecommendationLane, tuple[RecommendationLane, ...]] = {
        "trusted_selector": ("collection_aligned",),
        "collection_aligned": ("trusted_selector",),
        "adjacent_exploration": ("wildcard_exploration",),
        "wildcard_exploration": ("adjacent_exploration",),
    }
    for lane in LANE_ORDER:
        fill(lane, same_objective[lane], "same-objective pool shortage")
        after = sum(item.lane == lane for item in selected)
        if after < counts[lane]:
            shortages.append(
                {
                    "lane": lane,
                    "requested": counts[lane],
                    "filled": after,
                    "reason": "same-objective pools exhausted",
                }
            )

    target_total = min(sum(counts.values()), len(scored_candidates))
    if len(selected) < target_total:
        remaining = sorted(
            (
                candidate
                for candidate in scored_candidates
                if candidate.candidate_id not in selected_ids
            ),
            key=lambda item: (-item.scorecard.exploitation_score, item.candidate_id),
        )
        for target in LANE_ORDER:
            missing = counts[target] - sum(item.lane == target for item in selected)
            for candidate in remaining[: max(0, missing)]:
                source_lane = (
                    candidate.scorecard.lane_eligibility[0]
                    if candidate.scorecard.lane_eligibility
                    else "wildcard_exploration"
                )
                allocated = AllocatedCandidate(
                    candidate=candidate,
                    lane=target,
                    pre_diversity_rank=len(selected) + 1,
                    adjustments=[
                        f"{source_lane} backfilled {target}: all same-objective "
                        "pools were exhausted and the queue would otherwise be incomplete."
                    ],
                )
                selected.append(allocated)
                selected_ids.add(candidate.candidate_id)
            remaining = [
                candidate for candidate in remaining if candidate.candidate_id not in selected_ids
            ]

    return LaneAllocation(selected=selected, seed=seed, shortages=shortages)


def _lane_schedule(selected: list[AllocatedCandidate]) -> list[RecommendationLane]:
    counts = Counter(item.lane for item in selected)
    total = len(selected)
    assigned: Counter[RecommendationLane] = Counter()
    schedule: list[RecommendationLane] = []
    for position in range(total):
        available = [lane for lane in LANE_ORDER if assigned[lane] < counts[lane]]
        lane = max(
            available,
            key=lambda item: (
                (position + 1) * counts[item] / total - assigned[item],
                -LANE_ORDER.index(item),
            ),
        )
        schedule.append(lane)
        assigned[lane] += 1
    return schedule


def _violations(
    candidate: ScoredCandidate,
    producer_counts: Counter[str],
    selector_counts: Counter[str],
    source_counts: Counter[str],
    work_counts: Counter[str],
    policy: AlignmentPolicyConfig,
    active: set[str],
) -> list[str]:
    violations = []
    if "source_set" in active and any(
        source_counts[value] >= policy.max_source_set for value in candidate.source_sets
    ):
        violations.append("source_set")
    if "selector" in active and any(
        selector_counts[value] >= policy.max_selector for value in candidate.selectors
    ):
        violations.append("selector")
    if "producer" in active and any(
        producer_counts[value] >= policy.max_primary_producer
        for value in candidate.primary_producers
    ):
        violations.append("producer")
    if (
        "canonical_work" in active
        and candidate.canonical_work_key
        and work_counts[candidate.canonical_work_key] >= policy.max_canonical_work
    ):
        violations.append("canonical_work")
    return violations


def rerank_queue(
    allocated_candidates: list[AllocatedCandidate],
    modifiers: dict[int, LLMModifierOutput],
    policy: AlignmentPolicyConfig,
) -> RecommendationQueue:
    by_lane: dict[RecommendationLane, list[AllocatedCandidate]] = defaultdict(list)
    for allocated in allocated_candidates:
        by_lane[allocated.lane].append(allocated)
    for lane in LANE_ORDER:
        by_lane[lane].sort(
            key=lambda item: (
                -clamp(
                    item.candidate.scorecard.exploitation_score
                    + modifiers.get(
                        item.candidate.candidate_id,
                        LLMModifierOutput(
                            candidate_id=item.candidate.candidate_id,
                            modifier=0,
                            reason="No provider adjustment.",
                        ),
                    ).modifier
                ),
                -item.candidate.scorecard.exploitation_score,
                item.candidate.candidate_id,
            )
        )

    producer_counts: Counter[str] = Counter()
    selector_counts: Counter[str] = Counter()
    source_counts: Counter[str] = Counter()
    work_counts: Counter[str] = Counter()
    relaxation_order = ("source_set", "selector", "producer", "canonical_work")
    queue: list[RecommendationDecision] = []
    global_relaxations: list[str] = []

    for position, lane in enumerate(_lane_schedule(allocated_candidates), start=1):
        candidates = by_lane[lane]
        chosen: AllocatedCandidate | None = None
        chosen_violations: list[str] = []
        position_relaxations: list[str] = []
        active = {"source_set", "selector", "producer", "canonical_work"}
        if position <= policy.diversity_top_n:
            while chosen is None:
                for item in candidates:
                    violations = _violations(
                        item.candidate,
                        producer_counts,
                        selector_counts,
                        source_counts,
                        work_counts,
                        policy,
                        active,
                    )
                    if not violations:
                        chosen = item
                        break
                    item.adjustments.append(
                        f"Rejected at queue position {position}: " + ", ".join(violations) + " cap."
                    )
                if chosen is not None:
                    break
                if not active:
                    chosen = candidates[0]
                    chosen_violations = ["all constraints exhausted"]
                    break
                relaxed = next(name for name in relaxation_order if name in active)
                active.remove(relaxed)
                message = f"Relaxed {relaxed} constraint at queue position {position}."
                global_relaxations.append(message)
                position_relaxations.append(message)
        else:
            chosen = candidates[0]

        candidates.remove(chosen)
        candidate = chosen.candidate
        producer_counts.update(candidate.primary_producers)
        selector_counts.update(candidate.selectors)
        source_counts.update(candidate.source_sets)
        if candidate.canonical_work_key:
            work_counts.update([candidate.canonical_work_key])

        modifier = modifiers.get(
            candidate.candidate_id,
            LLMModifierOutput(
                candidate_id=candidate.candidate_id,
                modifier=0,
                reason="No provider adjustment.",
            ),
        )
        final_score = clamp(candidate.scorecard.exploitation_score + modifier.modifier)
        deterministic = (
            f"{lane.replace('_', ' ').title()} lane; deterministic baseline "
            f"{candidate.scorecard.exploitation_score:.1f}."
        )
        queue.append(
            RecommendationDecision(
                candidate_id=candidate.candidate_id,
                lane=lane,
                baseline_score=candidate.scorecard.exploitation_score,
                modifier=modifier.modifier,
                final_score=round(final_score, 2),
                final_rank=position,
                confidence=candidate.scorecard.confidence,
                selection_probability=chosen.selection_probability,
                diversity_adjustments=chosen.adjustments,
                relaxations=(chosen.relaxations + position_relaxations + chosen_violations),
                deterministic_explanation=deterministic,
                llm_explanation=modifier.reason,
                evidence_ids=modifier.evidence_ids,
                tags=modifier.tags,
                risk_flags=modifier.risk_flags,
            )
        )

    return RecommendationQueue(decisions=queue, relaxations=global_relaxations)
