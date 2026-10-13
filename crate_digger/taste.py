from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from math import floor
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from crate_digger.config import AppConfig

TASTE_STOPS = (0, 25, 50, 75, 100)
UNFAMILIAR_PRODUCER_SHARES = {0: 0.40, 25: 0.30, 50: 0.20, 75: 0.10, 100: 0.0}
EXPLORATORY_SELECTOR_SHARES = {0: 0.40, 25: 0.30, 50: 0.20, 75: 0.10, 100: 0.0}
FRESHNESS_WINDOWS = {0: 30, 25: 60, 50: 90, 75: 120, 100: 180}


class TasteIntentV2(BaseModel):
    """Immutable, canonical recommendation intent captured for one dig."""

    model_config = ConfigDict(frozen=True)

    schema_version: str = "taste-intent-v2"
    policy_version: str
    familiarity: int = Field(ge=0, le=100)
    selector_trust: int = Field(ge=0, le=100)
    exposure_preference: dict[str, int | str]
    freshness: dict[str, int]
    source_allocation: dict[str, float]

    def canonical_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))

    @property
    def canonical_hash(self) -> str:
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class AnchorCandidate:
    name: str
    canonical_name: str
    entity_type: str
    base_score: float
    in_recent_window: bool
    last_seen: str | None = None
    is_uncalibrated: bool = False
    reason: str = ""
    evidence_state: str = ""
    evidence: dict[str, Any] | None = None
    preference: str = "default"
    recent_appearances: int = 0
    last_searched_at: str | None = None
    collection_backed: bool = True
    unfamiliar_eligible: bool = False
    rotation_cap: int = 1


@dataclass(frozen=True)
class PlannedAnchor:
    candidate: AnchorCandidate
    score: float
    kind: str


@dataclass(frozen=True)
class DiscoveryPlanSource:
    name: str
    canonical_name: str
    role: str
    kind: str
    evidence_kind: str
    evidence_state: str
    evidence: dict[str, Any]
    score: float
    reason: str


def exploration_slots(limit: int | None, selector_trust: int) -> int:
    """Reserve selector exploration using the documented Taste share."""
    if limit is None:
        return 0
    share = EXPLORATORY_SELECTOR_SHARES[nearest_taste_stop(selector_trust)]
    return _largest_remainder_counts(
        limit,
        {"exploratory_selector": share, "remainder": 1.0 - share},
    )["exploratory_selector"]


def nearest_taste_stop(value: int) -> int:
    return min(TASTE_STOPS, key=lambda stop: (abs(stop - value), stop))


def exposure_posture(value: int) -> dict[str, int | str]:
    """Describe user intent; never claim that a candidate penalty was applied."""
    stop = nearest_taste_stop(value)
    level = stop // 25
    instructions = (
        "Treat independent circulation as positive evidence; only flag genuine overexposure.",
        "Prefer independent circulation while remaining open to less-circulated discoveries.",
        "Balance independent circulation with genuine overexposure evidence.",
        "Prefer less widely circulated tracks when genuine overexposure evidence exists.",
        "Strongly prefer less widely circulated tracks when genuine overexposure evidence exists.",
    )
    return {
        "version": "taste-exposure-v2",
        "value": stop,
        "posture": ("permissive", "open", "balanced", "selective", "strict")[level],
        "instruction": instructions[level],
    }


def build_taste_intent(
    profile: dict[str, int],
    *,
    policy_version: str,
) -> TasteIntentV2:
    familiarity = nearest_taste_stop(profile["familiarity"])
    selector_trust = nearest_taste_stop(profile["selector_trust"])
    exposure = nearest_taste_stop(profile["exposure"])
    freshness = nearest_taste_stop(profile["freshness"])
    return TasteIntentV2(
        policy_version=policy_version,
        familiarity=familiarity,
        selector_trust=selector_trust,
        exposure_preference=exposure_posture(exposure),
        freshness={
            "value": freshness,
            "max_tracklist_age_days": FRESHNESS_WINDOWS[freshness],
        },
        source_allocation={
            "unfamiliar_producer_share": UNFAMILIAR_PRODUCER_SHARES[familiarity],
            "exploratory_selector_share": EXPLORATORY_SELECTOR_SHARES[selector_trust],
        },
    )


