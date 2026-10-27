"""Frozen artist evidence and deterministic aggregates, with exclusions before derivation."""

from collections import Counter, defaultdict

from crate_digger.db.affinities import ROLES, decimal_value
from crate_digger.db.people import PeopleRepository
from crate_digger.db.settings import SettingsRepository
from crate_digger.db.tracks import parse_credits
from crate_digger.judging.inputs import StructuredInput
from crate_digger.judging.questions import Question
from crate_digger.ranking.artist_instructions import INSTRUCTIONS
from crate_digger.text.recordings import recording_title

VERSION = "artist-aggregates-v1"
SNAPSHOT_KEY = "artist_taste_snapshot"


def relevant_makers(credits, title):
    versions = {p for p, role in credits if role != "artist"}
    return versions or (
        {p for p, role in credits if role == "artist"} if not recording_title(title)[1] else set()
    )


def candidate(corpus, track_id):
    roles = corpus.production_roles(track_id)
    makers = roles["producer"] | roles["remixer"]
    credited = {p for p, _ in corpus.credits[track_id]}
    selectors = {
        p
        for sid in corpus.counted_sets(track_id)
        for p in corpus.curators[sid]
        if p not in credited and corpus.prefs["dj"].get(p) != "block"
    }
    return {"producer": sorted(makers), "selector": sorted(selectors)}


def capture(conn, corpus):
    """Store IDs and source facts, never merged play counts or model predictions."""
    from crate_digger.db.names import protected_names, resolve

    duos = protected_names(conn)
    reviews, conflicts = corpus.identity.reviews(list(conn.execute("SELECT * FROM taste_reviews")))
    review_dates = {
        corpus.identity.representative[r["track_id"]]: r["reviewed_at"]
        for r in conn.execute("SELECT * FROM taste_reviews ORDER BY reviewed_at, track_id")
    }
    for conflict in corpus.review_conflicts:
        reviews.pop(conflict["track_id"], None)
    from crate_digger.integrations import REGISTRY

    aggregate_sources = {
        name
        for (kind, name), plugin in REGISTRY.plugins.items()
        if kind == "collection" and "play_count" in plugin.capabilities
    }
    people = {PeopleRepository.canonical(name): pid for pid, name in corpus.people.items()}
    copies = defaultdict(list)
    for row in conn.execute("SELECT * FROM owned_copies ORDER BY track_id, collection"):
        raw = dict(row)
        tid, source = raw["track_id"], raw["collection"]
        raw["aggregate_eligible"] = source in aggregate_sources
        observations = list(
            conn.execute(
                "SELECT artist, title FROM track_observations WHERE track_id=? AND source=? "
                "ORDER BY artist, title",
                (tid, f"collection:{source}"),
            )
        )
        structured = [
            (r["person_id"], r["role"])
            for r in conn.execute(
                "SELECT person_id, role FROM collection_credits WHERE track_id=? AND collection=? ORDER BY person_id, role",
                (tid, source),
            )
        ]
        makers = set()
        for obs in observations:
            credits = [
                (people[PeopleRepository.canonical(resolve(conn, name))], role)
                for name, role in parse_credits(obs["artist"], obs["title"], duos)
                if PeopleRepository.canonical(resolve(conn, name)) in people
            ]
            makers |= relevant_makers([*credits, *structured], obs["title"])
        raw["observations"] = [dict(r) for r in observations]
        raw["makers"] = sorted(makers)
        raw["structured_credits"] = structured
        copies[corpus.identity.representative[tid]].append(raw)
    records = []
    for tid, members in sorted(corpus.identity.groups.items()):
        if tid not in copies and tid not in reviews:
            continue
        records.append(
            {
                "track_id": tid,
                "members": list(members),
                "review": reviews.get(tid),
                "reviewed_at": review_dates.get(tid),
                "roles": candidate(corpus, tid),
                "copies": copies[tid],
            }
        )
    return {
        "version": VERSION,
        "people": {str(pid): name for pid, name in sorted(corpus.people.items())},
        "recordings": records,
        "review_conflicts": len(corpus.review_conflicts or conflicts),
    }


