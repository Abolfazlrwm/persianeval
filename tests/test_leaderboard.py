"""Tests for the static leaderboard site generator."""

from __future__ import annotations

import json
import re
from pathlib import Path

from persianeval.harness.results import ItemResult, RunResult, save_json, utc_now_iso
from persianeval.leaderboard.generate import build_rows, collect_results, generate_site


def write_result(tmp_path: Path, model: str, task: str, accuracy: float, name: str | None = None) -> Path:
    """Persist one valid run result and return its path."""
    items = [
        ItemResult(
            id=f"item-{i:04d}",
            score=1.0 if i < accuracy else 0.0,
            passed=i < accuracy,
            response="r",
            expected="e",
            scorer="exact_match",
        )
        for i in range(10)
    ]
    result = RunResult(
        run_id="abc123",
        task=task,
        model=model,
        provider="dummy",
        org="Test Org",
        license="Apache-2.0",
        seed=42,
        temperature=0.0,
        max_tokens=64,
        concurrency=1,
        started_at=utc_now_iso(),
        finished_at=utc_now_iso(),
        n_items=len(items),
        metrics={"accuracy": accuracy / 10.0, "mean_score": accuracy / 10.0, "avg_latency_ms": 1.0},
        items=items,
    )
    return save_json(result, tmp_path / (name or f"{task}__{model}.json"))


def test_collect_results_skips_unparsable_files(tmp_path: Path) -> None:
    write_result(tmp_path, "model-a", "reasoning", 8)
    (tmp_path / "broken.json").write_text('{"unrelated": true}', encoding="utf-8")
    results = collect_results(tmp_path)
    assert len(results) == 1
    assert results[0].model == "model-a"


def test_build_rows_latest_run_wins_per_model_task(tmp_path: Path) -> None:
    _dir_with(tmp_path, "old", "reasoning", "model-a", 4, "2026-11-01T00:00:00+00:00")
    _dir_with(tmp_path, "new", "reasoning", "model-a", 8, "2026-11-25T00:00:00+00:00")
    results = collect_results(tmp_path / "old") + collect_results(tmp_path / "new")
    rows = build_rows(results)
    assert len(rows) == 1
    assert rows[0]["tasks"]["reasoning"] == 80.0


def _dir_with(tmp_path: Path, subdir: str, task: str, model: str, passed: int, finished: str) -> Path:
    path = write_result(tmp_path / subdir, model, task, passed)
    text = json.loads(path.read_text(encoding="utf-8"))
    text["finished_at"] = finished
    path.write_text(json.dumps(text), encoding="utf-8")
    return path.parent


def test_build_rows_ranks_by_overall(tmp_path: Path) -> None:
    results = collect_results(tmp_path)
    write_result(tmp_path, "weak", "reasoning", 2)
    write_result(tmp_path, "strong", "reasoning", 9)
    results = collect_results(tmp_path)
    rows = build_rows(results)
    assert rows[0]["model"] == "strong"
    assert rows[0]["rank"] == 1
    assert rows[1]["rank"] == 2
    assert rows[0]["overall"] >= rows[1]["overall"]


def test_generate_site_renders_page_features(tmp_path: Path) -> None:
    write_result(tmp_path, "model-a", "reasoning", 8)
    out = tmp_path / "site"
    index = generate_site(tmp_path, out)
    html = index.read_text(encoding="utf-8")

    assert 'property="og:image"' in html
    assert 'name="twitter:card"' in html
    assert "Submit your model" in html
    assert "docs/submissions.md" in html
    assert "cellbar" in html
    assert "medal" in html
    assert "1 مدل × 8 تسک" in html
    data = json.loads((out / "data.json").read_text(encoding="utf-8"))
    assert data["rows"][0]["model"] == "model-a"
    assert data["rows"][0]["rank"] == 1


def test_generate_site_task_cells_use_real_task_names(tmp_path: Path) -> None:
    """Table cells must look scores up by AbstractTask.name, not a short label.

    2026-11-29 page audit: short column keys ("reading", "culture") rendered
    dashes for six of eight task columns while the radar chart was correct —
    the two views disagreed. This test fails if they ever diverge again.
    """
    write_result(tmp_path, "model-a", "reading_comprehension", 8)
    out = tmp_path / "site"
    generate_site(tmp_path, out)
    html = (out / "index.html").read_text(encoding="utf-8")
    assert 'data-key="reading_comprehension"' in html
    assert re.search(r">80\.0\s*<span", html), "score cell renders without its bar"
    assert 'data-v="80.0"' in html


def test_generate_site_empty_state(tmp_path: Path) -> None:
    out = tmp_path / "site"
    generate_site(tmp_path, out)  # no results at all
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "No results yet" in html
    rows = json.loads((out / "data.json").read_text(encoding="utf-8"))["rows"]
    assert rows == []
