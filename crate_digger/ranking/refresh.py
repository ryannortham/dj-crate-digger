"""All new candidates plus a bounded refresh, chosen before the taste context changes."""

import hashlib
import json

from crate_digger.db import assessments
from crate_digger.db.judgements import MISSING
from crate_digger.judging.questions import FIT
from crate_digger.ranking.cards import assessment_card
from crate_digger.ranking.requests import (
    CANDIDATE_INPUT_FORMAT,
    CANDIDATE_MARKER,
    digest,
    fit_requests,
)


def plans(ranker, ids):
    if ranker.settings.taste_model in ("activity", "artist"):
        yield from fit_requests(ranker, ids)
    else:
        for tid in ids:
            evidence = assessment_card(ranker.corpus, tid)
            if evidence:
                yield [tid], f"{ranker.taste(tid)}\n\n{evidence}", [FIT]


def save_exact(ranker, ids, *, only_missing=False):
    if ranker.judge is None:
        return
    context_material = ranker.judge.backend.cache_material(FIT, ranker.taste(None))
    snapshot = ranker.assessment_snapshot or {}
    baseline = {
        "recordings": [
            {k: r[k] for k in ("track_id", "members", "review", "credits", "selectors", "title")}
            for r in snapshot.get("recordings", [])
            if r.get("review") in ("up", "down") and "credits" in r
        ]
    }
    with ranker.db.connect() as conn:
        if only_missing:
            existing = {
                row["track_id"]
                for row in assessments.load(
                    conn, ranker.settings.taste_model, ranker.judge.backend.model
                )
            }
            ids = [tid for tid in ids if tid not in existing]
        for targets, text, questions in plans(ranker, ids):
            context_baseline = baseline
            if ranker.settings.taste_model == "activity":
                context_baseline = baseline | {
                    "request_context": {
                        "format": CANDIDATE_INPUT_FORMAT,
                        "taste": digest(text.split(CANDIDATE_MARKER, 1)[0]),
                        "facts": {
                            str(tid): digest(
                                assessment_card(ranker.corpus, tid, complete=True) or ""
                            )
                            for tid in targets
                        },
                        "questions": {
                            str(tid): ranker.judge.input_hash(question, "")
                            for tid, question in zip(targets, questions, strict=True)
                        },
                    }
                }
            context_id = (
                hashlib.sha256(
                    (
                        context_material
                        + text
                        + json.dumps(context_baseline.get("request_context", {}), sort_keys=True)
                    ).encode()
                ).hexdigest()
                if ranker.settings.taste_model == "activity"
                else hashlib.sha256(context_material.encode()).hexdigest()
            )
            saved = []
            for tid, question in zip(targets, questions, strict=True):
                input_hash = ranker.judge.input_hash(question, text)
                value = ranker.db.judgements.get(conn, input_hash)
                if value is not MISSING and value is not None:
                    assessments.save(
                        conn,
                        tid,
                        ranker.settings.taste_model,
                        ranker.judge.backend.model,
                        input_hash,
                        context_id,
                        context_baseline,
                    )
                    saved.append(tid)
            ranker._retained.update(
                {
                    row["track_id"]: row
                    for row in assessments.load(
                        conn, ranker.settings.taste_model, ranker.judge.backend.model, saved
                    )
                }
            )
        assessments.prune_contexts(conn)


def begin(services):
    ranker = services.ranker(services.judge(offline=True))
    ids = ranker.corpus.candidates()
    # Adopt exact old answers before importing any new facts or rebuilding taste.
    ranker.bounded_context = False
    save_exact(ranker, ids, only_missing=True)
    ranker = services.ranker(services.judge(offline=True))
    judged = ranker.judgements(ids)
    with ranker.db.connect() as conn:
        if not ranker.db.settings.get(conn, "assessment_refresh_initialised", False):
            pending = set(ranker.db.settings.get(conn, "assessment_refresh_pending", []))
            pending.update(
                tid
                for tid in ids
                if judged[tid].get("fit") is None and not ranker.score(tid).excluded
            )
            ranker.db.settings.put(conn, "assessment_refresh_pending", sorted(pending))
            ranker.db.settings.put(conn, "assessment_refresh_initialised", True)
    ranked = [ranker.score(tid, judged[tid]) for tid in ids if judged[tid].get("fit") is not None]
    order = [
        row.track_id
        for row in sorted(ranked, key=lambda row: (-row.score, row.track_id))
        if not row.excluded
    ]
    remaining = set(ids) - set(order)
    remaining = sorted(
        remaining,
        key=lambda tid: (
            -ranker.corpus.features(tid)["collection_artist"],
            -ranker.corpus.features(tid)["cooccurrence"],
            -ranker.score(tid).score,
            tid,
        ),
    )
    return {"before": ids, "order": order + remaining}


def select(ranker, previous):
    eligible = {tid for tid in ranker.corpus.candidates() if not ranker.score(tid).excluded}
    with ranker.db.connect() as conn:
        representative = ranker.corpus.identity.representative
        pending = {
            representative.get(tid, tid)
            for tid in ranker.db.settings.get(conn, "assessment_refresh_pending", [])
        }
        before = {representative.get(tid, tid) for tid in previous["before"]}
        new = eligible.intersection(pending | (eligible - before))
        order = dict.fromkeys(representative.get(tid, tid) for tid in previous["order"])
        old = [tid for tid in order if tid in eligible - new][
            : ranker.settings.assessment_refresh_limit
        ]
        selection = {
            "new": len(new),
            "existing": len(old),
            "limit": ranker.settings.assessment_refresh_limit,
        }
        ranker.db.settings.put(conn, "assessment_refresh_pending", sorted(new))
        ranker.db.settings.put(conn, "assessment_refresh_retry", sorted(new) + old)
        ranker.db.settings.put(
            conn, "assessment_refresh_summary", selection | {"refreshed": 0, "failed": 0}
        )
    return sorted(new) + old, selection


def complete(ranker, selected):
    with ranker.db.connect() as conn:
        pending = ranker.db.settings.get(conn, "assessment_refresh_pending", [])
        ranker.db.settings.put(
            conn,
            "assessment_refresh_pending",
            [tid for tid in pending if tid not in ranker.current_fit_ids],
        )
        failed = sorted(set(selected) - ranker.current_fit_ids)
        ranker.db.settings.put(conn, "assessment_refresh_retry", failed)
        summary = ranker.db.settings.get(conn, "assessment_refresh_summary", {})
        ranker.db.settings.put(
            conn,
            "assessment_refresh_summary",
            summary
            | {
                "refreshed": summary.get("refreshed", 0)
                + len(set(selected).intersection(ranker.current_fit_ids)),
                "failed": len(failed),
            },
        )
    return failed


def assess(ranker, selected):
    """Retry null answers only for this explicit refresh and checkpoint successful batches."""
    if not ranker.judge:
        return []
    clear_nulls(ranker, selected)
    ranker.checkpoint = lambda ids: save_exact(ranker, ids)
    ranker.judgements(selected)
    save_exact(ranker, selected)
    return complete(ranker, selected)


def clear_nulls(ranker, selected):
    if ranker.judge.offline:
        return
    with ranker.db.connect() as conn:
        for _, text, questions in plans(ranker, selected):
            conn.executemany(
                "DELETE FROM judgements WHERE input_hash=? AND value IS NULL",
                [(ranker.judge.input_hash(question, text),) for question in questions],
            )
