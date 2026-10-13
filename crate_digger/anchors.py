"""Choosing whom to search: measured yield of past sets, with shrinkage and exploration."""

from __future__ import annotations

import math
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from crate_digger.config import Tracklists1001Config
from crate_digger.db.settings import TasteSettings
from crate_digger.timeutil import parse


def _cooldown_hours(config: Tracklists1001Config, outcome: str | None) -> int:
    return {
        "productive": config.anchor_cooldown_productive_hours,
        "empty": config.anchor_cooldown_empty_hours,
    }.get(outcome or "", config.anchor_cooldown_error_hours)


def good_new_finds(conn: sqlite3.Connection, settings: TasteSettings) -> dict[int, int]:
    """Good unowned tracks per set, credited only to the set where each track was first seen.

    A review overrides fit: up counts as good, down or dismiss does not.
    """
    fits = dict(
        conn.execute(
            "SELECT track_id, value FROM judgements WHERE question = 'fit' "
            "AND model NOT LIKE 'v1:%' AND value IS NOT NULL ORDER BY created_at"
        ).fetchall()
    )
    reviews = dict(conn.execute("SELECT track_id, verdict FROM reviews").fetchall())
    first_set = dict(
        conn.execute(
            "SELECT st.track_id, MIN(st.set_id) FROM set_tracks st "
            "JOIN tracks t ON t.id = st.track_id WHERE t.owned = 0 GROUP BY st.track_id"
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


def select_anchors(
    conn: sqlite3.Connection,
    config: Tracklists1001Config,
    settings: TasteSettings,
    limit: int,
    at: datetime | None = None,
) -> list[dict]:
    """Rank people to search by the good new finds their sets have yielded.

    yield = (good new finds + prior × average per set) / (sets + prior), so thin evidence is
    pulled towards the average. DJ preferences add a visible adjustment; blocked DJs and
    anchors on cooldown are skipped. A share of slots goes to the least-known people, and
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
    good_by_set = good_new_finds(conn, settings)
    sets_by_dj: dict[int, list[int]] = defaultdict(list)
    for set_id, person_id in conn.execute("SELECT set_id, person_id FROM set_djs"):
        sets_by_dj[person_id].append(set_id)
    total_sets = conn.execute("SELECT COUNT(*) FROM sets").fetchone()[0]
    average = sum(good_by_set.values()) / total_sets if total_sets else 0.0
    prior = settings.anchor_prior_sets
    prefs = dict(conn.execute("SELECT person_id, preference FROM person_prefs WHERE role = 'dj'"))
    people = {
        row["id"]: row
        for row in conn.execute("SELECT id, name, anchor_checked_at, anchor_outcome FROM people")
    }

    anchors = []
    for person_id in (
        set(collection)
        | set(sets_by_dj)
        | {p for p, pref in prefs.items() if pref in ("more", "favourite")}
    ):
        person, preference = people[person_id], prefs.get(person_id)
        checked = parse(person["anchor_checked_at"])
        cooling = (
            checked
            and checked + timedelta(hours=_cooldown_hours(config, person["anchor_outcome"])) > at
        )
        if preference == "block" or cooling:
            continue
        sets = len(sets_by_dj.get(person_id, []))
        good = sum(good_by_set.get(s, 0) for s in sets_by_dj.get(person_id, []))
        found_yield = (good + prior * average) / (sets + prior)
        adjustment = settings.anchor_dj_adjustments.get(preference or "", 0.0)
        anchors.append(
            {
                "person_id": person_id,
                "name": person["name"],
                "preference": preference,
                "sets": sets,
                "good_finds": good,
                "yield": round(found_yield, 3),
                "adjustment": adjustment,
                "score": round(found_yield + adjustment, 3),
                "collection": round(math.log1p(collection.get(person_id, 0.0)), 3),
            }
        )

    ranked = sorted(anchors, key=lambda a: (-a["score"], -a["collection"], a["name"]))
    # Exploration alternates between collection artists never searched and DJs met in sets.
    unknown = [a for a in anchors if a["sets"] < prior]
    explore_pools = [
        sorted(
            (a for a in unknown if a["collection"] > 0),
            key=lambda a: (a["sets"], -a["collection"], a["name"]),
        ),
        sorted(
            (a for a in unknown if a["collection"] == 0),
            key=lambda a: (-a["score"], a["sets"], a["name"]),
        ),
    ]
    share = settings.anchor_exploration_share
    chosen: list[dict] = []
    used: set[int] = set()
    explored = 0
    for index in range(min(limit, len(anchors))):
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
    return chosen
