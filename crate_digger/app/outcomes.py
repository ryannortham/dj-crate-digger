"""Record exact successful-find evidence without changing selection or learning."""

from crate_digger.db import outcomes
from crate_digger.db.judgements import MISSING
from crate_digger.judging.questions import FIT
from crate_digger.ranking.cards import assessment_card


def _inputs(ranker, track_ids):
    if ranker.settings.taste_model in ("activity", "artist"):
        from crate_digger.ranking.requests import fit_requests

        for targets, text, questions in fit_requests(ranker, track_ids):
            by_name = {q.name: q for q in questions}
            for t in targets:
                yield (
                    t,
                    ranker.judge.input_hash(by_name[f"fit_{t}"], text),
                )
    else:
        for t in track_ids:
            evidence = assessment_card(ranker.corpus, t)
            if evidence is not None:
                yield t, ranker.judge.input_hash(FIT, f"{ranker.taste(t)}\n\n{evidence}")


def assessments(ranker) -> None:
    if ranker.judge is None:
        return
    with ranker.db.connect() as conn:
        for t, key in _inputs(ranker, ranker.corpus.candidates()):
            if ranker.score(t).excluded or t in ranker.corpus.review_labels:
                continue
            value = ranker.db.judgements.get(conn, key)
            if value is MISSING or value is None or value < ranker.settings.search_target_good_fit:
                continue
            outcomes.successful(
                conn,
                ranker.corpus,
                t,
                f"fit:{key}",
                {
                    "type": "assessment",
                    "input_hash": key,
                    "value": value,
                    "threshold": ranker.settings.search_target_good_fit,
                    "model": ranker.judge.backend.model,
                },
            )


def assessment_status(ranker, event: dict) -> str:
    t = event["track_id"]
    key = next((key for _, key in _inputs(ranker, [t])), None)
    if key is None:
        return "current_input_unavailable"
    return (
        "current_exact_assessment"
        if key == event["basis"]["input_hash"]
        else "superseded_assessment_input"
    )
