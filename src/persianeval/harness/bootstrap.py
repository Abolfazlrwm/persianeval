"""Deterministic bootstrap confidence intervals and permutation tests.

The weekly protocol evaluates 20 items per task (ADR 0003), so a headline
like ``82.5`` carries real sampling noise. Every score published on the
leaderboard therefore ships with a 95% percentile-bootstrap confidence
interval computed from the per-item scores, and ``persianeval compare``
adds a paired sign-flip permutation test for model-vs-model differences.

Everything here is seeded and re-runnable: the same inputs and seed always
produce bit-identical intervals, which is what a benchmark that advertises
reproducibility should publish. Pure ``random.Random`` — no NumPy — keeps
the dependency tree honest; the vectors are small (tens of items), so the
cost of the Python loop is negligible.
"""

from __future__ import annotations

import math
import random
import zlib
from collections.abc import Mapping, Sequence
from typing import Final

#: Default resample count. 10k keeps the percentile estimates stable to the
#: first decimal digit at n=20 while staying fast in pure Python.
DEFAULT_RESAMPLES: Final[int] = 10_000

#: Default confidence level published on the leaderboard.
DEFAULT_LEVEL: Final[float] = 0.95


def stable_seed(text: str) -> int:
    """Return a stable 32-bit RNG seed derived from ``text`` (crc32).

    Bootstrap intervals and permutation p-values must be reproducible
    across regenerations of the page, so the RNG seed is a pure function
    of a label such as ``"glm-4-plus|reasoning"`` rather than of
    wall-clock time.
    """
    return zlib.crc32(text.encode("utf-8"))


def _validate(scores: Sequence[float], *, name: str) -> list[float]:
    """Copy and sanity-check a score vector."""
    values = [float(s) for s in scores]
    if not values:
        msg = f"{name} must not be empty"
        raise ValueError(msg)
    return values


def _percentile_bounds(means: Sequence[float], level: float) -> tuple[float, float]:
    """Nearest-rank percentile bounds of the resampled means."""
    ordered = sorted(means)
    tail = (1.0 - level) / 2.0
    low_index = min(len(ordered) - 1, max(0, round(tail * (len(ordered) - 1))))
    high_index = min(len(ordered) - 1, max(0, round((1.0 - tail) * (len(ordered) - 1))))
    return ordered[low_index], ordered[high_index]


def bootstrap_ci(
    scores: Sequence[float],
    *,
    n_resamples: int = DEFAULT_RESAMPLES,
    level: float = DEFAULT_LEVEL,
    seed: int = 0,
) -> tuple[float, float]:
    """Percentile-bootstrap CI for the mean of one score vector.

    Args:
        scores: Per-item scores (binary exact-match or fractional judge
            scores alike).
        n_resamples: Number of bootstrap resamples.
        level: Confidence level in (0, 1).
        seed: RNG seed for the resampler — fixed seeds make the published
            interval reproducible byte-for-byte.

    Returns:
        ``(low, high)`` bounds of the confidence interval for the mean.
        For a constant vector the interval degenerates to ``(mean, mean)``.

    Raises:
        ValueError: If ``scores`` is empty or ``level``/``n_resamples`` are
            out of range.
    """
    if not 0.0 < level < 1.0:
        msg = f"level must be in (0, 1), got {level}"
        raise ValueError(msg)
    if n_resamples < 1:
        msg = f"n_resamples must be >= 1, got {n_resamples}"
        raise ValueError(msg)
    values = _validate(scores, name="scores")
    n = len(values)
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(n_resamples):
        total = 0.0
        for _ in range(n):
            total += values[rng.randrange(n)]
        means.append(total / n)
    return _percentile_bounds(means, level)


def bootstrap_ci_stratified(
    vectors: Mapping[str, Sequence[float]],
    *,
    n_resamples: int = DEFAULT_RESAMPLES,
    level: float = DEFAULT_LEVEL,
    seed: int = 0,
) -> tuple[float, float]:
    """Percentile-bootstrap CI for the unweighted mean of per-task means.

    Used for the overall leaderboard score: the headline number is the mean
    of per-task accuracies, so the CI must resample items *within* each
    task (stratified bootstrap) instead of pooling items across tasks,
    which would let a task with more items dominate the interval.

    Args:
        vectors: Mapping of task name to that task's per-item scores.
        n_resamples: Number of bootstrap resamples.
        level: Confidence level in (0, 1).
        seed: RNG seed (a single seed drives all tasks deterministically).

    Returns:
        ``(low, high)`` bounds for the mean over tasks of the per-task means.

    Raises:
        ValueError: If ``vectors`` is empty or any vector inside is empty.
    """
    if not vectors:
        msg = "vectors must not be empty"
        raise ValueError(msg)
    if not 0.0 < level < 1.0:
        msg = f"level must be in (0, 1), got {level}"
        raise ValueError(msg)
    if n_resamples < 1:
        msg = f"n_resamples must be >= 1, got {n_resamples}"
        raise ValueError(msg)
    tasks = {name: _validate(vector, name=f"vectors[{name!r}]") for name, vector in vectors.items()}
    lengths = {name: len(vector) for name, vector in tasks.items()}
    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(n_resamples):
        total = 0.0
        for name, vector in tasks.items():
            n = lengths[name]
            task_total = 0.0
            for _ in range(n):
                task_total += vector[rng.randrange(n)]
            total += task_total / n
        means.append(total / len(tasks))
    return _percentile_bounds(means, level)


