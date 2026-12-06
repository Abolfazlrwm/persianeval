"""Tests for `persianeval scores` and the leaderboard table renderer."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from persianeval.cli import app
from persianeval.leaderboard.table import SCORES_FORMATS, render_scores

runner = CliRunner()
RESULTS = Path(__file__).resolve().parent.parent / "results"


def _row(
    rank: int, model: str, overall: float, tasks: dict[str, float], *, partial: bool = False
) -> dict[str, Any]:
    return {
        "rank": rank,
        "model": model,
        "org": "Org",
        "license": "MIT",
        "overall": overall,
        "overall_ci": [overall - 5.0, overall + 5.0],
        "n_tasks": len(tasks),
        "total_tasks": 13,
        "partial": partial,
        "tasks": tasks,
        "task_cis": {name: [score - 10.0, score + 10.0] for name, score in tasks.items()},
    }


ROWS = [
    _row(1, "big-model", 80.0, {"reasoning": 70.0, "spelling": 90.0}),
    _row(2, "small|model", 40.0, {"reasoning": 40.0}, partial=True),
]


def test_plain_table_aligns_and_flags_partial_rows() -> None:
    text = render_scores(ROWS)
    lines = text.splitlines()
    assert lines[0].split() == ["#", "Model", "Overall", "95%", "CI", "Tasks"]
    assert set(lines[1].replace(" ", "")) == {"-"}
    assert "big-model" in lines[2] and "80.0" in lines[2] and "75.0-85.0" in lines[2] and "2/13" in lines[2]
    assert "small|model *" in lines[3]
    assert lines[-1].startswith("* fewer tasks")


def test_task_columns_cover_only_scored_tasks() -> None:
    header = render_scores(ROWS, with_tasks=True).splitlines()[0]
    assert "Reasoning" in header and "Spelling" in header
    assert "Culture" not in header  # no row scored cultural_knowledge
    assert (
        render_scores(ROWS, with_tasks=True).splitlines()[3].rstrip().endswith("-")
    )  # missing spelling cell


def test_markdown_escapes_pipes_and_keeps_alignment_row() -> None:
    lines = render_scores(ROWS, "markdown", with_tasks=True).splitlines()
    assert lines[0].startswith("| # | Model | Overall | 95% CI | Tasks | Reasoning | Spelling |")
    assert lines[1] == "|--:|:--|--:|:-:|:-:|--:|--:|"
    assert "small\\|model *" in lines[3]


def test_csv_round_trips() -> None:
    parsed = list(csv.DictReader(io.StringIO(render_scores(ROWS, "csv", with_tasks=True))))
    assert parsed[0]["model"] == "big-model" and parsed[0]["spelling"] == "90.0"
    assert parsed[1]["model"] == "small|model" and parsed[1]["spelling"] == ""
    assert parsed[1]["ci_low"] == "35.0"


def test_json_carries_tasks_and_intervals() -> None:
    payload = json.loads(render_scores(ROWS, "json"))
    assert [entry["model"] for entry in payload] == ["big-model", "small|model"]
    assert payload[0]["task_cis"]["spelling"] == [80.0, 100.0]
    assert payload[1]["partial"] is True


def test_formats_constant_matches_renderer() -> None:
    for fmt in SCORES_FORMATS:
        assert render_scores(ROWS, fmt)  # type: ignore[arg-type]


@pytest.mark.skipif(not RESULTS.is_dir(), reason="committed results not present")
def test_cli_scores_on_committed_results() -> None:
    outcome = runner.invoke(app, ["scores", str(RESULTS), "--top", "2"])
    assert outcome.exit_code == 0, outcome.output
    lines = outcome.output.strip().splitlines()
    assert len(lines) == 4  # header, rule, two rows
    assert "glm-4-plus" in lines[2]


@pytest.mark.skipif(not RESULTS.is_dir(), reason="committed results not present")
def test_cli_scores_markdown_with_tasks() -> None:
    outcome = runner.invoke(app, ["scores", str(RESULTS), "-f", "markdown", "--tasks"])
    assert outcome.exit_code == 0, outcome.output
    assert outcome.output.startswith("| # | Model |")


def test_cli_scores_rejects_unknown_format(tmp_path: Path) -> None:
    outcome = runner.invoke(app, ["scores", str(tmp_path), "--format", "xml"])
    assert outcome.exit_code == 2
    assert "unknown format" in outcome.output


def test_cli_scores_empty_directory(tmp_path: Path) -> None:
    outcome = runner.invoke(app, ["scores", str(tmp_path)])
    assert outcome.exit_code == 2
    assert "no valid run results" in outcome.output
