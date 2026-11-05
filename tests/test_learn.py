import math
import random

import pytest

from crate_digger.ranking.learn import fit_bounded, sigmoid


@pytest.mark.parametrize("held", [None, *range(9)])
def test_sparse_correlated_reviews_converge_with_and_without_each_example(held):
    # A sparse, correlated review matrix with an initially overconfident fit feature.
    # Keep these sparse regressions on the bounded learner used by production.
    rows = [
        [5.687, 1.386, 2.079, 1.609, 0, 2.091],
        [4.682, 1.099, 2.303, 3.434, 0, 2.442],
        [6.217, 1.099, 2.303, 3.219, 0, 2.587],
        [4.920, 1.386, 2.398, 2.303, 0, 2.091],
        [1.609, 0.693, 1.609, 1.609, 0, 1.208],
        [3.091, 0.693, 1.609, 1.792, 0, 2.314],
        [4.382, 0.693, 1.609, 1.792, 0, 1.992],
        [3.178, 0.693, 1.609, 0, 0, 2.197],
        [5.263, 1.099, 1.609, 2.079, 0, 1.658],
    ]
    labels = [1, 0, 0, 0, 0, 0, 0, 1, 1]
    weights = [1, 1, 0.3, 0.3, 0.3, 1, 0.3, 1, 1]
    keep = [i for i in range(len(rows)) if i != held]
    prior = [0, 0, 0, 0, 0, 1]
    bias, coefficients = fit_bounded(
        [rows[i] for i in keep],
        [labels[i] for i in keep],
        [weights[i] for i in keep],
        prior=prior,
        bounds=[(-math.inf, math.inf)] * len(prior),
        offsets=[0.0] * len(keep),
    )

    # Independent first-order optimality check for the convex penalised objective.
    gradients = [bias, *[c - p for c, p in zip(coefficients, prior, strict=True)]]
    for i in keep:
        score = bias + sum(c * x for c, x in zip(coefficients, rows[i], strict=True))
        residual = weights[i] * (sigmoid(score) - labels[i])
        for j, value in enumerate([1, *rows[i]]):
            gradients[j] += residual * value
    assert all(math.isfinite(value) for value in [bias, *coefficients])
    assert max(abs(g) for g in gradients) < 1e-7


def test_unconverged_model_is_not_returned():
    with pytest.raises(ValueError, match="did not converge"):
        fit_bounded([[0], [1]], [0, 1], [1, 1], [0], [(-math.inf, math.inf)], [0, 0], iterations=0)


def test_correlated_small_samples_converge_despite_loss_rounding():
    rng = random.Random(241019)
    for case in range(200):
        count = rng.randint(6, 50)
        rows = []
        for _ in range(count):
            popularity = rng.uniform(0, 9)
            rows.append(
                [
                    popularity,
                    rng.uniform(0, 2),
                    rng.uniform(0, 3),
                    popularity * 0.4 + rng.uniform(0, 1),
                    0,
                    rng.uniform(-3.9, 3.9),
                ]
            )
        labels = [0] * 3 + [1] * 3 + [rng.randrange(2) for _ in range(count - 6)]
        rng.shuffle(labels)
        weights = [rng.choice([0.3, 1.0]) if y == 0 else 1.0 for y in labels]
        prior = [0, 0, 0, 0, 0, 1]
        bias, coefficients = fit_bounded(
            rows, labels, weights, prior, [(-math.inf, math.inf)] * len(prior), [0.0] * count
        )

        gradients = [bias, *[c - p for c, p in zip(coefficients, prior, strict=True)]]
        for row, label, weight in zip(rows, labels, weights, strict=True):
            score = bias + sum(c * x for c, x in zip(coefficients, row, strict=True))
            residual = weight * (sigmoid(score) - label)
            for j, value in enumerate([1, *row]):
                gradients[j] += residual * value
        assert all(math.isfinite(value) for value in [bias, *coefficients]), case
        assert max(abs(g) for g in gradients) < 1e-7, case


def test_constrained_fits_satisfy_independent_optimality_checks():
    rng = random.Random(20261019)
    for case in range(50):
        n = rng.randint(6, 40)
        rows = [[rng.random(), rng.random(), rng.uniform(-3.9, 3.9)] for _ in range(n)]
        labels = [rng.randrange(2) for _ in rows]
        weights = [rng.choice([0.0, 0.3, 1.0]) for _ in rows]
        offsets = [rng.uniform(-2, 2) for _ in rows]
        prior = [0, 0, 1]
        limits = [(-0.5, 0.5), (0, math.inf), (0, math.inf)]
        bias, coefficients = fit_bounded(rows, labels, weights, prior, limits, offsets)
        gradients = [bias, *[c - p for c, p in zip(coefficients, prior, strict=True)]]
        for row, y, w, offset in zip(rows, labels, weights, offsets, strict=True):
            residual = w * (
                sigmoid(offset + bias + sum(c * x for c, x in zip(coefficients, row, strict=True)))
                - y
            )
            for j, x in enumerate([1, *row]):
                gradients[j] += residual * x
        for value, g, (low, high) in zip(
            [bias, *coefficients], gradients, [(-math.inf, math.inf), *limits], strict=True
        ):
            assert math.isfinite(value) and low <= value <= high, case
            if value == low:
                assert g >= -1e-7, case
            elif value == high:
                assert g <= 1e-7, case
            else:
                assert abs(g) < 1e-7, case
        reverse = fit_bounded(rows[::-1], labels[::-1], weights[::-1], prior, limits, offsets[::-1])
        assert reverse[0] == pytest.approx(bias, abs=1e-7)
        assert reverse[1] == pytest.approx(coefficients, abs=1e-7)


def test_constrained_fit_rejects_unconverged_solution_and_handles_zero_limit():
    args = ([[0], [1]], [0, 1], [1, 1], [0], [(0, 0)], [0, 0])
    assert fit_bounded(*args) == (0.0, [0.0])
    with pytest.raises(ValueError, match="did not converge"):
        fit_bounded(*args, iterations=0)