def _paired_diffs(scores_a: Sequence[float], scores_b: Sequence[float]) -> list[float]:
    """Element-wise difference of two aligned score vectors."""
    vector_a = _validate(scores_a, name="scores_a")
    vector_b = _validate(scores_b, name="scores_b")
    if len(vector_a) != len(vector_b):
        msg = f"paired vectors must have equal length, got {len(vector_a)} and {len(vector_b)}"
        raise ValueError(msg)
    return [a - b for a, b in zip(vector_a, vector_b, strict=True)]


def permutation_paired_p(
    scores_a: Sequence[float],
    scores_b: Sequence[float],
    *,
    n_permutations: int = DEFAULT_RESAMPLES,
    seed: int = 0,
) -> float:
    """Two-sided paired sign-flip permutation test for ``mean(A) - mean(B)``.

    Exact tests are infeasible at n=20 (2^20 flips), so the p-value is
    estimated by random sign flips with a fixed seed — deterministic like
    everything else in this module. For 20 paired items the resolution of
    the estimate is fine enough to separate p < 0.05 from p > 0.05.

    Args:
        scores_a: Per-item scores of model A (same items, same order as B).
        scores_b: Per-item scores of model B.
        n_permutations: Number of random sign flips (plus the observed one).
        seed: RNG seed.

    Returns:
        Estimated two-sided p-value in [0, 1]; exactly 1.0 when every
        paired difference is zero.
    """
    diffs = _paired_diffs(scores_a, scores_b)
    observed = math.fsum(diffs) / len(diffs)
    if observed == 0.0:
        return 1.0
    rng = random.Random(seed)
    hits = 0
    for _ in range(n_permutations):
        total = 0.0
        for diff in diffs:
            total += diff if rng.random() < 0.5 else -diff
        if abs(total / len(diffs)) >= abs(observed):
            hits += 1
    return (hits + 1) / (n_permutations + 1)


def permutation_paired_p_stratified(
    diffs_by_task: Mapping[str, Sequence[float]],
    *,
    n_permutations: int = DEFAULT_RESAMPLES,
    seed: int = 0,
) -> float:
    """Stratified sign-flip permutation p for the overall paired difference.

    The observed statistic is the mean over tasks of the per-task paired
    mean difference; each permutation flips the sign of every paired
    difference and recomputes that statistic.

    Args:
        diffs_by_task: Mapping of task name to per-item ``A - B`` differences.
        n_permutations: Number of random sign flips.
        seed: RNG seed.

    Returns:
        Estimated two-sided p-value in [0, 1].
    """
    if not diffs_by_task:
        msg = "diffs_by_task must not be empty"
        raise ValueError(msg)
    tasks = {name: _validate(d, name=f"diffs_by_task[{name!r}]") for name, d in diffs_by_task.items()}
    task_means = [math.fsum(d) / len(d) for d in tasks.values()]
    observed = math.fsum(task_means) / len(task_means)
    if observed == 0.0:
        return 1.0
    rng = random.Random(seed)
    lengths = [len(d) for d in tasks.values()]
    hits = 0
    for _ in range(n_permutations):
        total = 0.0
        for diffs, n in zip(tasks.values(), lengths, strict=True):
            task_total = 0.0
            for diff in diffs:
                task_total += diff if rng.random() < 0.5 else -diff
            total += task_total / n
        if abs(total / len(tasks)) >= abs(observed):
            hits += 1
    return (hits + 1) / (n_permutations + 1)


def significance_marker(p: float) -> str:
    """Return the conventional star marker for a two-sided p-value."""
    if p < 0.001:
        return "***"
    if p < 0.01:
        return "**"
    if p < 0.05:
        return "*"
    return ""
