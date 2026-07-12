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


@dataclass(frozen=True)
class PlannedAnchor:
    candidate: AnchorCandidate
    score: float
    kind: str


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
        if candidate.entity_type == "selector" and candidate.is_uncalibrated:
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


def profile_effects(profile: dict[str, int]) -> dict[str, int]:
    """Translate intent controls into conservative existing runtime settings."""
    return {
        "min_anchor_priority": {0: 2, 25: 5, 50: 8, 75: 12, 100: 18}[
            nearest_taste_stop(profile["familiarity"])
        ],
        "max_tracklist_age_days": {0: 30, 25: 60, 50: 90, 75: 120, 100: 180}[
            nearest_taste_stop(profile["freshness"])
        ],
        "overexposed_threshold": {0: 9, 25: 7, 50: 5, 75: 4, 100: 3}[
            nearest_taste_stop(profile["exposure"])
        ],
    }


def apply_taste_profile(config: AppConfig) -> dict[str, int]:
    """Apply the saved human-facing profile to the next dig without rewriting raw config."""
    profile = config.taste_profile.model_dump()
    effects = profile_effects(profile)
    config.tracklists_1001.min_anchor_priority = effects["min_anchor_priority"]
    config.tracklists_1001.max_tracklist_age_days = effects["max_tracklist_age_days"]
    config.curation.rules.overexposed_threshold = effects["overexposed_threshold"]
    return effects
