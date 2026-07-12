from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from crate_digger.config import AppConfig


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
    """Reserve up to half of a bounded dig for uncalibrated selector discovery."""
    if limit is None:
        return 0
    exploration_share = {
        0: 0.50,
        25: 0.30,
        50: 0.15,
        75: 0.05,
        100: 0.0,
    }[nearest_taste_stop(selector_trust)]
    return round(limit * exploration_share)


def nearest_taste_stop(value: int) -> int:
    return min((0, 25, 50, 75, 100), key=lambda stop: abs(stop - value))


def exposure_posture(value: int) -> dict[str, int | float | str]:
    """Return one of five monotonic postures without changing entity trust."""
    stop = nearest_taste_stop(value)
    level = stop // 25
    return {
        "version": "taste-exposure-v1",
        "profile_value": value,
        "posture": ("permissive", "open", "balanced", "selective", "strict")[level],
        "posture_level": level,
        "saturation_penalty": level / 4,
    }


def plan_anchors(
    candidates: list[AnchorCandidate],
    familiarity: int,
    selector_trust: int,
    limit: int | None,
) -> list[PlannedAnchor]:
    """Create an ordered, deterministic anchor plan without treating unknown as trusted."""
    proven: list[PlannedAnchor] = []
    exploration: list[PlannedAnchor] = []
    for candidate in candidates:
        if (
            candidate.entity_type == "selector"
            and candidate.is_uncalibrated
            and candidate.preference not in {"more", "favorite"}
        ):
            exploration.append(PlannedAnchor(candidate, 0.0, "exploration"))
            continue
        score = (
            profile_score(candidate.base_score, familiarity)
            if candidate.entity_type in {"artist", "producer"}
            else candidate.base_score
        )
        proven.append(PlannedAnchor(candidate, score, "proven"))

    proven.sort(key=lambda item: (-item.score, item.candidate.canonical_name))
    exploration.sort(key=lambda item: item.candidate.canonical_name)
    exploration.sort(key=lambda item: item.candidate.last_seen or "", reverse=True)
    exploration.sort(key=lambda item: item.candidate.base_score, reverse=True)
    if limit is None:
        return proven
    explore_count = min(exploration_slots(limit, selector_trust), len(exploration))
    return proven[: limit - explore_count] + exploration[:explore_count]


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
        if candidate.is_uncalibrated
        or candidate.preference in {"more", "favorite"}
        or profile_score(candidate.base_score, familiarity) >= min_priority_score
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
            evidence=anchor.candidate.evidence or {},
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
    """Translate intent controls into conservative existing runtime settings."""
    return {
        "min_anchor_priority": {0: 2, 25: 5, 50: 8, 75: 12, 100: 18}[
            nearest_taste_stop(profile["familiarity"])
        ],
        "max_tracklist_age_days": {0: 30, 25: 60, 50: 90, 75: 120, 100: 180}[
            nearest_taste_stop(profile["freshness"])
        ],
        "exposure_posture": exposure_posture(profile["exposure"]),
    }


def apply_taste_profile(config: AppConfig) -> dict[str, int]:
    """Apply the saved human-facing profile to the next dig without rewriting raw config."""
    profile = config.taste_profile.model_dump()
    effects = profile_effects(profile)
    config.tracklists_1001.min_anchor_priority = effects["min_anchor_priority"]
    config.tracklists_1001.max_tracklist_age_days = effects["max_tracklist_age_days"]
    return effects
