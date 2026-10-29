"""Raw signal diagnostics and the same weight-promotion gate used by production training."""

from __future__ import annotations

from crate_digger.app.progress import Progress
from crate_digger.db.outcomes import metrics
from crate_digger.judging.judge import Judge
from crate_digger.ranking.learn import auc
from crate_digger.ranking.scorer import Ranker, fit_feature


def evaluate(
    ranker: Ranker,
    judge: Judge | None = None,
    progress: Progress | None = None,
) -> dict:
    """Per-signal diagnostics and held-out explicit-review validation of local weights.

    ranker supplies the facts and features; build it without a judge so `judge` alone decides
    whether fit is evaluated.
    """
    code_signals = (*ranker.corpus.feature_names, "producer_pref", "dj_pref")
    labelled = ranker.labelled()
    track_ids = [track_id for track_id, _, _ in labelled]
    judged = ranker.judgements(track_ids, judge=judge) if judge else {}

    signals: dict[int, dict[str, float | None]] = {}
    for track_id in track_ids:
        values: dict[str, float | None] = dict(ranker.corpus.features(track_id))
        values["producer_pref"] = ranker.corpus.producer(track_id)[1]
        values["dj_pref"] = ranker.corpus.dj(track_id)[0]
        fit = judged.get(track_id, {}).get("fit")
        values["fit"] = None if fit is None else fit_feature(fit)
        signals[track_id] = values

    subsets = {
        "all": labelled,
        "without_dismissed": [
            item for item in labelled if ranker.corpus.reviews[item[0]] != "dismiss"
        ],
    }
    report_signals = []
    for name in (*code_signals, "fit"):
        entry: dict = {"signal": name}
        for subset, items in subsets.items():
            present = [(t, y, w) for t, y, w in items if signals[t][name] is not None]
            entry[f"auc_{subset}"] = _round(
                auc(
                    [value for t, _, _ in present if (value := signals[t][name]) is not None],
                    [y for _, y, _ in present],
                    [w for _, _, w in present],
                )
            )
            entry[f"n_{subset}"] = len(present)
        report_signals.append(entry)

    if progress:
        progress("eval_model", {"model": "constrained weights", "reviews": len(labelled)})
    validation = ranker.validate_learning(judged)
    report_models = [
        {
            "model": name,
            "features": list(ranker.learned),
            "loo_auc_all": None,  # Skips are not validation dislikes.
            "loo_auc_without_dismissed": _round(validation.get(f"{name}_auc")),
        }
        for name in ("baseline", "candidate")
    ]

    counts = {verdict: 0 for verdict in ("up", "down", "dismiss")}
    for verdict in ranker.corpus.review_labels.values():
        counts[verdict] += 1
    slots = {}
    with ranker.db.connect() as conn:
        for row in conn.execute("SELECT * FROM reviews ORDER BY reviewed_at DESC, track_id DESC"):
            representative = ranker.corpus.identity.representative[row["track_id"]]
            if representative in ranker.corpus.review_labels:
                slots.setdefault(representative, (row["queue_slot"], row["verdict"]))
    queue_reviews = {}
    for slot in ("top", "exploration"):
        verdicts = [v for s, v in slots.values() if s == slot]
        if verdicts:
            queue_reviews[slot] = {
                "reviews": len(verdicts),
                "up_rate": round(verdicts.count("up") / len(verdicts), 3),
            }
    with ranker.db.connect() as conn:
        outcomes = metrics(conn)
    return {
        "outcomes": outcomes,
        "labels": counts,
        "dismissed_weight": ranker.settings.dismissed_weight,
        "signals": report_signals,
        "models": report_models,
        "validation": validation,
        "queue_reviews": queue_reviews,
        "fit_coverage": sum(1 for t in track_ids if signals[t]["fit"] is not None),
        "spend": judge.spend() if judge else None,
    }


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 3)
