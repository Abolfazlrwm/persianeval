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


def test_answer_present_flags_format_misses_only_in_the_final_line() -> None:
    from persianeval.harness.report import _contains_answer

    assert _contains_answer("۸", "محاسبه...\nاین سفر **8 ساعت** طول می‌کشد.", keep_zwnj=False)
    assert _contains_answer("۱۰۰٬۰۰۰", "**بهنام باید ۱۰۰,۰۰۰ تومان بپردازد.**", keep_zwnj=False)
    # The reference appears only as an intermediate value: not a format miss.
    assert not _contains_answer("۸", "۴ + ۴ = ۸\nپس پاسخ ۹ است.", keep_zwnj=False)
    assert not _contains_answer("۸", "", keep_zwnj=False)
    assert not _contains_answer("علی رضا", "رضا", keep_zwnj=False)


def test_report_counts_answer_present_failures() -> None:
    result = _result("reasoning", 2, wrong_every=1)  # every item wrong
    sample = sorted(get_task("reasoning").load_samples(), key=lambda s: s.id)[0]
    result.items[0] = result.items[0].model_copy(
        update={"response": f"راه‌حل...\nجواب نهایی {sample.expected} است."}
    )
    report = build_report(result, get_task("reasoning"))
    assert report.n_answer_present == 1
    flagged = [failure for failure in report.failures if failure["answer_present"]]
    assert [failure["id"] for failure in flagged] == [sample.id]
    assert "1 of 2 failed items state the reference answer" in format_report(report)
    assert "[answer present]" in format_report(report)


def test_judge_tasks_never_flag_answer_present() -> None:
    result = _result("translation_fa_en", 2, wrong_every=1)
    result.items[0] = result.items[0].model_copy(
        update={"response": result.items[0].expected, "scorer": "llm_judge"}
    )
    assert build_report(result, get_task("translation_fa_en")).n_answer_present == 0


def test_html_report_is_self_contained_and_escapes_model_output(tmp_path: Path) -> None:
    from persianeval.harness.report import render_html

    result = _result("reasoning", 4)
    hostile = '<script>alert("x")</script><img src=x onerror=alert(1)>'
    result.items[0] = result.items[0].model_copy(update={"response": hostile, "passed": False, "score": 0.0})
    html = render_html(
        build_report(result, get_task("reasoning"), max_failures=4), get_task("reasoning"), result=result
    )
    assert "<script>" not in html and "<img src=x" not in html  # never rendered as markup
    assert "&lt;script&gt;alert" in html and "&lt;img src=x" in html  # shown as text
    assert "استدلال" in html and "by family" in html
    assert "http://" not in html.replace("http://www.w3.org", "")  # no external assets
    assert '<link rel="stylesheet"' not in html


def test_cli_report_writes_html(tmp_path: Path) -> None:
    path = save_json(_result("cultural_knowledge", 6), tmp_path / "run.json")
    target = tmp_path / "out" / "report.html"
    outcome = runner.invoke(app, ["report", str(path), "--html", str(target)])
    assert outcome.exit_code == 0, outcome.output
    assert target.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")
    assert b"\r\n" not in target.read_bytes()
