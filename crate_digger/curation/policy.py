from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from crate_digger.models import CandidatePayload


@dataclass(frozen=True)
class RecommendationEvidence:
    candidate_id: int
    source_sets: tuple[str, ...]
    selectors: tuple[str, ...]
    has_independent_support: bool


def recommendation_constraints(
    *,
    recommendation_score_cutoff: int,
    max_per_source_set: int,
    max_per_selector: int,
) -> dict[str, Any]:
    return {
        "policy_version": "selector-recommendation-constraints-v1",
        "selector_meaning": (
            "Selector state is a prior for attention, never blanket track approval."
        ),
        "selector_only_rule": (
            "A single-set candidate cannot reach the recommendation cutoff from "
            "selector evidence alone."
        ),
        "recommendation_score_cutoff": recommendation_score_cutoff,
        "max_selector_only_per_source_set": max_per_source_set,
        "max_selector_only_per_selector": max_per_selector,
        "independent_support": [
            "multiple_distinct_source_sets",
            "positive_direct_track_feedback",
            "collection_backed_producer_or_remixer",
        ],
    }


def legacy_recommendation_evidence(
    payload: CandidatePayload,
) -> RecommendationEvidence:
    scorecard = payload.scorecard
    circulation = scorecard.get("circulation", {})
    feedback = scorecard.get("feedback", {})
    provenance = scorecard.get("provenance", {})
    producers = [
        *scorecard.get("producers", []),
        *scorecard.get("remixers", []),
    ]
    return RecommendationEvidence(
        candidate_id=payload.candidate_id,
        source_sets=_source_set_keys(provenance.get("source_sets", [])),
        selectors=_entity_keys(scorecard.get("selectors", [])),
        has_independent_support=(
            int(circulation.get("distinct_sets", payload.set_count) or 0) >= 2
            or int(feedback.get("track", payload.track_net_feedback) or 0) > 0
            or _has_collection_backed_role(producers)
        ),
    )


def packet_recommendation_evidence(
    packet: dict[str, Any],
) -> RecommendationEvidence:
    circulation = packet.get("circulation", {})
    feedback = packet.get("feedback", {})
    relationships = packet.get("collection_relationships", {})
    producers = [
        *relationships.get("producers", []),
        *relationships.get("remixers", []),
    ]
    selector_evidence = packet.get("selector_evidence", {})
    source_evidence = packet.get("source_evidence", {})
    return RecommendationEvidence(
        candidate_id=int(packet["candidate_id"]),
        source_sets=_source_set_keys(source_evidence.get("sets", [])),
        selectors=_entity_keys(selector_evidence.get("selectors", [])),
        has_independent_support=(
            int(circulation.get("distinct_sets", 0) or 0) >= 2
            or int(feedback.get("track", 0) or 0) > 0
            or _has_collection_backed_role(producers)
        ),
    )


def validate_selector_only_concentration(
    evidence: Iterable[RecommendationEvidence],
    recommended_candidate_ids: set[int],
    *,
    max_per_source_set: int,
    max_per_selector: int,
) -> None:
    """Reject blanket approval of tracks supported only by selector provenance."""
    source_candidates: dict[str, set[int]] = defaultdict(set)
    selector_candidates: dict[str, set[int]] = defaultdict(set)
    for candidate in evidence:
        if (
            candidate.candidate_id not in recommended_candidate_ids
            or candidate.has_independent_support
        ):
            continue
        for source_set in candidate.source_sets:
            source_candidates[source_set].add(candidate.candidate_id)
        for selector in candidate.selectors:
            selector_candidates[selector].add(candidate.candidate_id)

    violations: list[str] = []
    for source_set, candidate_ids in sorted(source_candidates.items()):
        if len(candidate_ids) > max_per_source_set:
            violations.append(
                f"source set {source_set!r} has {len(candidate_ids)} selector-only "
                f"recommendations (maximum {max_per_source_set}): "
                f"{sorted(candidate_ids)}"
            )
    for selector, candidate_ids in sorted(selector_candidates.items()):
        if len(candidate_ids) > max_per_selector:
            violations.append(
                f"selector {selector!r} has {len(candidate_ids)} selector-only "
                f"recommendations (maximum {max_per_selector}): "
                f"{sorted(candidate_ids)}"
            )
    if violations:
        raise ValueError(
            "Selector evidence cannot blanket-approve a tracklist. " + "; ".join(violations)
        )


def _source_set_keys(rows: Iterable[dict[str, Any]]) -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                str(
                    row.get("source_set_id")
                    or row.get("id")
                    or row.get("canonical_url")
                    or row.get("raw_url")
                )
                for row in rows
                if (
                    row.get("source_set_id")
                    or row.get("id")
                    or row.get("canonical_url")
                    or row.get("raw_url")
                )
            }
        )
    )


def _entity_keys(rows: Iterable[dict[str, Any]]) -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                str(row.get("entity_id") or row.get("name", "")).strip().casefold()
                for row in rows
                if row.get("entity_id") or str(row.get("name", "")).strip()
            }
        )
    )


def _has_collection_backed_role(rows: Iterable[dict[str, Any]]) -> bool:
    for row in rows:
        evidence = row.get("evidence", {})
        if any(
            float(evidence.get(field, 0) or 0) > 0
            for field in (
                "lifetime_tracks",
                "adopted_tracks",
                "positive_latest_reviews",
            )
        ):
            return True
    return False
