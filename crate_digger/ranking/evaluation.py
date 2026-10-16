"""Evaluation gate: do the judge's fit answers separate liked from disliked tracks better?"""

from __future__ import annotations

from crate_digger.app.progress import Progress
from crate_digger.db.outcomes import metrics
from crate_digger.judging.judge import Judge
from crate_digger.ranking.learn import auc, fit_logistic
from crate_digger.ranking.scorer import Ranker, fit_feature


def _loo_predictions(
    rows: list[list[float]], labels: list[float], weights: list[float]
) -> list[float]:
    predictions = []
    for held in range(len(rows)):
        keep = [i for i in range(len(rows)) if i != held]
        bias, coefs = fit_logistic(
            [rows[i] for i in keep], [labels[i] for i in keep], [weights[i] for i in keep]
        )
        predictions.append(bias + sum(c * v for c, v in zip(coefs, rows[held], strict=True)))
    return predictions


def evaluate(
    ranker: Ranker,
    judge: Judge | None = None,
    progress: Progress | None = None,
) -> dict:
    """Per-signal AUC and leave-one-out model AUC, with and without dismissed tracks.

    ranker supplies the facts and features; build it without a judge so `judge` alone decides
    whether fit is evaluated.
    """
    code_signals = (*ranker.corpus.feature_names, "producer_pref", "dj_pref")
    models = {"code_only": code_signals, "code_plus_fit": (*code_signals, "fit")}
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
                    [signals[t][name] for t, _, _ in present],  # type: ignore[misc]
                    [y for _, y, _ in present],
                    [w for _, _, w in present],
                )
            )
            entry[f"n_{subset}"] = len(present)
        report_signals.append(entry)

    report_models = []
    for model, features in models.items():
        if "fit" in features and not judge:
            continue
        entry = {"model": model, "features": list(features)}
        if progress:
            progress("eval_model", {"model": model, "reviews": len(labelled)})
        for subset, items in subsets.items():
            rows = [[signals[t][f] or 0.0 for f in features] for t, _, _ in items]
            labels = [y for _, y, _ in items]
            weights = [w for _, _, w in items]
            predictions = _loo_predictions(rows, labels, weights)
            entry[f"loo_auc_{subset}"] = _round(auc(predictions, labels, weights))
        report_models.append(entry)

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
        "queue_reviews": queue_reviews,
        "fit_coverage": sum(1 for t in track_ids if signals[t]["fit"] is not None),
        "spend": judge.spend() if judge else None,
    }


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 3)
