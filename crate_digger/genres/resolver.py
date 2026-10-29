"""Pure genre routing: explicit intent, trusted exact buckets, agreement, then inference."""

from __future__ import annotations

from dataclasses import dataclass, field

from crate_digger.genres.models import key
from crate_digger.genres.parsing import parse_label


@dataclass(frozen=True)
class Resolution:
    bucket_id: str
    basis: str
    detail: dict = field(default_factory=dict)


def _term_buckets(term, observation, aliases, memberships, exclusions):
    def concept(name):
        return aliases.get((key(name), observation["provider"]), aliases.get((key(name), "")))

    direct = concept(term["name"])
    if direct in exclusions:
        return set()
    if direct in memberships:
        return {memberships[direct]}
    if observation["priority"] <= 0:
        return set()
    protected = [
        name
        for (name, scope), cid in aliases.items()
        if cid in memberships and scope in ("", observation["provider"])
    ]
    parsed = parse_label(term["name"], protected)
    if any(concept(name) in exclusions for names in parsed.values() for name in names):
        return set()
    return {memberships[cid] for name in parsed["genres"] if (cid := concept(name)) in memberships}


def mapped_terms(observation: dict, aliases: dict, memberships: dict, exclusions: set) -> set[str]:
    result = set()
    specific = set()
    for term in observation["terms"]:
        buckets = _term_buckets(term, observation, aliases, memberships, exclusions)
        if buckets:
            result.update(buckets)
            if term.get("specific"):
                specific.update(buckets)
    return specific or result


def resolve(
    observations: list[dict],
    aliases: dict,
    memberships: dict,
    overrides: set[str],
    minimum_providers: int = 2,
    groupings: set[int] | None = None,
    exclusions: set[int] | None = None,
) -> Resolution | None:
    if len(overrides) > 1:
        raise ValueError("Equivalent recordings have conflicting deliberate genre overrides")
    if overrides:
        return Resolution(next(iter(overrides)), "override")
    candidates = [
        (row, mapped_terms(row, aliases, memberships, exclusions or set()))
        for row in observations
        if row.get("verified")
    ]
    grouped = set()
    all_values = set().union(*(values for _, values in candidates)) if candidates else set()
    for row, values in candidates:
        for term in row["terms"]:
            cid = aliases.get(
                (key(term["name"]), row["provider"]), aliases.get((key(term["name"]), ""))
            )
            if cid in (groupings or set()) and memberships.get(cid) in values:
                grouped.add(memberships[cid])
    if len(grouped) == 1 and len(all_values) == 1:
        return Resolution(next(iter(grouped)), "owner_grouping")
    priority = max((row["priority"] for row, values in candidates if values), default=0)
    if priority > 0:
        best = [
            (row, values) for row, values in candidates if row["priority"] == priority and values
        ]
        exact = set().union(*(values for _, values in best))
        if len(exact) == 1:
            return Resolution(
                next(iter(exact)),
                "exact_provider_bucket",
                {"providers": sorted({row["provider"] for row, _ in best})},
            )
    votes = {}
    for row, values in candidates:
        if row.get("verified") and values:
            votes.setdefault(row["provider"], set()).update(values)
    union = set().union(*votes.values()) if votes else set()
    if len(union) == 1 and len(votes) >= minimum_providers:
        return Resolution(next(iter(union)), "provider_agreement", {"providers": sorted(votes)})
    return None
