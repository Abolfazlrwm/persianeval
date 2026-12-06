"""Tests for the per-run error-analysis report and the `report` CLI command."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from persianeval.cli import app
from persianeval.harness.report import UNKNOWN_ITEM, build_report, format_report
from persianeval.harness.results import ItemResult, RunResult, save_json, utc_now_iso
from persianeval.tasks import get_task

runner = CliRunner()


def _result(task_name: str, n: int, *, wrong_every: int = 2) -> RunResult:
    samples = sorted(get_task(task_name).load_samples(), key=lambda sample: sample.id)[:n]
    items = [
        ItemResult(
            id=sample.id,
            score=0.0 if index % wrong_every == 0 else 1.0,
            passed=index % wrong_every != 0,
            response="غلط" if index % wrong_every == 0 else sample.expected,
            expected=sample.expected,
            scorer="exact",
        )
        for index, sample in enumerate(samples)
    ]
    return RunResult(
        run_id="r1",
        task=task_name,
        model="m",
        provider="dummy",
        seed=7,
        temperature=0.0,
        max_tokens=16,
        concurrency=1,
        started_at=utc_now_iso(),
        finished_at=utc_now_iso(),
        n_items=len(items),
        items=items,
    )


def test_report_groups_by_auto_detected_key() -> None:
    task = get_task("reasoning")
    report = build_report(_result("reasoning", 40), task)
    assert report.group_by == "family"
    assert sum(group.n for group in report.groups) == 40
    assert report.n_failures == 20
    assert report.accuracy == 0.5
    accuracies = [group.accuracy for group in report.groups]
    assert accuracies == sorted(accuracies)  # weakest first
    assert 0.0 <= report.score_ci[0] <= 0.5 <= report.score_ci[1] <= 1.0


def test_report_honors_explicit_key_and_failure_cap() -> None:
    task = get_task("translation_fa_en")
    report = build_report(_result("translation_fa_en", 12), task, group_by="direction", max_failures=2)
    assert report.group_by == "direction"
    assert {group.key for group in report.groups} <= {"fa2en", "en2fa"}
    assert len(report.failures) == 2
    assert report.n_failures == 6


def test_report_marks_items_outside_the_corpus() -> None:
    result = _result("reasoning", 2)
    result.items[0] = result.items[0].model_copy(update={"id": "reasoning-9999"})
    report = build_report(result, get_task("reasoning"))
    assert any(group.key == UNKNOWN_ITEM for group in report.groups)


def test_format_report_lists_groups_and_failures() -> None:
    text = format_report(build_report(_result("reasoning", 6), get_task("reasoning"), max_failures=1))
    assert "by family (weakest first):" in text
    assert "failures (showing 1 of 3" in text
    assert "expected:" in text and "response:" in text


def test_format_report_all_passed() -> None:
    result = _result("reasoning", 3, wrong_every=10**6)
    result.items[0] = result.items[0].model_copy(
        update={"score": 1.0, "passed": True, "response": result.items[0].expected}
    )
    assert "no failed items." in format_report(build_report(result, get_task("reasoning")))


def test_cli_report_text_and_json(tmp_path: Path) -> None:
    path = save_json(_result("cultural_knowledge", 8), tmp_path / "run.json")
    text_out = runner.invoke(app, ["report", str(path)])
    assert text_out.exit_code == 0, text_out.output
    assert "by category" in text_out.output

    json_out = runner.invoke(app, ["report", str(path), "--json", "--failures", "0"])
    assert json_out.exit_code == 0, json_out.output
    payload = json.loads(json_out.output)
    assert payload["task"] == "cultural_knowledge"
    assert payload["failures"] == []
    assert all("accuracy" in group for group in payload["groups"])


def test_cli_report_rejects_invalid_file(tmp_path: Path) -> None:
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    outcome = runner.invoke(app, ["report", str(path)])
    assert outcome.exit_code == 2
    assert "not a valid RunResult" in outcome.output


def test_cli_report_rejects_unknown_task(tmp_path: Path) -> None:
    result = _result("reasoning", 1).model_copy(update={"task": "no_such_task"})
    path = save_json(result, tmp_path / "run.json")
    outcome = runner.invoke(app, ["report", str(path)])
    assert outcome.exit_code == 2
