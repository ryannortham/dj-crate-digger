"""Choosing whom to search from collection evidence, explicit preferences and exploration."""

from __future__ import annotations

import math
import re
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from crate_digger.db.settings import TasteSettings
from crate_digger.discovery.source import FetchConfig
from crate_digger.text.recordings import recording_title
from crate_digger.text.timeutil import parse


def cooldown_hours(config: FetchConfig, outcome: str | None) -> int:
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


def search_candidates(
    conn: sqlite3.Connection,
    config: FetchConfig,
    settings: TasteSettings,
    source: str,
    at: datetime | None = None,
    *,
    include_cooling: bool = False,
) -> list[dict]:
    """The full potential population defines stable batches; eligibility remains source-specific."""
    at = at or datetime.now(UTC)
    recent = (at - timedelta(days=365)).date().isoformat()
    from crate_digger.ranking.corpus import Corpus

    corpus = Corpus(conn, settings)
    collection = defaultdict(float)
    collection_people = set()
    # One fact per recording/person, including remixer-only collection relationships.
    for representative, members in corpus.identity.groups.items():
        owned = [corpus.identity.tracks[t] for t in members if corpus.identity.tracks[t]["owned"]]
        if not owned:
            continue
        plays = max((t["play_count"] or 0) for t in owned)
        rating = max((t["rating"] or 0) for t in owned)
        added = max((t["date_added"] or "") for t in owned)
        score = (1 + plays * 0.25 + rating * 0.2) * (1 if added >= recent else 0.5)
        credits = corpus.credits[representative]
        people = {p for p, _ in credits}
        collection_people.update(people)
        versions = recording_title(corpus.tracks[representative]["title"])[1]
        remixed = any(
            re.search(r"\b(remix|edit|bootleg|rework|flip|refix)\b", v)
            and v not in {"radio edit", "clean edit", "dirty edit"}
            for v in versions
        )
        # Ownership of someone else's version supports its credited maker, not an
        # assumed endorsement of the original artist's selections. All credit names
        # remain in the full assessment population, including unknown remix credits.
        supported = {p for p, role in credits if role != "artist"} if remixed else people
        for person in supported:
            collection[person] += score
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
    population = sorted(
        collection_people | {p for p, pref in prefs.items() if pref in ("more", "favourite")}
    )
    for index, person_id in enumerate(population):
        preference = prefs.get(person_id)
        check = checks.get(person_id)
        checked = parse(check["checked_at"]) if check else None
        due = (
            checked + timedelta(hours=cooldown_hours(config, check["outcome"])) if checked else None
        )
        cooling = due is not None and due > at
        if preference == "block" or (cooling and not include_cooling):
            continue
        collection_score = math.log1p(collection.get(person_id, 0.0))
        adjustment = settings.search_target_dj_adjustments.get(preference or "", 0.0)
        candidates.append(
            {
                "person_id": person_id,
                "batch": index // 50,
                "name": people[person_id],
                "preference": preference,
                "adjustment": adjustment,
                "score": round(collection_score + adjustment, 3),
                "collection": round(collection_score, 3),
                "collection_credit": person_id in collection_people,
                "waiting_until": due.isoformat() if cooling else None,
            }
        )

    return candidates


def choose_searches(
    candidates: list[dict],
    settings: TasteSettings,
    limit: int,
    values: dict[int, float] | None = None,
) -> list[dict]:
    """Rank strong picks and explore collection people without treating uncertainty as rejection."""
    judged = values is not None
    scored = (
        [
            a
            | {
                "judgement": values[a["person_id"]],
                "score": round(4 * values[a["person_id"]] + a["adjustment"], 3),
            }
            for a in candidates
        ]
        if judged
        else candidates
    )
    by_id = {a["person_id"]: a for a in scored}
    ranked = sorted(
        (
            a
            for a in scored
            if (a["judgement"] >= 0.75 if judged else a["collection"] > 0)
            or a["preference"] in ("more", "favourite")
        ),
        key=(lambda a: (-a["score"], a["name"], a["person_id"]))
        if judged
        else (lambda a: (-a["score"], -a["collection"], a["name"])),
    )
    # Explore both direct collection relationships and incidental original credits
    # on owned versions. Neither pool depends on fetched sets or predicted finds.
    collection_people = [a for a in scored if a.get("collection_credit")]
    explore_pools = [
        sorted(
            (a for a in collection_people if (a["collection"] > 0) == direct),
            key=lambda a: (-a["score"], -a["collection"], a["name"], a["person_id"]),
        )
        for direct in (True, False)
    ]
    collection_exploration = sorted(
        (a for a in scored if a.get("collection_credit")),
        key=lambda a: (-a["score"], -a["collection"], a["name"], a["person_id"]),
    )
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
                    chosen.append(by_id[search_target["person_id"]] | {"pool": "explore"})
                    break
        if search_target is None:
            search_target = next((a for a in ranked if a["person_id"] not in used), None)
            if search_target is not None:
                chosen.append(search_target | {"pool": "judged" if judged else "yield"})
            elif judged and share > 0:
                # Reserved exploration is a minimum. When strong picks run out, use
                # the remaining budget to learn about eligible collection artists.
                search_target = next(
                    (a for a in collection_exploration if a["person_id"] not in used), None
                )
                if search_target is not None:
                    chosen.append(search_target | {"pool": "explore"})
            if search_target is None:
                continue
        chosen[-1]["position"] = index + 1
        used.add(search_target["person_id"])
    for search_target in chosen:
        search_target["reason"] = (
            "Explore a person credited in your collection; their sets are not yet a proven match."
            if search_target["pool"] == "explore" and search_target.get("collection_credit")
            else "Explore a person with little evidence."
            if search_target["pool"] == "explore"
            else "Chosen from your collection, listening history, ratings and explicit reviews."
            if judged
            else "Chosen from collection support and explicit DJ preferences."
        )
        if search_target["preference"]:
            search_target["reason"] += f" DJ preference: {search_target['preference']}."
        if search_target["collection"]:
            search_target["reason"] += " Their music is in your collection."
    return chosen


def plan_searches(
    conn: sqlite3.Connection,
    config: FetchConfig,
    settings: TasteSettings,
    limit: int,
    source: str,
    at: datetime | None = None,
) -> list[dict]:
    """Collection-backed fallback with explicit preferences and collection exploration."""
    return choose_searches(search_candidates(conn, config, settings, source, at), settings, limit)
