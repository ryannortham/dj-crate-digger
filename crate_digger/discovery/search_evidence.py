"""Collection and explicit-review evidence for discovery; fetched sets never establish taste."""

from __future__ import annotations

import json
from collections import defaultdict

from crate_digger.ranking.corpus import Corpus
from crate_digger.ranking.taste import capture, profile
from crate_digger.text.recordings import recording_title


def evidence(conn, settings, source: str, person_ids: list[int]) -> tuple[str, dict[int, str]]:
    corpus = Corpus(conn, settings)
    identity = corpus.identity
    tracks = {}
    for t, members in identity.groups.items():
        owned = [corpus.tracks[m] for m in members if corpus.tracks[m]["owned"]]
        if (
            not owned
            and t not in corpus.review_labels
            and not any(row["track_id"] == t for row in corpus.review_conflicts)
        ):
            continue
        tracks[t] = {
            "track_id": t,
            "artist": corpus.tracks[t]["artist"],
            "title": corpus.tracks[t]["title"],
            "versions": list(recording_title(corpus.tracks[t]["title"])[1]),
            "credits": [
                {"person_id": p, "name": corpus.people[p], "role": role}
                for p, role in corpus.credits[t]
            ],
            "owned_copies": [
                {k: row[k] for k in ("id", "play_count", "rating", "date_added", "genre")}
                for row in owned
            ],
            "review": corpus.review_labels.get(t),
            "review_conflict": any(c["track_id"] == t for c in corpus.review_conflicts),
        }
    taste = {
        "owner_notes": settings.notes,
        "owner_search_guidance": settings.search_target_notes,
        "owned_recordings": [v for v in tracks.values() if v["owned_copies"]],
        "explicit_reviews": [v for v in tracks.values() if v["review"] or v["review_conflict"]],
        "unknowns": "Absent reviews are unknown. Collection addition is not a review.",
    }
    if settings.taste_model == "activity":
        snapshot = capture(conn, corpus)
        for row in snapshot["recordings"]:
            row["selectors"] = []
            row["review"] = corpus.review_labels.get(row["track_id"])
        activity = profile(snapshot, settings)
        for row in activity["recordings"]:
            row.pop("selectors", None)
        taste["activity_context"] = activity
    credits = defaultdict(set)
    for t in tracks:
        for p, _ in corpus.credits[t]:
            credits[p].add(t)
    cards = {}
    for p in sorted(person_ids):
        related = credits[p]
        card = {
            "source": source,
            "person_id": p,
            "person": corpus.people[p],
            "credited_recordings": sorted(credits[p]),
            "collection_relationships": [
                {
                    "track_id": t,
                    "roles": sorted(role for person, role in corpus.credits[t] if person == p),
                    "versions": tracks[t]["versions"],
                }
                for t in sorted(credits[p])
                if tracks[t]["owned_copies"]
            ],
            "recordings": [tracks[t] for t in sorted(related)],
        }
        cards[p] = json.dumps(card, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return json.dumps(taste, ensure_ascii=False, sort_keys=True, separators=(",", ":")), cards
