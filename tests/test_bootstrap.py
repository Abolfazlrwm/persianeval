"""Tests for the deterministic bootstrap / permutation statistics."""

from __future__ import annotations

import math

import pytest

from persianeval.harness.bootstrap import (
    bootstrap_ci,
    bootstrap_ci_stratified,
    permutation_paired_p,
    permutation_paired_p_stratified,
    significance_marker,
)


def test_bootstrap_ci_is_deterministic_for_fixed_seed() -> None:
    scores = [1.0 if i % 3 == 0 else 0.0 for i in range(20)]
    first = bootstrap_ci(scores, n_resamples=2000, seed=7)
    second = bootstrap_ci(scores, n_resamples=2000, seed=7)
    assert first == second


def test_bootstrap_ci_contains_the_sample_mean() -> None:
    scores = [1.0, 0.0, 1.0, 1.0, 0.0, 1.0, 0.0, 0.0, 1.0, 1.0]
    low, high = bootstrap_ci(scores, n_resamples=4000, seed=0)
    mean = math.fsum(scores) / len(scores)
    assert low <= mean <= high


def test_bootstrap_ci_degenerates_for_constant_scores() -> None:
    assert bootstrap_ci([1.0] * 20, n_resamples=500) == (1.0, 1.0)
    assert bootstrap_ci([0.0] * 20, n_resamples=500) == (0.0, 0.0)


def test_bootstrap_ci_widens_with_level() -> None:
    scores = [1.0 if i % 4 == 0 else 0.0 for i in range(20)]
    narrow = bootstrap_ci(scores, n_resamples=4000, level=0.80, seed=3)
    wide = bootstrap_ci(scores, n_resamples=4000, level=0.99, seed=3)
    assert narrow[0] >= wide[0]
    assert narrow[1] <= wide[1]


def test_bootstrap_ci_rejects_empty_and_bad_arguments() -> None:
    with pytest.raises(ValueError, match="empty"):
        bootstrap_ci([])
    with pytest.raises(ValueError, match="level"):
        bootstrap_ci([1.0], level=1.5)
    with pytest.raises(ValueError, match="n_resamples"):
        bootstrap_ci([1.0], n_resamples=0)


def test_bootstrap_ci_stratified_resamples_within_tasks() -> None:
    # Task A is all successes, task B all failures: the mean of task means
    # is 0.5 and a stratified bootstrap cannot move either task mean, so the
    # interval must be degenerate at exactly 0.5.
    vectors = {"a": [1.0] * 20, "b": [0.0] * 20}
    assert bootstrap_ci_stratified(vectors, n_resamples=500) == (0.5, 0.5)


def test_bootstrap_ci_stratified_rejects_empty_inputs() -> None:
    with pytest.raises(ValueError, match="vectors must not be empty"):
        bootstrap_ci_stratified({})
    with pytest.raises(ValueError, match="empty"):
        bootstrap_ci_stratified({"a": []})


def test_permutation_p_is_one_for_identical_models() -> None:
    scores = [1.0, 0.0, 1.0, 1.0, 0.0]
    assert permutation_paired_p(scores, scores, n_permutations=500) == 1.0


def test_permutation_p_is_small_for_separated_models() -> None:
    # A solves everything B fails on every item: no sign flip can reach the
    # observed difference, so the p-value must be its floor (1 / (n + 1)).
    a = [1.0] * 15
    b = [0.0] * 15
    p = permutation_paired_p(a, b, n_permutations=2000)
    assert p <= 1 / 2001


def test_permutation_p_stratified_behaves_like_flat_version() -> None:
    a = {"t1": [1.0] * 10, "t2": [0.0, 1.0] * 5}
    b = {"t1": [0.0] * 10, "t2": [0.0, 0.0] * 5}
    p = permutation_paired_p_stratified(
        {
            task: [x - y for x, y in zip(av, bv, strict=True)]
            for task, (av, bv) in (("t1", (a["t1"], b["t1"])), ("t2", (a["t2"], b["t2"])))
        },
        n_permutations=1000,
    )
    assert p <= 1 / 1001
    with pytest.raises(ValueError, match="must not be empty"):
        permutation_paired_p_stratified({})


def test_permutation_p_rejects_misaligned_vectors() -> None:
    with pytest.raises(ValueError, match="equal length"):
        permutation_paired_p([1.0, 0.0], [1.0])


def test_significance_marker_thresholds() -> None:
    assert significance_marker(0.0001) == "***"
    assert significance_marker(0.005) == "**"
    assert significance_marker(0.04) == "*"
    assert significance_marker(0.06) == ""
    assert significance_marker(1.0) == ""


def _exact_reference_p(diffs: list[float], n_permutations: int, seed: int) -> float:
    """Same RNG stream as permutation_paired_p, but exact decimal arithmetic.

    Scores are decimal quantities (0.7, 0.05, ...), so ties are decided on
    their decimal values, not on their nearest binary floats.
    """
    import random
    from fractions import Fraction

    exact = [Fraction(repr(d)) for d in diffs]
    observed = abs(sum(exact, Fraction(0)) / len(exact))
    rng = random.Random(seed)
    hits = 0
    for _ in range(n_permutations):
        total = sum(((d if rng.random() < 0.5 else -d) for d in exact), Fraction(0))
        if abs(total / len(exact)) >= observed:
            hits += 1
    return (hits + 1) / (n_permutations + 1)


def test_permutation_p_counts_float_ties() -> None:
    """Regression: ties a few ULPs below the fsum-observed value were dropped (p biased low)."""
    import math
    import random

    rng = random.Random(1)
    checked = 0
    while checked < 25:
        n = rng.randint(5, 15)
        diffs = [rng.choice([0.1, 0.2, 0.3, -0.1, 0.7, -1.0, 0.05]) for _ in range(n)]
        naive = 0.0
        for diff in diffs:
            naive += diff
        if math.fsum(diffs) == 0.0 or abs(naive) >= abs(math.fsum(diffs)):
            continue  # only vectors where naive summation undershoots
        checked += 1
        zeros = [0.0] * n
        p = permutation_paired_p(diffs, zeros, n_permutations=400, seed=checked)
        assert p == _exact_reference_p(diffs, 400, checked)


def test_permutation_p_treats_float_noise_as_zero_difference() -> None:
    """0.3 - 0.1 - 0.2 is ~1e-17 in binary floats; the mean difference is still zero."""
    diffs = [0.3, -0.1, -0.2]
    assert permutation_paired_p(diffs, [0.0, 0.0, 0.0], n_permutations=200, seed=3) == 1.0
    assert permutation_paired_p_stratified({"t": diffs}, n_permutations=200, seed=3) == 1.0
