"""Independent questions about candidate facts supplied in the shared input."""

import hashlib
from dataclasses import replace

from crate_digger.judging.questions import ACTIVITY_FIT
from crate_digger.ranking import artists
from crate_digger.ranking.cards import assessment_card

TRACKS_PER_REQUEST = 200
CANDIDATE_INPUT_FORMAT = "candidate-batch-input-v1"
CANDIDATE_MARKER = "\n\nCandidate evidence:\n"


def candidate_question(track_id):
    return replace(
        ACTIVITY_FIT,
        name=f"fit_{track_id}",
        instructions=f"Using the supplied taste context and candidate evidence, should recording {track_id} be recommended to this owner? Evaluate this recording independently of other candidates.",
    )


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def fit_requests(ranker, track_ids):
    artist = ranker.settings.taste_model == "artist"
    shared, separate = [], []
    for tid in sorted(set(track_ids)):
        if ranker.assessment_members.intersection(ranker.corpus.identity.members(tid)):
            separate.append([tid])
        else:
            shared.append(tid)
    groups = [shared[i : i + TRACKS_PER_REQUEST] for i in range(0, len(shared), TRACKS_PER_REQUEST)]
    for group in groups + separate:
        prefix = ranker.taste(group[0] if group in separate else None)
        if artist:
            yield group, prefix, [artists.question(ranker.corpus, tid) for tid in group]
            continue
        cards = {tid: assessment_card(ranker.corpus, tid, complete=True) for tid in group}
        targets = [tid for tid in group if cards[tid] is not None]
        if targets:
            yield (
                targets,
                prefix
                + CANDIDATE_MARKER
                + "\n\n".join(card for tid in targets if (card := cards[tid]) is not None),
                [candidate_question(tid) for tid in targets],
            )