def _largest_remainder_counts(total: int, shares: dict[str, float]) -> dict[str, int]:
    """Allocate an integer budget without banker's rounding."""
    if total <= 0:
        return {name: 0 for name in shares}
    raw = {name: max(share, 0.0) * total for name, share in shares.items()}
    counts = {name: floor(value) for name, value in raw.items()}
    remaining = total - sum(counts.values())
    order = sorted(shares, key=lambda name: (-(raw[name] - counts[name]), name))
    for name in order[:remaining]:
        counts[name] += 1
    return counts


def _source_sort_key(candidate: AnchorCandidate) -> tuple[object, ...]:
    manual_bucket = {"favorite": 0, "more": 1, "default": 2}.get(candidate.preference, 3)
    return (
        manual_bucket,
        candidate.recent_appearances,
        candidate.last_searched_at or "",
        -candidate.base_score,
        candidate.canonical_name,
        candidate.entity_type,
    )


def _source_category(candidate: AnchorCandidate) -> str | None:
    if candidate.preference in {"less", "block"}:
        return None
    if candidate.entity_type == "producer":
        if not candidate.collection_backed and candidate.unfamiliar_eligible:
            return "unfamiliar_producer"
        if candidate.collection_backed:
            return "core"
        return None
    if candidate.entity_type == "selector":
        if candidate.is_uncalibrated or candidate.evidence_state in {
            "uncalibrated",
            "promising",
        }:
            return "exploratory_selector"
        return "core"
    return None


def _allocate_role_sources(
    candidates: list[AnchorCandidate],
    *,
    familiarity: int,
    selector_trust: int,
    limit: int,
) -> list[PlannedAnchor]:
    if limit <= 0:
        return []
    quotas = source_allocation_counts(limit, familiarity, selector_trust)
    pools: dict[str, list[AnchorCandidate]] = defaultdict(list)
    for candidate in candidates:
        category = _source_category(candidate)
        if category is not None:
            pools[category].append(candidate)
    for pool in pools.values():
        pool.sort(key=_source_sort_key)

    selected: list[PlannedAnchor] = []
    used_names: set[str] = set()
    used_candidates: set[tuple[str, str]] = set()
    for category in ("unfamiliar_producer", "exploratory_selector", "core"):
        for candidate in pools[category]:
            if quotas[category] <= 0:
                break
            key = (candidate.canonical_name, candidate.entity_type)
            if candidate.canonical_name in used_names or key in used_candidates:
                continue
            selected.append(
                PlannedAnchor(
                    candidate,
                    candidate.base_score,
                    "exploration" if category != "core" else "proven",
                )
            )
            used_names.add(candidate.canonical_name)
            used_candidates.add(key)
            quotas[category] -= 1

    # Unfilled reserved slots may be backfilled only by the documented collection/
    # calibrated core. Diagnostics retain the original target and resulting shortage.
    for candidate in pools["core"]:
        if len(selected) >= limit:
            break
        if candidate.canonical_name in used_names:
            continue
        selected.append(PlannedAnchor(candidate, candidate.base_score, "proven"))
        used_names.add(candidate.canonical_name)
    return sorted(selected, key=lambda anchor: _source_sort_key(anchor.candidate))


def source_allocation_counts(
    limit: int,
    familiarity: int,
    selector_trust: int,
) -> dict[str, int]:
    shares = {
        "unfamiliar_producer": UNFAMILIAR_PRODUCER_SHARES[nearest_taste_stop(familiarity)],
        "exploratory_selector": EXPLORATORY_SELECTOR_SHARES[nearest_taste_stop(selector_trust)],
    }
    shares["core"] = max(0.0, 1.0 - sum(shares.values()))
    return _largest_remainder_counts(limit, shares)


