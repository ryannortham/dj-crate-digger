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
        "productive": config.anchor_cooldown_productive_hours,
        "empty": config.anchor_cooldown_empty_hours,
    }.get(outcome or "", config.anchor_cooldown_error_hours)


def good_new_finds(
    conn: sqlite3.Connection, settings: TasteSettings, source: str
) -> dict[int, int]:
    """Good unowned tracks per set of one source, credited only to that source's set where each
    track was first seen.

    A review overrides fit: up counts as good, down or dismiss does not.
    """
    fits = dict(
        conn.execute(
            "SELECT track_id, value FROM judgements WHERE question = 'fit' "
            "AND value IS NOT NULL ORDER BY created_at"
        ).fetchall()
    )
    reviews = dict(conn.execute("SELECT track_id, verdict FROM reviews").fetchall())
    first_set = dict(
        conn.execute(
            "SELECT st.track_id, MIN(st.tracklist_id) FROM tracklist_tracks st "
            "JOIN tracks t ON t.id = st.track_id JOIN tracklists s ON s.id = st.tracklist_id "
            "WHERE t.owned = 0 AND s.source = ? GROUP BY st.track_id",
            (source,),
        ).fetchall()
    )
    good: dict[int, int] = defaultdict(int)
    for track_id, set_id in first_set.items():
        verdict = reviews.get(track_id)
        if verdict == "up" or (
            verdict is None and (fits.get(track_id) or 0) >= settings.anchor_good_fit
        ):
            good[set_id] += 1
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
    anchor checks, so each source plans independently.

    yield = (good new finds + prior × average per set) / (sets + prior), so thin evidence is
    pulled towards the average. DJ preferences add a visible adjustment; blocked DJs and
    people on cooldown are skipped. A share of slots goes to the least-known people, and
    collection artists never searched start at the average, ordered by the collection score.
    """
    at = at or datetime.now(UTC)
    recent = (at - timedelta(days=365)).date().isoformat()
    collection = {
        row["id"]: row["score"]
        for row in conn.execute(
            """
            SELECT tc.person_id AS id,
                   SUM((1 + t.play_count * 0.25 + t.rating * 0.2)
                       * (CASE WHEN t.date_added >= ? THEN 1.0 ELSE 0.5 END)) AS score
            FROM track_credits tc JOIN tracks t ON t.id = tc.track_id AND t.owned = 1
            WHERE tc.role = 'artist' GROUP BY tc.person_id
            """,
            (recent,),
        )
    }
    good_by_set = good_new_finds(conn, settings, source)
    sets_by_dj: dict[int, list[int]] = defaultdict(list)
    for set_id, person_id in conn.execute(
        "SELECT sd.tracklist_id, sd.person_id FROM tracklist_curators sd JOIN tracklists s ON s.id = sd.tracklist_id "
        "WHERE s.source = ?",
        (source,),
    ):
        sets_by_dj[person_id].append(set_id)
    total_sets = conn.execute(
        "SELECT COUNT(*) FROM tracklists WHERE source = ?", (source,)
    ).fetchone()[0]
    average = sum(good_by_set.values()) / total_sets if total_sets else 0.0
    prior = settings.anchor_prior_sets
    prefs = dict(conn.execute("SELECT person_id, preference FROM person_prefs WHERE role = 'dj'"))
    people = dict(conn.execute("SELECT id, name FROM people").fetchall())
    checks = {
        row["person_id"]: row
        for row in conn.execute(
            "SELECT person_id, checked_at, outcome FROM anchor_checks WHERE source = ?", (source,)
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
        adjustment = settings.anchor_dj_adjustments.get(preference or "", 0.0)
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
    share = settings.anchor_exploration_share
    chosen: list[dict] = []
    used: set[int] = set()
    explored = 0
    for index in range(min(limit, len(candidates))):
        anchor = None
        if math.floor((index + 1) * share) > math.floor(index * share):
            for offset in range(len(explore_pools)):
                pool = explore_pools[(explored + offset) % len(explore_pools)]
                anchor = next((a for a in pool if a["person_id"] not in used), None)
                if anchor:
                    explored += 1
                    chosen.append(anchor | {"pool": "explore"})
                    break
        if anchor is None:
            anchor = next(a for a in ranked if a["person_id"] not in used)
            chosen.append(anchor | {"pool": "yield"})
        used.add(anchor["person_id"])
    for anchor in chosen:
        anchor["reason"] = (
            "Explore a person with little evidence."
            if anchor["pool"] == "explore"
            else "Chosen by past good finds, with thin evidence pulled towards the source average."
        )
        if anchor["preference"]:
            anchor["reason"] += f" DJ preference: {anchor['preference']}."
        if anchor["collection"]:
            anchor["reason"] += " Their music is in your collection."
    return chosen
