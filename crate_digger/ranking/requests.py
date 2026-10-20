"""Independent track questions sharing the full frozen collection context."""

from dataclasses import replace

from crate_digger.judging.questions import ACTIVITY_FIT
from crate_digger.ranking.cards import assessment_card

TRACKS_PER_REQUEST = 200


def fit_requests(ranker, track_ids):
    represented = {
        m for r in (ranker._activity_snapshot or {}).get("recordings", []) for m in r["members"]
    }
    shared = []
    separate = []
    for t in sorted(set(track_ids)):
        if represented.intersection(ranker.corpus.identity.members(t)):
            separate.append([t])
        else:
            shared.append(t)
    groups = [shared[i : i + TRACKS_PER_REQUEST] for i in range(0, len(shared), TRACKS_PER_REQUEST)]
    for group in groups + separate:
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
