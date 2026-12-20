"""Artist controls and bulk person values, without constructing a judge."""

from collections import Counter

from crate_digger.db import affinities as storage
from crate_digger.db.names import person_id as canonical_person_id
from crate_digger.db.settings import SettingsRepository
from crate_digger.ranking import artists, feedback
from crate_digger.ranking.corpus import Corpus


def evidence(conn, corpus=None, *, display=False):
    """Build every person's values once; directory reads can reuse their existing corpus."""
    snapshot = artists.load(conn)
    settings = SettingsRepository().taste(conn)
    corpus = corpus or Corpus(conn, settings)
    snapshot = feedback.live_snapshot(corpus, snapshot)
    result = artists.profile(snapshot, storage.all_adjustments(conn))
    if display:
        from crate_digger.app import trust

        result["display_people"] = trust.evidence(conn, corpus, storage.all_adjustments(conn))[
            "people"
        ]
    return result


def detail(result, person_id, name):
    person = result["people"].get(person_id) or {
        "person_id": person_id,
        "name": name,
        "roles": {
            role: {
                "value": 0.0,
                "automatic": 0.0,
                "adjustment": 0.0,
                "updated_at": None,
                "likes": 0,
                "dislikes": 0,
            }
            for role in artists.ROLES
        },
        "collection_song_count": 0,
        "average_plays_per_song": None,
        "provenance": {"producer": [], "selector": [], "collection": []},
    }
    display = result.get("display_people", {}).get(person_id)
    return (
        person
        | {"coverage": result["coverage"], "applied": False}
        | ({"display_roles": display["roles"]} if display else {})
    )


def show(conn, person_id, operation_id=None, *, display=False):
    person_id = canonical_person_id(conn, person_id)
    person = conn.execute("SELECT name FROM people WHERE id=?", (person_id,)).fetchone()
    if person is None:
        raise KeyError(f"No person {person_id}")
    return detail(evidence(conn, display=display), person_id, person["name"]) | {
        "applied": bool(
            operation_id
            and conn.execute(
                "SELECT 1 FROM artist_adjustment_steps WHERE operation_id=? AND person_id=?",
                (operation_id, person_id),
            ).fetchone()
        ),
    }


def update(
    db, person_id, role, *, adjustment=None, direction=None, operation_id=None, display=False
):
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        person_id = canonical_person_id(conn, person_id)
        current = show(conn, person_id, display=display)
        storage.validate_role(role)
        if direction is not None:
            roles = current.get("display_roles", current["roles"]) if display else current["roles"]
            storage.step(
                conn,
                person_id,
                role,
                roles[role]["value"],
                roles[role]["automatic"],
                direction,
                operation_id,
            )
        else:
            storage.save(conn, person_id, role, adjustment)
        return show(conn, person_id, operation_id, display=display)


def trim_review_excess(conn, catalogue: Corpus, track_id: int, verdict: str) -> None:
    """Keep adjusted trust within bounds across a change to one resolved review."""
    target = catalogue.identity.representative[track_id]
    previous = catalogue.review_labels.get(target)
    if previous == verdict or {previous, verdict}.isdisjoint({"up", "down"}):
        return

    affected = artists.candidate(catalogue, target)
    offsets = {
        (row["person_id"], row["role"]): storage.decimal_value(row["value"], 2)
        for row in storage.all_adjustments(conn)
        if row["person_id"] in affected[row["role"]]
    }
    if not offsets:
        return

    # Count the other recordings once, using the same credits and resolved votes as ranking.
    votes = {key: Counter() for key in offsets}
    for tid, label in catalogue.review_labels.items():
        if tid == target or label not in ("up", "down"):
            continue
        for role, people in artists.candidate(catalogue, tid).items():
            for pid in people:
                if (pid, role) in votes:
                    votes[pid, role][label] += 1

    for (pid, role), offset in offsets.items():
        counts = votes[pid, role]
        trimmed = offset
        # Trim older hidden excess before applying the new vote, then discard any new excess.
        for vote in (previous, verdict):
            automatic = artists.automatic_affinity(
                counts["up"] + (vote == "up"), counts["down"] + (vote == "down")
            )
            base = storage.decimal_value(automatic)
            trimmed = max(-1 - base, min(1 - base, trimmed))
        if trimmed != offset:
            storage.save(conn, pid, role, trimmed)
