"""Tests for the human-validation round (sampling, sheets, aggregation)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from persianeval.harness.results import ItemResult, RunResult, save_json, utc_now_iso
from persianeval.harness.validation_round import (
    aggregate_reviews,
    build_review_sheet,
    format_report,
    load_review_logs,
    stratified_sample,
    write_review_sheet,
)
from persianeval.tasks import get_task
from persianeval.tasks.base import Sample


def _synthetic_samples(n: int = 30, families: int = 3) -> list[Sample]:
    return [
        Sample(
            id=f"spelling-{i:04d}",
            prompt=f"prompt {i}",
            expected=f"answer {i}",
            metadata={"family": f"family_{i % families}"},
        )
        for i in range(1, n + 1)
    ]


def test_stratified_sample_is_deterministic_and_covers_strata() -> None:
    samples = _synthetic_samples()
    first = [s.id for s in stratified_sample(samples, 9, seed=202649)]
    second = [s.id for s in stratified_sample(samples, 9, seed=202649)]
    assert first == second
    assert len(first) == 9
    strata = {s.metadata["family"] for s in stratified_sample(samples, 9, seed=202649)}
    assert len(strata) == 3  # every stratum is represented
    assert len(set(first)) == 9  # no duplicates


def test_stratified_sample_caps_at_pool_size() -> None:
    samples = _synthetic_samples(6)
    picked = stratified_sample(samples, 100, seed=7)
    assert len(picked) == 6


def test_build_review_sheet_blind_and_with_responses(tmp_path: Path) -> None:
    task = get_task("spelling")
    sheet = build_review_sheet(task, n=5, seed=202649)
    assert len(sheet.rows) == 5
    assert sheet.rows[0].responses == {}  # no results dir -> blind baseline

    # record one run containing exactly these item ids, then rebuild with it
    items = [
        ItemResult(
            id=row.item_id,
            score=1.0,
            passed=True,
            response=f"response for {row.item_id}",
            expected=row.expected,
            scorer="exact",
        )
        for row in sheet.rows
    ]
    result = RunResult(
        run_id="abc123",
        task="spelling",
        model="model-a",
        provider="scripted",
        org="Org",
        license="MIT",
        seed=42,
        temperature=0.0,
        max_tokens=64,
        concurrency=1,
        started_at=utc_now_iso(),
        finished_at=utc_now_iso(),
        n_items=len(items),
        metrics={"accuracy": 1.0, "mean_score": 1.0, "avg_latency_ms": 1.0},
        items=items,
    )
    save_json(result, tmp_path / "spelling__model-a.json")
    sheet_with = build_review_sheet(task, n=5, seed=202649, results_dir=tmp_path)
    attached = {row.item_id: row.responses for row in sheet_with.rows}
    for row in sheet.rows:
        assert attached[row.item_id]["model-a"] == f"response for {row.item_id}"


def test_write_review_sheet_artifacts(tmp_path: Path) -> None:
    task = get_task("spelling")
    sheet = build_review_sheet(task, n=4, seed=202649)
    written = write_review_sheet(sheet, tmp_path)
    assert set(written) == {"csv", "html", "log_template"}
    html_text = written["html"].read_text(encoding="utf-8")
    assert "برگهٔ بازبینی" in html_text
    # blind: the model names and numeric scores never appear on the sheet
    assert "model-a" not in html_text
    assert "score" not in html_text.lower() or "scores" in html_text.lower()
    template_rows = [
        json.loads(line) for line in written["log_template"].read_text(encoding="utf-8").splitlines()
    ]
    assert [row["item_id"] for row in template_rows] == [row.item_id for row in sheet.rows]
    assert all(row["verdict"] == "" for row in template_rows)


def _log(path: Path, rows: list[dict[str, str]]) -> Path:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    return path


def test_aggregate_reports_kappa_and_conflicts(tmp_path: Path) -> None:
    rows_a = [
        {
            "item_id": f"item-{i}",
            "task": "spelling",
            "annotator": "ali",
            "verdict": ("reject" if i == 3 else "accept"),
            "issue_type": ("typo" if i == 3 else ""),
            "note": "",
        }
        for i in range(1, 9)
    ]
    # sara agrees on item 3 but also rejects item 7
    rows_b = [
        {
            "item_id": f"item-{i}",
            "task": "spelling",
            "annotator": "sara",
            "verdict": "reject" if i in (3, 7) else "accept",
            "issue_type": "typo" if i in (3, 7) else "",
            "note": "",
        }
        for i in range(1, 9)
    ]
    log_a = _log(tmp_path / "ali.jsonl", rows_a)
    log_b = _log(tmp_path / "sara.jsonl", rows_b)
    report = aggregate_reviews(load_review_logs([log_a, log_b]))
    assert report.n_logs == 16
    assert report.verdicts["spelling"]["accept"] == 13
    kappa = report.kappa[("ali", "sara")]
    assert kappa is not None and 0.0 < kappa < 1.0  # high but imperfect agreement
    assert len(report.conflicts) == 1
    assert {conflict["item_id"] for conflict in report.conflicts} == {"item-7"}
    assert report.issue_counts["typo"] == 3  # ali flags item 3; sara flags items 3 and 7
    text = format_report(report)
    assert "conflicting items: 1" in text


def test_kappa_is_none_for_degenerate_agreement() -> None:
    rows = [
        {"item_id": str(i), "task": "t", "annotator": "a", "verdict": "accept", "issue_type": "", "note": ""}
        for i in range(5)
    ]
    rows += [
        {"item_id": str(i), "task": "t", "annotator": "b", "verdict": "accept", "issue_type": "", "note": ""}
        for i in range(5)
    ]
    report = aggregate_reviews(rows)
    assert report.kappa[("a", "b")] is None


def test_load_review_logs_rejects_unknown_verdict(tmp_path: Path) -> None:
    bad = _log(
        tmp_path / "bad.jsonl",
        [{"item_id": "i1", "task": "t", "annotator": "a", "verdict": "maybe", "issue_type": "", "note": ""}],
    )
    with pytest.raises(ValueError, match="maybe"):
        load_review_logs([bad])
