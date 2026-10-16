"""Record exact successful-find evidence without changing selection or learning."""

from crate_digger.db import outcomes
from crate_digger.db.judgements import MISSING
from crate_digger.judging.questions import FIT
from crate_digger.ranking.cards import evidence_card


def assessments(ranker) -> None:
    if ranker.judge is None:
        return
    with ranker.db.connect() as conn:
        for t in ranker.corpus.candidates():
            if ranker.score(t).excluded or t in ranker.corpus.review_labels:
                continue
            evidence = evidence_card(ranker.corpus, t)
            if evidence is None:
                continue
            key = ranker.judge.input_hash(FIT, f"{ranker.taste(t)}\n\n{evidence}")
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
    evidence = evidence_card(ranker.corpus, t)
    if evidence is None:
        return "current_input_unavailable"
    key = ranker.judge.input_hash(FIT, f"{ranker.taste(t)}\n\n{evidence}")
    return (
        "current_exact_assessment"
        if key == event["basis"]["input_hash"]
        else "superseded_assessment_input"
    )
