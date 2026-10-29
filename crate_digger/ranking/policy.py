"""The feature transform, constrained fit and promotion gate used by ranking and evaluation."""

from __future__ import annotations

import math
from collections.abc import Sequence
from statistics import mean, stdev

from crate_digger.ranking.learn import auc, fit_bounded

VERSION = "bounded-review-learning-v3-explicit-popularity"
MIN_EACH_CLASS = 3


def scales(values: Sequence[dict[str, float | None]], features: Sequence[str]) -> dict[str, float]:
    """Freeze population 95th percentiles, without using verdicts, as feature units."""
    result = {}
    for name in features:
        present = sorted(float(value) for row in values if (value := row.get(name)) is not None)
        result[name] = max(1.0, present[math.ceil(0.95 * len(present)) - 1]) if present else 1.0
    return result


def bounds(features: Sequence[str]) -> list[tuple[float, float]]:
    result = []
    for name in features:
        if name.startswith("popularity"):
            result.append((0.0, 0.0))
        elif name in ("collection_artist", "cooccurrence", "fit"):
            result.append((0.0, math.inf))
        else:
            result.append((-math.inf, math.inf))
    return result


def assess(rows, labels, weights, offsets, explicit, prior, limits, *, coverage=True) -> dict:
    """Test local weight changes on held-out explicit reviews, conditional on frozen fits.

    Skips retain their small training weight but never count as validation dislikes. This
    evaluates the weight layer, not the upstream judge or generalisation to future music.
    """
    held = [i for i, is_explicit in enumerate(explicit) if is_explicit]
    counts = {"up": sum(labels[i] == 1 for i in held), "down": sum(labels[i] == 0 for i in held)}
    result = {
        "method": "leave-one-out on frozen features",
        "explicit_labels": counts,
        "minimum_each_class": MIN_EACH_CLASS,
        "accepted": False,
    }
    if min(counts.values()) < MIN_EACH_CLASS:
        return result | {"reason": "insufficient_explicit_reviews"}
    if not coverage:
        return result | {"reason": "missing_cached_fit"}

    def predict(bias, coefficients, i):
        return offsets[i] + bias + sum(c * x for c, x in zip(coefficients, rows[i], strict=True))

    baseline = [predict(0.0, prior, i) for i in held]
    predicted = []
    for i in held:
        keep = [j for j in range(len(rows)) if j != i]
        bias, coefficients = fit_bounded(
            [rows[j] for j in keep],
            [labels[j] for j in keep],
            [weights[j] for j in keep],
            prior,
            limits,
            [offsets[j] for j in keep],
        )
        predicted.append(predict(bias, coefficients, i))
    y = [labels[i] for i in held]

    def losses(scores):
        return [
            max(s, 0.0) + math.log1p(math.exp(-abs(s))) - label * s
            for s, label in zip(scores, y, strict=True)
        ]

    baseline_losses, candidate_losses = losses(baseline), losses(predicted)
    gains = [b - c for b, c in zip(baseline_losses, candidate_losses, strict=True)]
    gain, uncertainty = mean(gains), stdev(gains) / math.sqrt(len(gains))
    baseline_auc = auc(baseline, y, [1.0] * len(y))
    candidate_auc = auc(predicted, y, [1.0] * len(y))
    # A small-sample guard, not a significance test: correlated LOO folds do not give a CI.
    accepted = (
        gain > max(uncertainty, 1e-9)
        and candidate_auc is not None
        and baseline_auc is not None
        and candidate_auc >= baseline_auc
    )
    bias, coefficients = fit_bounded(rows, labels, weights, prior, limits, offsets)
    return result | {
        "accepted": accepted,
        "reason": "improved_held_out_reviews" if accepted else "no_reliable_improvement",
        "baseline_log_loss": mean(baseline_losses),
        "candidate_log_loss": mean(candidate_losses),
        "log_loss_gain": gain,
        "gain_standard_error": uncertainty,
        "baseline_auc": baseline_auc,
        "candidate_auc": candidate_auc,
        "candidate": {"bias": bias, "weights": coefficients},
        "predictions": [
            {"row": i, "label": label, "baseline": b, "candidate": c}
            for i, label, b, c in zip(held, y, baseline, predicted, strict=True)
        ],
    }
