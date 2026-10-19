"""Raw, stable person evidence for source discovery; explicit preference values stay outside."""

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
        taste["activity_context"] = profile(capture(conn, corpus), settings)
    credits = defaultdict(set)
    for t in identity.groups:
        for p, _ in corpus.credits[t]:
            credits[p].add(t)
    lists = defaultdict(list)
    for s in sorted(corpus.source_identity.groups):
        row = corpus.tracklists[s]
        if row["source"] != source:
            continue
        lineup = [corpus.people[p] for p in corpus.curators.get(s, [])]
        entry = {
            "tracklist_id": s,
            "title": row["title"],
            "kind": row["kind"],
            "recorded_at": row["recorded_at"],
            "event": row["event"],
            "lineup": lineup,
            "genres": row["genres"],
            "tracks": sorted({identity.representative[t] for t in corpus.list_tracks[s]}),
        }
        for p in corpus.curators.get(s, []):
            lists[p].append(entry)
    successes = defaultdict(list)
    for row in conn.execute(
        "SELECT * FROM successful_finds WHERE source = ? ORDER BY id", (source,)
    ):
        basis = json.loads(row["basis"])
        s = row["tracklist_id"]
        for p in corpus.curators.get(s, []):
            successes[p].append(
                {
                    "track_id": identity.representative[row["track_id"]],
                    "tracklist_id": s,
                    "observed_at": row["observed_at"],
                    "basis": basis,
                    "current_review": corpus.review_labels.get(
                        identity.representative[row["track_id"]]
                    ),
                }
            )
    cards = {}
    for p in sorted(person_ids):
        related = credits[p] | {t for row in lists[p] for t in row["tracks"]}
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
            "source_tracklists": lists[p],
            "recordings": [tracks[t] for t in sorted(related)],
            "historical_successful_finds": successes[p],
        }
        cards[p] = json.dumps(card, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return json.dumps(taste, ensure_ascii=False, sort_keys=True, separators=(",", ":")), cards
