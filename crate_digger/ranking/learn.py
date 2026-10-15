"""Small, dependency-free logistic regression and AUC for learning weights from reviews."""

from __future__ import annotations

import math
from collections.abc import Sequence


def sigmoid(value: float) -> float:
    if value >= 0:
        return 1 / (1 + math.exp(-value))
    exp = math.exp(value)
    return exp / (1 + exp)


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    """Solve a small linear system by Gaussian elimination with partial pivoting."""
    size = len(vector)
    rows = [row[:] + [value] for row, value in zip(matrix, vector, strict=True)]
    for col in range(size):
        pivot = max(range(col, size), key=lambda row: abs(rows[row][col]))
        rows[col], rows[pivot] = rows[pivot], rows[col]
        if abs(rows[col][col]) < 1e-12:
            raise ValueError("singular matrix")
        for row in range(col + 1, size):
            factor = rows[row][col] / rows[col][col]
            for k in range(col, size + 1):
                rows[row][k] -= factor * rows[col][k]
    solution = [0.0] * size
    for row in reversed(range(size)):
        total = sum(rows[row][k] * solution[k] for k in range(row + 1, size))
        solution[row] = (rows[row][size] - total) / rows[row][row]
    return solution


def fit_logistic(
    rows: Sequence[Sequence[float]],
    labels: Sequence[float],
    weights: Sequence[float],
    l2: float = 1.0,
    prior: Sequence[float] | None = None,
    iterations: int = 50,
) -> tuple[float, list[float]]:
    """Weighted logistic regression with an L2 pull towards prior weights (bias unpenalised).

    Returns (bias, weights). With few labels the result stays close to the prior.
    """
    dims = len(rows[0]) if rows else len(prior or [])
    prior = list(prior or [0.0] * dims)
    theta = [0.0, *prior]
    for _ in range(iterations):
        gradient = [0.0] * (dims + 1)
        hessian = [[0.0] * (dims + 1) for _ in range(dims + 1)]
        for row, label, weight in zip(rows, labels, weights, strict=True):
            x = [1.0, *row]
            p = sigmoid(sum(t * v for t, v in zip(theta, x, strict=True)))
            for i in range(dims + 1):
                gradient[i] += weight * (p - label) * x[i]
                for j in range(i, dims + 1):
                    hessian[i][j] += weight * p * (1 - p) * x[i] * x[j]
        for i in range(dims + 1):
            for j in range(i):
                hessian[i][j] = hessian[j][i]
        hessian[0][0] += 1e-6
        for i in range(1, dims + 1):
            gradient[i] += l2 * (theta[i] - prior[i - 1])
            hessian[i][i] += l2
        step = _solve(hessian, gradient)
        theta = [t - s for t, s in zip(theta, step, strict=True)]
        if max(abs(s) for s in step) < 1e-9:
            break
    return theta[0], theta[1:]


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
