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

    Backtracking keeps Newton steps from increasing the penalised loss. Return only a
    converged (bias, weights); callers must not persist an unconverged fit.
    """
    dims = len(rows[0]) if rows else len(prior or [])
    prior = list(prior or [0.0] * dims)
    theta = [0.0, *prior]

    def loss(parameters: list[float]) -> float:
        total = 0.5 * l2 * sum((t - p) ** 2 for t, p in zip(parameters[1:], prior, strict=True))
        for row, label, weight in zip(rows, labels, weights, strict=True):
            z = parameters[0] + sum(t * x for t, x in zip(parameters[1:], row, strict=True))
            total += weight * (max(z, 0.0) + math.log1p(math.exp(-abs(z))) - label * z)
        return total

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
        if not all(math.isfinite(value) for value in gradient):
            raise ValueError("Model training produced a non-finite gradient")
        if max(abs(value) for value in gradient) < 1e-7:
            return theta[0], theta[1:]
        step = _solve(hessian, gradient)
        current_loss = loss(theta)
        # Near the optimum, a valid Newton improvement can be smaller than loss rounding.
        # Allow only machine-level slack; the gradient still has to converge before return.
        loss_roundoff = 8 * math.ulp(current_loss)
        descent = sum(g * s for g, s in zip(gradient, step, strict=True))
        scale = 1.0
        for _ in range(40):
            candidate = [t - scale * s for t, s in zip(theta, step, strict=True)]
            candidate_loss = loss(candidate)
            if (
                math.isfinite(candidate_loss)
                and candidate_loss <= current_loss - 1e-4 * scale * descent + loss_roundoff
            ):
                theta = candidate
                break
            scale *= 0.5
        else:
            raise ValueError("Model training could not find a decreasing step")
    raise ValueError("Model training did not converge; previous model retained")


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
