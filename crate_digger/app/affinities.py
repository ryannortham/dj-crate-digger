"""Artist controls and bulk person values, without constructing a judge."""

from crate_digger.db import affinities as storage
from crate_digger.db.names import person_id as canonical_person_id
from crate_digger.db.settings import SettingsRepository
from crate_digger.ranking import artists, feedback
from crate_digger.ranking.corpus import Corpus


def evidence(conn, corpus=None, *, display=False):
    """Build every person's values once; directory reads can reuse their existing corpus."""
    snapshot = artists.load(conn)
    settings = SettingsRepository().taste(conn)
    if settings.taste_model == "activity":
        corpus = corpus or Corpus(conn, settings)
        snapshot = feedback.live_snapshot(corpus, snapshot)
    result = artists.profile(snapshot, storage.all_adjustments(conn))
    if display and settings.taste_model == "activity":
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
