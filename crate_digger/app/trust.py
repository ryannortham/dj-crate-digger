"""Display-only trust summaries of existing collection, listening and review evidence."""

from collections import defaultdict

from crate_digger.db.affinities import ROLES, decimal_value
from crate_digger.ranking import artists, taste

COLLECTION_WEIGHT = 0.25
UNDATED_PLAY_WEIGHT = 0.25
PRIOR = 2.0


def _listening(sessions: list, tracks: set, settings) -> tuple[int, float]:
    dated = [group for _, group in sessions if group[0]["played_on"]]
    matched = [group for group in dated if tracks.intersection(r["track_id"] for r in group)]
    count = len(matched)
    recency = sum(
        0.5
        ** (
            sum(other[0]["played_on"] > group[0]["played_on"] for other in dated)
            / settings.activity_session_half_life
        )
        for group in matched
    )
    share = settings.activity_established_share
    return count, (
        (1 - share) * recency * count / (count + settings.activity_session_prior)
        + share * count / max(len(sessions), 1)
    )


def _rating(rows: list, sessions: list, settings, offset: dict | None) -> dict:
    owned = sum(r["owned"] for r in rows)
    likes = sum(r["review"] == "up" for r in rows)
    dislikes = sum(r["review"] == "down" for r in rows)
    count, listening = _listening(sessions, {r["track_id"] for r in rows}, settings)
    undated = UNDATED_PLAY_WEIGHT * sum(
        r["activity"]["undated_plays"] / (r["activity"]["undated_plays"] + PRIOR)
        for r in rows
        if r["owned"]
    )
    support = COLLECTION_WEIGHT * owned + listening + undated
    automatic = (support + likes - dislikes) / (support + likes + dislikes + PRIOR)
    adjustment = decimal_value(offset["value"], 2) if offset else 0
    return {
        "value": float(max(-1, min(1, decimal_value(automatic) + adjustment))),
        "automatic": automatic,
        "adjustment": float(adjustment),
        "updated_at": offset["updated_at"] if offset else None,
        "likes": likes,
        "dislikes": dislikes,
        "evidence": {
            "collection_recordings": owned,
            "collection_support": COLLECTION_WEIGHT * owned,
            "listening_sessions": count,
            "listening_support": listening,
            "undated_play_support": undated,
        },
    }


def evidence(conn, corpus, adjustments=()) -> dict:
    """Summarise current facts for controls without changing assessment or ranking inputs."""
    snapshot = taste.capture(conn, corpus)
    activity = taste.profile(snapshot, corpus.settings)
    records = {r["track_id"]: r for r in activity["recordings"]}
    for tid, verdict in corpus.review_labels.items():
        if verdict in ("up", "down") and tid not in records:
            records[tid] = {
                "track_id": tid,
                "owned": False,
                "activity": {"undated_plays": 0},
            }
    for tid, row in records.items():
        row["review"] = corpus.review_labels.get(tid)
    sessions = taste._sessions([r for r in snapshot["history"] if r["track_id"] in records])
    role_tracks = defaultdict(set)
    for tid in records:
        for role, people in artists.candidate(corpus, tid).items():
            for pid in people:
                role_tracks[(pid, role)].add(tid)
    offsets = {(r["person_id"], r["role"]): r for r in adjustments}
    present = {pid for pid, _ in role_tracks} | {pid for pid, _ in offsets}
    details = {}
    for pid in sorted(present):
        roles = {}
        for role in ROLES:
            rows = [records[t] for t in sorted(role_tracks[(pid, role)])]
            roles[role] = _rating(rows, sessions, corpus.settings, offsets.get((pid, role)))
        details[pid] = {"roles": roles}
    return {
        "people": details,
        "coverage": activity["coverage"] | {"status": "current", "display_only": True},
    }
