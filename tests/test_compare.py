"""Tests for the ``persianeval compare`` head-to-head command."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from persianeval.cli import app
from persianeval.harness.results import ItemResult, RunResult, save_json, utc_now_iso

runner = CliRunner()


def write_run(
    tmp_path: Path,
    model: str,
    task: str,
    scores: list[float],
    *,
    item_ids: list[str] | None = None,
    pass_threshold: float = 1.0,
) -> Path:
    """Persist one run result with explicit per-item scores."""
    ids = item_ids or [f"{task}-{i:04d}" for i in range(len(scores))]
    items = [
        ItemResult(
            id=item_id,
            score=score,
            passed=score >= pass_threshold,
            response="r",
            expected="e",
            scorer="exact",
        )
        for item_id, score in zip(ids, scores, strict=True)
    ]
    accuracy = sum(item.passed for item in items) / len(items)
    result = RunResult(
        run_id="abc123",
        task=task,
        model=model,
        provider="dummy",
        seed=202648,
        temperature=0.0,
        max_tokens=64,
        concurrency=1,
        started_at=utc_now_iso(),
        finished_at=utc_now_iso(),
        n_items=len(items),
        metrics={"accuracy": accuracy, "mean_score": sum(scores) / len(scores)},
        items=items,
    )
    return save_json(result, tmp_path / f"{task}__{model.replace(':', '-')}.json")


def test_compare_reports_paired_difference(tmp_path: Path) -> None:
    write_run(tmp_path, "model-a", "reasoning", [1.0] * 8 + [0.0] * 2)
    write_run(tmp_path, "model-b", "reasoning", [1.0] * 4 + [0.0] * 6)
    result = runner.invoke(
        app, ["compare", "model-a", "model-b", "--results-dir", str(tmp_path), "--resamples", "500"]
    )
    assert result.exit_code == 0, result.output
    assert "OVERALL" in result.output
    assert "reasoning" in result.output
    assert "+40.0" in result.output  # 80 - 40
    assert "p(perm)" in result.output


def test_compare_identical_models_show_zero_delta(tmp_path: Path) -> None:
    write_run(tmp_path, "model-a", "reasoning", [1.0] * 8 + [0.0] * 2)
    write_run(tmp_path, "model-b", "reasoning", [1.0] * 8 + [0.0] * 2)
    result = runner.invoke(
        app, ["compare", "model-a", "model-b", "--results-dir", str(tmp_path), "--resamples", "500"]
    )
    assert result.exit_code == 0, result.output
    assert " +0.0" in result.output
    assert "1.000" in result.output  # identical vectors -> p = 1.0


def test_compare_rejects_unknown_model(tmp_path: Path) -> None:
    write_run(tmp_path, "model-a", "reasoning", [1.0] * 5)
    result = runner.invoke(app, ["compare", "model-a", "ghost", "--results-dir", str(tmp_path)])
    assert result.exit_code == 2
    assert "ghost" in result.output


def test_compare_rejects_same_model(tmp_path: Path) -> None:
    result = runner.invoke(app, ["compare", "x", "x", "--results-dir", str(tmp_path)])
    assert result.exit_code == 2


def test_compare_rejects_disjoint_tasks(tmp_path: Path) -> None:
    write_run(tmp_path, "model-a", "reasoning", [1.0] * 5)
    write_run(tmp_path, "model-b", "spelling", [1.0] * 5)
    result = runner.invoke(app, ["compare", "model-a", "model-b", "--results-dir", str(tmp_path)])
    assert result.exit_code == 2
    assert "share no task" in result.output


def test_compare_pairs_by_item_id_and_skips_disjoint_ids(tmp_path: Path) -> None:
    write_run(tmp_path, "model-a", "reasoning", [1.0] * 4, item_ids=[f"r{i}" for i in range(4)])
    write_run(tmp_path, "model-b", "reasoning", [0.0] * 4, item_ids=[f"z{i}" for i in range(4)])
    result = runner.invoke(app, ["compare", "model-a", "model-b", "--results-dir", str(tmp_path)])
    assert result.exit_code == 2
    assert "no task with shared item ids" in result.output


def test_compare_metric_changes_the_statistic_not_the_pairing(tmp_path: Path) -> None:
    # b overlaps on only the first two IDs. The unpaired item of a must not count.
    write_run(tmp_path, "a", "translation_fa_en", [0.9, 0.6, 0.0], pass_threshold=0.75)
    write_run(tmp_path, "b", "translation_fa_en", [0.6, 0.5], pass_threshold=0.75)
    args = ["compare", "a", "b", "--results-dir", str(tmp_path), "--resamples", "200"]
    for options, metric, delta in [
        ([], "mean-score", "+20.0"),
        (["--metric", "mean-score"], "mean-score", "+20.0"),
        (["--metric", "accuracy"], "accuracy", "+50.0"),
    ]:
        outcome = runner.invoke(app, args + options)
        assert outcome.exit_code == 0, outcome.output
        assert f"metric: {metric}" in outcome.output
        task_line = next(line for line in outcome.output.splitlines() if line.startswith("translation_fa_en"))
        overall_line = next(line for line in outcome.output.splitlines() if line.startswith("OVERALL"))
        assert task_line.split()[1] == "2"
        assert delta in task_line and delta in overall_line


def test_compare_rejects_unknown_metric(tmp_path: Path) -> None:
    outcome = runner.invoke(app, ["compare", "a", "b", "--results-dir", str(tmp_path), "--metric", "median"])
    assert outcome.exit_code == 2
    assert "accuracy" in outcome.output and "mean-score" in outcome.output
