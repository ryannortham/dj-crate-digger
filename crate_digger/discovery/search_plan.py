"""Choosing whom to search: measured yield of past sets, with shrinkage and exploration."""

from __future__ import annotations

import math
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from crate_digger.db.settings import TasteSettings
from crate_digger.discovery.source import FetchConfig
from crate_digger.text.timeutil import parse


def _cooldown_hours(config: FetchConfig, outcome: str | None) -> int:
    return {
        "productive": config.search_target_cooldown_productive_hours,
        "empty": config.search_target_cooldown_empty_hours,
    }.get(outcome or "", config.search_target_cooldown_error_hours)


def good_new_finds(
    conn: sqlite3.Connection, settings: TasteSettings, source: str
) -> dict[int, int]:
    """Good unowned tracks per set of one source, credited only to that source's set where each
    track was first seen.

    A review overrides fit: up counts as good, down or dismiss does not.
    """
    from crate_digger.ranking.corpus import Corpus

    corpus = Corpus(conn, settings)
    identity = corpus.identity
    fits = {}
    for row in conn.execute(
        "SELECT track_id, value FROM judgements WHERE question = 'fit' AND value IS NOT NULL ORDER BY created_at, track_id"
    ):
        if row["track_id"] in identity.representative:
            fits[identity.representative[row["track_id"]]] = row["value"]
    good: dict[int, int] = defaultdict(int)
    conflicts = {row["track_id"] for row in corpus.review_conflicts}
    for track_id in identity.groups:
        if corpus.owned(track_id) or track_id in conflicts:
            continue
        lists = [
            s for s in corpus.counted_sets(track_id) if corpus.tracklists[s]["source"] == source
        ]
        if not lists:
            continue
        verdict = corpus.review_labels.get(track_id)
        if verdict == "up" or (
            verdict is None and (fits.get(track_id) or 0) >= settings.search_target_good_fit
        ):
            good[min(lists)] += 1
    return good


def plan_searches(
    conn: sqlite3.Connection,
    config: FetchConfig,
    settings: TasteSettings,
    limit: int,
    source: str,
    at: datetime | None = None,
) -> list[dict]:
    """Rank the people for one source to search by the good new finds their sets have yielded.

    Yield, set counts and the average use only that source's sets, and cooldowns only its own
    search target checks, so each source plans independently.

    yield = (good new finds + prior × average per set) / (sets + prior), so thin evidence is
    pulled towards the average. DJ preferences add a visible adjustment; blocked DJs and
    people on cooldown are skipped. A share of slots goes to the least-known people, and
    collection artists never searched start at the average, ordered by the collection score.
    """
    at = at or datetime.now(UTC)
    recent = (at - timedelta(days=365)).date().isoformat()
    from crate_digger.ranking.corpus import Corpus

    corpus = Corpus(conn, settings)
    collection = defaultdict(float)
    # One fact per recording/person, including remixer-only collection relationships.
    for representative, members in corpus.identity.groups.items():
        owned = [corpus.identity.tracks[t] for t in members if corpus.identity.tracks[t]["owned"]]
        if not owned:
            continue
        plays = max((t["play_count"] or 0) for t in owned)
        rating = max((t["rating"] or 0) for t in owned)
        added = max((t["date_added"] or "") for t in owned)
        score = (1 + plays * 0.25 + rating * 0.2) * (1 if added >= recent else 0.5)
        for person in {p for p, _ in corpus.credits[representative]}:
            collection[person] += score
    good_by_set = good_new_finds(conn, settings, source)
    sets_by_dj: dict[int, list[int]] = defaultdict(list)
    source_sets = [
        s
        for s in corpus.source_identity.groups
        if corpus.tracklists[s]["source"] == source and corpus.tracklists[s]["kind"] == "set"
    ]
    for set_id in source_sets:
        for person_id in corpus.curators.get(set_id, []):
            sets_by_dj[person_id].append(set_id)
    total_sets = len(source_sets)
    average = sum(good_by_set.values()) / total_sets if total_sets else 0.0
    prior = settings.search_target_prior_sets
    prefs = dict(conn.execute("SELECT person_id, preference FROM person_prefs WHERE role = 'dj'"))
    people = dict(conn.execute("SELECT id, name FROM people").fetchall())
    checks = {
        row["person_id"]: row
        for row in conn.execute(
            "SELECT person_id, checked_at, outcome FROM search_target_checks WHERE source = ?",
            (source,),
        )
    }

    candidates = []
    for person_id in (
        set(collection)
        | set(sets_by_dj)
        | {p for p, pref in prefs.items() if pref in ("more", "favourite")}
    ):
        preference = prefs.get(person_id)
        check = checks.get(person_id)
        checked = parse(check["checked_at"]) if check else None
        cooling = (
            checked and checked + timedelta(hours=_cooldown_hours(config, check["outcome"])) > at
        )
        if preference == "block" or cooling:
            continue
        sets = len(sets_by_dj.get(person_id, []))
        good = sum(good_by_set.get(s, 0) for s in sets_by_dj.get(person_id, []))
        found_yield = (good + prior * average) / (sets + prior)
        adjustment = settings.search_target_dj_adjustments.get(preference or "", 0.0)
        candidates.append(
            {
                "person_id": person_id,
                "name": people[person_id],
                "preference": preference,
                "tracklists": sets,
                "good_finds": good,
                "yield": round(found_yield, 3),
                "adjustment": adjustment,
                "score": round(found_yield + adjustment, 3),
                "collection": round(math.log1p(collection.get(person_id, 0.0)), 3),
            }
        )

    ranked = sorted(candidates, key=lambda a: (-a["score"], -a["collection"], a["name"]))
    # Exploration alternates between collection artists never searched and DJs met in sets.
    unknown = [a for a in candidates if a["tracklists"] < prior]
    explore_pools = [
        sorted(
            (a for a in unknown if a["collection"] > 0),
            key=lambda a: (a["tracklists"], -a["collection"], a["name"]),
        ),
        sorted(
            (a for a in unknown if a["collection"] == 0),
            key=lambda a: (-a["score"], a["tracklists"], a["name"]),
        ),
    ]
    share = settings.search_target_exploration_share
    chosen: list[dict] = []
    used: set[int] = set()
    explored = 0
    for index in range(min(limit, len(candidates))):
        search_target = None
        if math.floor((index + 1) * share) > math.floor(index * share):
            for offset in range(len(explore_pools)):
                pool = explore_pools[(explored + offset) % len(explore_pools)]
                search_target = next((a for a in pool if a["person_id"] not in used), None)
                if search_target:
                    explored += 1
                    chosen.append(search_target | {"pool": "explore"})
                    break
        if search_target is None:
            search_target = next(a for a in ranked if a["person_id"] not in used)
            chosen.append(search_target | {"pool": "yield"})
        used.add(search_target["person_id"])
    for search_target in chosen:
        search_target["reason"] = (
            "Explore a person with little evidence."
            if search_target["pool"] == "explore"
            else "Chosen by past good finds, with thin evidence pulled towards the source average."
        )
        if search_target["preference"]:
            search_target["reason"] += f" DJ preference: {search_target['preference']}."
        if search_target["collection"]:
            search_target["reason"] += " Their music is in your collection."
    return chosen
