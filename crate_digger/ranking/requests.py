"""Independent track questions sharing frozen taste evidence."""

from dataclasses import replace

from crate_digger.judging.questions import ACTIVITY_FIT
from crate_digger.ranking import artists
from crate_digger.ranking.cards import assessment_card

TRACKS_PER_REQUEST = 200


def fit_requests(ranker, track_ids):
    artist = ranker.settings.taste_model == "artist"
    snapshot = ranker._artist_snapshot if artist else ranker._activity_snapshot
    represented = {m for r in (snapshot or {}).get("recordings", []) for m in r["members"]}
    shared = []
    separate = []
    for t in sorted(set(track_ids)):
        if represented.intersection(ranker.corpus.identity.members(t)):
            separate.append([t])
        else:
            shared.append(t)
    groups = [shared[i : i + TRACKS_PER_REQUEST] for i in range(0, len(shared), TRACKS_PER_REQUEST)]
    for group in groups + separate:
        if artist:
            yield (
                group,
                ranker.taste(group[0] if group in separate else None),
                [artists.question(ranker.corpus, t) for t in group],
            )
            continue
        cards = {t: assessment_card(ranker.corpus, t, complete=True) for t in group}
        targets = [t for t in group if cards[t] is not None]
        if not targets:
            continue
        prefix = ranker.taste(
            group[0] if represented.intersection(ranker.corpus.identity.members(group[0])) else None
        )
        # Candidate facts belong to their question, so changing batch membership cannot
        # change another track's evidence or its exact-input cache key.
        text = prefix + "\n\nCandidate evidence:\nSee each question's target evidence."
        questions = [
            replace(
                ACTIVITY_FIT,
                name=f"fit_{t}",
                instructions=ACTIVITY_FIT.instructions + "\n" + cards[t],
            )
            for t in targets
        ]
        yield targets, text, questions
