"""Small, dependency-free logistic regression and AUC for learning weights from reviews."""

from __future__ import annotations

import math
from collections.abc import Sequence


def sigmoid(value: float) -> float:
    if value >= 0:
        return 1 / (1 + math.exp(-value))
    exp = math.exp(value)
    return exp / (1 + exp)


def auc(scores: Sequence[float], labels: Sequence[float], weights: Sequence[float]) -> float | None:
    """Weighted probability that a random positive outranks a random negative (ties count half)."""
    positives = [(s, w) for s, y, w in zip(scores, labels, weights, strict=True) if y >= 0.5]
    negatives = [(s, w) for s, y, w in zip(scores, labels, weights, strict=True) if y < 0.5]
    total = sum(w for _, w in positives) * sum(w for _, w in negatives)
    if not total:
        return None
    wins = 0.0
    for pos_score, pos_weight in positives:
        for neg_score, neg_weight in negatives:
            if pos_score > neg_score:
                wins += pos_weight * neg_weight
            elif pos_score == neg_score:
                wins += 0.5 * pos_weight * neg_weight
    return wins / total


def fit_bounded(
    rows: Sequence[Sequence[float]],
    labels: Sequence[float],
    weights: Sequence[float],
    prior: Sequence[float],
    bounds: Sequence[tuple[float, float]],
    offsets: Sequence[float],
    iterations: int = 1000,
) -> tuple[float, list[float]]:
    """Box-constrained logistic fit, with unit L2 shrinkage on weights AND intercept.

    Fixed score adjustments enter as offsets, never as coefficients to relearn. Coordinate
    Newton steps use backtracking; projected gradients certify convergence at boundaries.
    """
    centres = [0.0, *prior]
    limits = [(-math.inf, math.inf), *bounds]
    theta = [min(high, max(low, p)) for p, (low, high) in zip(centres, limits, strict=True)]
    xs = [[1.0, *row] for row in rows]
    z = [
        o + sum(t * x for t, x in zip(theta, row, strict=True))
        for row, o in zip(xs, offsets, strict=True)
    ]

    def loss(parameters, scores):
        return 0.5 * sum((t - p) ** 2 for t, p in zip(parameters, centres, strict=True)) + sum(
            w * (max(s, 0.0) + math.log1p(math.exp(-abs(s))) - y * s)
            for s, y, w in zip(scores, labels, weights, strict=True)
        )

    def derivative(j):
        probabilities = [sigmoid(s) for s in z]
        gradient = (
            theta[j]
            - centres[j]
            + sum(
                w * (p - y) * x[j]
                for x, y, w, p in zip(xs, labels, weights, probabilities, strict=True)
            )
        )
        curvature = 1.0 + sum(
            w * p * (1 - p) * x[j] ** 2 for x, w, p in zip(xs, weights, probabilities, strict=True)
        )
        return gradient, curvature

    for _ in range(iterations):
        for j, (low, high) in enumerate(limits):
            g, h = derivative(j)
            delta = min(high, max(low, theta[j] - g / h)) - theta[j]
            if delta == 0:
                continue
            current = loss(theta, z)
            for _ in range(40):
                proposed = theta[:]
                proposed[j] += delta
                scores = [s + delta * x[j] for s, x in zip(z, xs, strict=True)]
                if loss(proposed, scores) <= current + 1e-4 * g * delta + 8 * math.ulp(current):
                    theta, z = proposed, scores
                    break
                delta *= 0.5
            else:
                raise ValueError("Constrained model training could not find a decreasing step")
        residual = max(
            abs(theta[j] - min(high, max(low, theta[j] - derivative(j)[0])))
            for j, (low, high) in enumerate(limits)
        )
        if not all(math.isfinite(t) for t in theta):
            raise ValueError("Constrained model training produced non-finite weights")
        if residual < 1e-7:
            return theta[0], theta[1:]
    raise ValueError("Constrained model training did not converge; previous model retained")