def plan_anchors(
    candidates: list[AnchorCandidate],
    familiarity: int,
    selector_trust: int,
    limit: int | None,
) -> list[PlannedAnchor]:
    """Allocate producer and selector roles before deduplicating source names."""
    effective_limit = len(candidates) if limit is None else limit
    return _allocate_role_sources(
        candidates,
        familiarity=familiarity,
        selector_trust=selector_trust,
        limit=effective_limit,
    )


def plan_discovery_sources(
    candidates: list[AnchorCandidate],
    familiarity: int,
    selector_trust: int,
    primary_limit: int,
    backfill_limit: int,
    min_priority_score: float,
) -> list[DiscoveryPlanSource]:
    """Order the primary budget followed by conditional backfill sources."""
    eligible = [
        candidate
        for candidate in candidates
        if candidate.preference not in {"less", "block"}
        and (
            candidate.preference in {"more", "favorite"}
            or candidate.unfamiliar_eligible
            or candidate.entity_type == "selector"
            or candidate.base_score >= min_priority_score
        )
    ]
    primary = plan_anchors(
        [candidate for candidate in eligible if candidate.in_recent_window],
        familiarity,
        selector_trust,
        primary_limit,
    )
    backfill = plan_anchors(
        [candidate for candidate in eligible if not candidate.in_recent_window],
        familiarity,
        selector_trust,
        backfill_limit,
    )
    return [
        DiscoveryPlanSource(
            name=anchor.candidate.name,
            canonical_name=anchor.candidate.canonical_name,
            role=anchor.candidate.entity_type,
            kind=kind,
            evidence_kind=anchor.kind,
            evidence_state=anchor.candidate.evidence_state or anchor.kind,
            evidence={
                **(anchor.candidate.evidence or {}),
                "rotation": {
                    "recent_completed_plan_appearances": (anchor.candidate.recent_appearances),
                    "cap": anchor.candidate.rotation_cap,
                    "last_searched_at": anchor.candidate.last_searched_at,
                },
            },
            score=anchor.score,
            reason=anchor.candidate.reason,
        )
        for kind, anchors in (("primary", primary), ("backfill", backfill))
        for anchor in anchors
    ]


def profile_score(base_score: float, preference: int) -> float:
    """Keep producer evidence ordering stable while making strict modes more selective."""
    known = min(max(base_score, 0.0), 100.0)
    return round(known * (0.75 + nearest_taste_stop(preference) / 200.0), 1)


def rank_entries(rows: list[dict[str, Any]], preference: int) -> list[dict[str, Any]]:
    current = sorted(rows, key=lambda row: row["base_score"], reverse=True)
    current_ranks = {row["canonical_name"]: index + 1 for index, row in enumerate(current)}
    preview = []
    for row in rows:
        entry = dict(row)
        entry["preview_score"] = profile_score(float(row["base_score"]), preference)
        preview.append(entry)

    preview.sort(key=lambda row: row["preview_score"], reverse=True)
    for index, row in enumerate(preview, start=1):
        row["rank"] = index
        row["rank_change"] = current_ranks[row["canonical_name"]] - index
    return preview


def profile_effects(profile: dict[str, int]) -> dict[str, Any]:
    """Translate intent controls into explicit, inspectable runtime effects."""
    familiarity = nearest_taste_stop(profile["familiarity"])
    selector_trust = nearest_taste_stop(profile["selector_trust"])
    freshness = nearest_taste_stop(profile["freshness"])
    return {
        "source_allocation": {
            "unfamiliar_producer_share": UNFAMILIAR_PRODUCER_SHARES[familiarity],
            "exploratory_selector_share": EXPLORATORY_SELECTOR_SHARES[selector_trust],
        },
        "max_tracklist_age_days": FRESHNESS_WINDOWS[freshness],
        "exposure_preference": exposure_posture(profile["exposure"]),
    }


def apply_taste_profile(config: AppConfig) -> dict[str, int]:
    """Apply the saved human-facing profile to the next dig without rewriting raw config."""
    profile = config.taste_profile.model_dump()
    effects = profile_effects(profile)
    config.tracklists_1001.max_tracklist_age_days = effects["max_tracklist_age_days"]
    return effects