def refresh(conn, corpus):
    SettingsRepository().put(conn, SNAPSHOT_KEY, capture(conn, corpus))


def load(conn):
    return SettingsRepository().get(conn, SNAPSHOT_KEY)


def profile(snapshot, adjustments=(), excluded=()):
    excluded = set(excluded)
    rows = [
        r for r in (snapshot or {}).get("recordings", []) if not excluded.intersection(r["members"])
    ]
    votes = defaultdict(Counter)
    owned = defaultdict(list)
    provenance = defaultdict(lambda: {"producer": [], "selector": [], "collection": []})
    for row in rows:
        tid = row["track_id"]
        if row["review"] in ("up", "down"):
            for role in ROLES:
                for pid in set(row["roles"][role]):
                    votes[(pid, role)][row["review"]] += 1
                    provenance[pid][role].append({"track_id": tid, "verdict": row["review"]})
        # Aggregate only sources declaring lifetime play-count support.
        copies = [c for c in row["copies"] if c["aggregate_eligible"]]
        makers = {p for c in copies for p in c["makers"]}
        known = [c["aggregate_play_count"] for c in copies if c["aggregate_play_count"] is not None]
        plays = max(known) if known else None
        for pid in makers:
            owned[pid].append(plays)
            provenance[pid]["collection"].append({"track_id": tid, "plays": plays})
    adjustments = {(r["person_id"], r["role"]): r for r in adjustments}
    ids = set(owned) | {p for p, _ in votes} | {p for p, _ in adjustments}
    people = (snapshot or {}).get("people", {})
    artists, details = {}, {}
    for pid in sorted(ids, key=lambda p: people.get(str(p), str(p))):
        fields, roles = {}, {}
        for role in ROLES:
            counts = votes[(pid, role)]
            automatic = (counts["up"] - counts["down"]) / (counts["up"] + counts["down"] + 2)
            adjustment = adjustments.get((pid, role))
            offset = decimal_value(adjustment["value"], 2) if adjustment is not None else 0
            value = float(max(-1, min(1, decimal_value(automatic) + offset)))
            fields[role] = value
            roles[role] = {
                "value": value,
                "automatic": automatic,
                "adjustment": float(offset),
                "updated_at": adjustment["updated_at"] if adjustment else None,
                "likes": counts["up"],
                "dislikes": counts["down"],
            }
        known = [v for v in owned[pid] if v is not None]
        fields["collection_song_count"] = len(owned[pid])
        fields["average_plays_per_song"] = sum(known) / len(known) if known else None
        name = people.get(str(pid))
        if name is None:
            name = next(r["name"] for (p, _), r in adjustments.items() if p == pid)
        artists[name] = fields
        details[pid] = {
            "person_id": pid,
            "name": name,
            "roles": roles,
            "collection_song_count": fields["collection_song_count"],
            "average_plays_per_song": fields["average_plays_per_song"],
            "provenance": provenance[pid],
        }
    return {
        "input": {"artists": artists},
        "people": details,
        "coverage": {
            "status": "frozen" if snapshot else "not_refreshed",
            "recordings": len(rows),
            "artists": len(artists),
            "review_conflicts": (snapshot or {}).get("review_conflicts", 0),
        },
    }


def shared(snapshot, adjustments=(), excluded=()):
    return StructuredInput(INSTRUCTIONS, profile(snapshot, adjustments, excluded)["input"])


def question(corpus, track_id):
    roles = candidate(corpus, track_id)

    def names(role):
        return "; ".join(sorted({corpus.people[p] for p in roles[role]})) or "none"

    return Question(
        f"fit_{track_id}",
        "Should this song be recommended to this owner based on who produced it and selected it?"
        f"\nProducers: {names('producer')}\nSelectors: {names('selector')}",
    )
