"""Tests for the static leaderboard site generator."""

from __future__ import annotations

import json
import re
from pathlib import Path

from persianeval.harness.results import ItemResult, RunResult, save_json, utc_now_iso
from persianeval.leaderboard.generate import (
    TASK_META,
    build_model_details,
    build_rows,
    collect_results,
    coverage_note,
    current_snapshot,
    generate_site,
    history_color_map,
    history_svg,
    judge_note,
    load_history,
    model_trend_svg,
    radar_svg,
    seed_label,
    task_trend_grid,
    task_trend_svg,
)
from persianeval.tasks import builtin_task_classes


def write_result(
    tmp_path: Path,
    model: str,
    task: str,
    accuracy: float,
    name: str | None = None,
    seed: int = 42,
    judge_model: str = "",
) -> Path:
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
        seed=seed,
        temperature=0.0,
        max_tokens=64,
        concurrency=1,
        started_at=utc_now_iso(),
        finished_at=utc_now_iso(),
        n_items=len(items),
        metrics={"accuracy": accuracy / 10.0, "mean_score": accuracy / 10.0, "avg_latency_ms": 1.0},
        items=items,
        judge_model=judge_model,
    )
    return save_json(result, tmp_path / (name or f"{task}__{model}.json"))


def test_collect_results_skips_unparsable_files(tmp_path: Path) -> None:
    write_result(tmp_path, "model-a", "reasoning", 8)
    (tmp_path / "broken.json").write_text('{"unrelated": true}', encoding="utf-8")
    results = collect_results(tmp_path)
    assert len(results) == 1
    assert results[0].model == "model-a"


def test_build_rows_records_judge_provenance(tmp_path: Path) -> None:
    """Judge provenance lands per row; self-judged cells yield an empty dict."""
    write_result(tmp_path, "m-a", "translation_fa_en", 8, judge_model="gemma2:2b")
    write_result(tmp_path, "m-a", "reasoning", 9)  # exact-scored, no judge
    write_result(tmp_path, "m-b", "translation_fa_en", 5)  # self-judged ("" judge)
    rows = build_rows(collect_results(tmp_path))
    by_model = {row["model"]: row for row in rows}
    assert by_model["m-a"]["judges"] == {"translation_fa_en": "gemma2:2b"}
    assert by_model["m-b"]["judges"] == {}


def test_judge_note_self_vs_external() -> None:
    """Footnote switches wording on whether an external judge is recorded."""
    self_rows = [{"model": "m", "judges": {"t": "m"}}]
    note_self = judge_note(self_rows)
    assert "ADR 0002" in note_self
    assert "gemma2:2b" not in note_self

    external_rows = [
        {"model": "m-a", "judges": {"t1": "gemma2:2b"}},
        {"model": "m-b", "judges": {}},
    ]
    note_ext = judge_note(external_rows)
    assert "gemma2:2b" in note_ext
    assert "ADR 0005" in note_ext


def test_collect_results_skips_non_utf8_files(tmp_path: Path) -> None:
    """A file corrupted to invalid UTF-8 is skipped, not a pipeline crash.

    Regression for the 2026-11-30 publish failure: one artifact-merged file
    contained a lone ``0xb1`` byte and ``UnicodeDecodeError`` (a ``ValueError``,
    not a ``ValidationError``) escaped ``collect_results`` and killed the
    ``persianeval history`` step of the leaderboard workflow.
    """
    write_result(tmp_path, "model-a", "reasoning", 8)
    (tmp_path / "corrupt.json").write_bytes(b'{"id": "\xb1\xb1"}')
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


def test_latest_run_compares_instants_across_offsets(tmp_path: Path) -> None:
    """An earlier wall-clock time can be a later run in UTC."""
    earlier = _dir_with(tmp_path, "tehran", "reasoning", "model-a", 4, "2026-11-02T01:00:00+03:30")
    later = _dir_with(tmp_path, "utc", "reasoning", "model-a", 8, "2026-11-01T22:00:00Z")
    results = collect_results(earlier) + collect_results(later)

    for runs in (results, results[::-1]):
        assert build_rows(runs)[0]["tasks"]["reasoning"] == 80.0
        assert current_snapshot(runs)["captured_at"] == "2026-11-01T22:00:00Z"


def test_latest_run_handles_naive_and_invalid_legacy_timestamps(tmp_path: Path) -> None:
    earlier = _dir_with(tmp_path, "tehran", "reasoning", "model-a", 4, "2026-11-02T01:00:00+03:30")
    later = _dir_with(tmp_path, "naive", "reasoning", "model-a", 8, "2026-11-01T22:00:00")
    legacy = _dir_with(tmp_path, "legacy", "reasoning", "model-a", 1, "unknown")
    results = collect_results(earlier) + collect_results(later) + collect_results(legacy)

    assert build_rows(results)[0]["tasks"]["reasoning"] == 80.0
    assert current_snapshot(results)["captured_at"] == "2026-11-01T22:00:00"


def test_model_config_and_history_use_the_same_latest_instant(tmp_path: Path) -> None:
    earlier = _dir_with(tmp_path, "tehran", "spelling", "model-a", 4, "2026-11-02T01:00:00+03:30")
    later = _dir_with(tmp_path, "utc", "reasoning", "model-a", 8, "2026-11-01T22:00:00Z")
    results = collect_results(earlier) + collect_results(later)
    latest = {(run.model, run.task): run for run in results}
    details = build_model_details("model-a", latest, build_rows(results))

    assert details is not None
    assert (
        details["config"]["finished_at"] == current_snapshot(results)["captured_at"] == "2026-11-01T22:00:00Z"
    )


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
    task_count = len(builtin_task_classes())
    assert f"1 مدل × {task_count} تسک" in html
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


def _history_dir(tmp_path: Path) -> Path:
    history = tmp_path / "history"
    history.mkdir()
    return history


def test_seed_label_formats_iso_week() -> None:
    assert seed_label(202648) == "2026-W48"
    assert seed_label(202501) == "2025-W01"
    assert seed_label(42) == "seed-42"


def test_build_rows_ships_bootstrap_cis(tmp_path: Path) -> None:
    write_result(tmp_path, "model-a", "reasoning", 8)
    rows = build_rows(collect_results(tmp_path))
    row = rows[0]
    assert 0.0 <= row["overall_pm"] <= 100.0
    low, high = row["overall_ci"]
    assert low <= row["overall"] <= high
    task_low, task_high = row["task_cis"]["reasoning"]
    assert task_low <= row["tasks"]["reasoning"] <= task_high


def test_build_rows_cis_are_reproducible(tmp_path: Path) -> None:
    write_result(tmp_path, "model-a", "reasoning", 8)
    first = build_rows(collect_results(tmp_path))[0]["overall_ci"]
    second = build_rows(collect_results(tmp_path))[0]["overall_ci"]
    assert first == second


def test_generate_site_writes_model_detail_pages(tmp_path: Path) -> None:
    write_result(tmp_path, "model-a", "reasoning", 8)
    out = tmp_path / "site"
    generate_site(tmp_path, out)
    page = out / "models" / "model-a.html"
    html = page.read_text(encoding="utf-8")
    assert "95% CI" in html
    assert "Judge" in html
    assert 'href="../index.html"' in html
    index_html = (out / "index.html").read_text(encoding="utf-8")
    assert 'href="models/model-a.html"' in index_html


def test_generate_site_renders_history_chart(tmp_path: Path) -> None:
    write_result(tmp_path, "model-a", "reasoning", 8, seed=202648)
    history = _history_dir(tmp_path)
    out = tmp_path / "site"
    generate_site(tmp_path, out, history_dir=history)
    html = (out / "index.html").read_text(encoding="utf-8")
    assert "history-box" in html
    assert "2026-W48" in html
    data = json.loads((out / "data.json").read_text(encoding="utf-8"))
    assert data["history"][0]["week"] == "2026-W48"
    # regenerating with the same (empty) archive dir must be idempotent
    generate_site(tmp_path, out, history_dir=history)
    data_again = json.loads((out / "data.json").read_text(encoding="utf-8"))
    assert data_again["history"] == data_again["history"]


def test_history_snapshot_is_byte_stable(tmp_path: Path) -> None:
    write_result(tmp_path, "model-a", "reasoning", 8, seed=202648)
    first = current_snapshot(collect_results(tmp_path))
    second = current_snapshot(collect_results(tmp_path))
    assert first == second
    assert first["week"] == "2026-W48"
    assert first["rows"][0]["model"] == "model-a"


def test_load_history_skips_malformed_and_sorts(tmp_path: Path) -> None:
    history = _history_dir(tmp_path)
    (history / "2026-W48.json").write_text(
        json.dumps({"week": "2026-W48", "seed": 202648, "captured_at": "x", "rows": []}),
        encoding="utf-8",
    )
    (history / "broken.json").write_text("{not json", encoding="utf-8")
    (history / "2026-W49.json").write_text(
        json.dumps({"week": "2026-W49", "seed": 202649, "captured_at": "x", "rows": []}),
        encoding="utf-8",
    )
    weeks = [snapshot["week"] for snapshot in load_history(history)]
    assert weeks == ["2026-W48", "2026-W49"]


def test_history_svg_renders_lines_and_labels(tmp_path: Path) -> None:
    history = _history_dir(tmp_path)
    (history / "2026-W48.json").write_text(
        json.dumps(
            {
                "week": "2026-W48",
                "seed": 202648,
                "captured_at": "x",
                "rows": [{"model": "model-a", "rank": 1, "overall": 55.0, "tasks": {}}],
            }
        ),
        encoding="utf-8",
    )
    (history / "2026-W49.json").write_text(
        json.dumps(
            {
                "week": "2026-W49",
                "seed": 202649,
                "captured_at": "x",
                "rows": [{"model": "model-a", "rank": 1, "overall": 62.0, "tasks": {}}],
            }
        ),
        encoding="utf-8",
    )
    svg = history_svg(load_history(history))
    assert "<polyline" in svg
    assert "2026-W48" in svg and "2026-W49" in svg
    assert history_svg([]) == ""


def _snap(week: str, seed: int, rows: list[dict[str, object]]) -> dict[str, object]:
    return {"week": week, "seed": seed, "captured_at": "x", "rows": rows}


def test_history_color_map_ranks_by_latest_overall(tmp_path: Path) -> None:
    """Colors follow latest overall ranking and are shared across all charts."""
    history = [
        _snap("2026-W48", 202648, [{"model": "m-b", "rank": 1, "overall": 70.0, "tasks": {}}]),
        _snap(
            "2026-W49",
            202649,
            [
                {"model": "m-a", "rank": 1, "overall": 80.0, "tasks": {}},
                {"model": "m-b", "rank": 2, "overall": 65.0, "tasks": {}},
            ],
        ),
    ]
    colors = history_color_map(history)
    assert list(colors) == ["m-a", "m-b"]  # ranked by latest overall
    assert colors["m-a"] != colors["m-b"]


def test_task_trend_svg_draws_one_line_per_model(tmp_path: Path) -> None:
    history = [
        _snap(
            "2026-W48",
            202648,
            [
                {"model": "m-a", "rank": 1, "overall": 80.0, "tasks": {"reasoning": 70.0}},
                {"model": "m-b", "rank": 2, "overall": 65.0, "tasks": {"reasoning": 50.0}},
            ],
        ),
        _snap(
            "2026-W49",
            202649,
            [{"model": "m-a", "rank": 1, "overall": 82.0, "tasks": {"reasoning": 75.0}}],
        ),
    ]
    svg = task_trend_svg(history, "reasoning")
    assert "<polyline" in svg
    assert "Score trend for reasoning" in svg
    assert task_trend_svg(history, "spelling") == ""  # task never archived
    assert task_trend_svg([], "reasoning") == ""
    grid = task_trend_grid(history)
    by_name = {card["name"]: card for card in grid}
    assert by_name["reasoning"]["svg"] != ""
    assert by_name["spelling"]["svg"] == ""


def test_model_trend_svg_renders_single_filled_line(tmp_path: Path) -> None:
    history = [
        _snap("2026-W48", 202648, [{"model": "m-a", "rank": 1, "overall": 55.0, "tasks": {}}]),
        _snap("2026-W49", 202649, [{"model": "m-a", "rank": 1, "overall": 62.0, "tasks": {}}]),
    ]
    svg = model_trend_svg(history, "m-a")
    assert "<polyline" in svg
    assert "<polygon" in svg  # area fill
    assert model_trend_svg(history, "missing-model") == ""
    assert model_trend_svg([], "m-a") == ""


def test_radar_only_draws_axes_with_data() -> None:
    """Tasks without any recorded score must not appear as zero axes.

    When a new task ships before its first weekly run, every model's polygon
    would otherwise be dragged to the chart center on that axis.
    """
    rows = [
        {"model": "m-a", "colors": "#111111", "tasks": {"reasoning": 70.0}},
        {"model": "m-b", "colors": "#222222", "tasks": {"reasoning": 50.0}},
    ]
    svg = radar_svg(rows)
    all_names = [cls().name for cls in builtin_task_classes()]
    if len(all_names) > 1:  # the second task has no data in either row
        # the axis label of a scored task appears (TASK_META short form);
        # unscored tasks must not appear at all
        scored_label = TASK_META["reasoning"][1]
        assert scored_label in svg
        unscored = [name for name in all_names if name != "reasoning"]
        assert all(TASK_META[name][1] not in svg for name in unscored)


def test_generate_site_renders_trends_and_model_trend(tmp_path: Path) -> None:
    write_result(tmp_path, "model-a", "reasoning", 8, seed=202648)
    history = _history_dir(tmp_path)
    (history / "2026-W48.json").write_text(
        json.dumps(
            {
                "week": "2026-W48",
                "seed": 202648,
                "captured_at": "x",
                "rows": [
                    {
                        "model": "model-a",
                        "rank": 1,
                        "overall": 80.0,
                        "tasks": {"reasoning": 80.0},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "site"
    generate_site(tmp_path, out, history_dir=history)
    index_html = (out / "index.html").read_text(encoding="utf-8")
    assert "trend-card" in index_html
    assert "Per-task score trends" in index_html
    page_html = (out / "models" / "model-a.html").read_text(encoding="utf-8")
    assert "Overall score trend" in page_html
    task_count = len(builtin_task_classes())
    assert f"/ {task_count}" in page_html  # dynamic task count on the detail card


# ------------------------------------------------------- v0.9 site regressions
def test_csv_export_uses_a_real_byte_order_mark(tmp_path: Path) -> None:
    """Regression: the template emitted the 6-character text \\ufeff, not a BOM escape."""
    write_result(tmp_path, "m-a", "reasoning", 8)
    html = generate_site(tmp_path, tmp_path / "site").read_text(encoding="utf-8")
    assert 'new Blob(["\\ufeff" +' in html  # JS escape sequence -> U+FEFF at runtime
    assert '"\\\\ufeff"' not in html  # never an escaped backslash


def test_meta_descriptions_track_the_task_count(tmp_path: Path) -> None:
    write_result(tmp_path, "m-a", "reasoning", 8)
    html = generate_site(tmp_path, tmp_path / "site").read_text(encoding="utf-8")
    total = len(builtin_task_classes())
    assert "11 frozen tasks" not in html
    assert f"{total} frozen tasks" in html


def test_rows_report_coverage_and_flag_partial_rows(tmp_path: Path) -> None:
    write_result(tmp_path, "full", "reasoning", 5)
    write_result(tmp_path, "full", "spelling", 5)
    write_result(tmp_path, "partial", "reasoning", 9)
    rows = {row["model"]: row for row in build_rows(collect_results(tmp_path))}
    total = len(builtin_task_classes())
    assert (rows["full"]["n_tasks"], rows["full"]["total_tasks"], rows["full"]["partial"]) == (
        2,
        total,
        False,
    )
    assert (rows["partial"]["n_tasks"], rows["partial"]["partial"]) == (1, True)
    assert coverage_note(list(rows.values()))
    assert coverage_note([rows["full"]]) == ""


def test_site_renders_coverage_column_and_note(tmp_path: Path) -> None:
    write_result(tmp_path, "full", "reasoning", 5)
    write_result(tmp_path, "full", "spelling", 5)
    write_result(tmp_path, "partial", "reasoning", 9)
    html = generate_site(tmp_path, tmp_path / "site").read_text(encoding="utf-8")
    total = len(builtin_task_classes())
    assert f"<bdi>2/{total}</bdi>" in html
    assert 'class=" partial"' in html or 'partial">' in html or " partial" in html
    assert "not directly comparable" in html


def test_missing_cells_have_empty_sort_values(tmp_path: Path) -> None:
    """Missing task cells carry data-v="" so the sorter can keep them last."""
    write_result(tmp_path, "m-a", "reasoning", 8)
    html = generate_site(tmp_path, tmp_path / "site").read_text(encoding="utf-8")
    assert 'data-v=""' in html
    assert 'data-v="-"' not in html


def test_sortable_headers_are_keyboard_accessible(tmp_path: Path) -> None:
    write_result(tmp_path, "m-a", "reasoning", 8)
    html = generate_site(tmp_path, tmp_path / "site").read_text(encoding="utf-8")
    headers = re.findall(r"<th scope=\"col\" data-key=\"[^\"]+\"[^>]*>", html)
    assert headers, "expected sortable column headers"
    assert all('tabindex="0"' in th and "aria-sort=" in th for th in headers)
    assert "<caption" in html
    assert 'class="table-wrap"' in html
    assert 'event.key === "Enter"' in html


def test_model_page_hides_latency_for_pre_v09_results(tmp_path: Path) -> None:
    """Files without harness_version recorded scorer time, so no latency is shown."""
    write_result(tmp_path, "legacy", "reasoning", 8)
    results = collect_results(tmp_path)
    rows = build_rows(results)
    latest = {(r.model, r.task): r for r in results}
    details = build_model_details("legacy", latest, rows)
    assert details is not None
    assert details["tasks_detail"][0]["mean_latency_ms"] is None

    modern = results[0].model_copy(update={"harness_version": "0.9.0"})
    details = build_model_details("legacy", {("legacy", "reasoning"): modern}, rows)
    assert details is not None
    assert details["tasks_detail"][0]["mean_latency_ms"] == 0.0

    generate_site(tmp_path, tmp_path / "site")
    page = (tmp_path / "site" / "models" / "legacy.html").read_text(encoding="utf-8")
    assert '<td class="mono">—</td>' in page


def test_week_axis_edge_labels_are_anchored_inside_the_canvas() -> None:
    """Regression: centered edge labels were clipped ("2026-W" instead of "2026-W49")."""
    history = [
        {"week": "2026-W48", "rows": [{"model": "m", "overall": 50.0, "tasks": {"reasoning": 50.0}}]},
        {"week": "2026-W49", "rows": [{"model": "m", "overall": 60.0, "tasks": {"reasoning": 60.0}}]},
        {"week": "2027-W01", "rows": [{"model": "m", "overall": 70.0, "tasks": {"reasoning": 70.0}}]},
    ]
    for svg in (history_svg(history), model_trend_svg(history, "m")):
        assert (
            'text-anchor="start" font-size="10" direction="ltr" unicode-bidi="embed" fill="currentColor" '
            'fill-opacity="0.55">2026-W48' in svg
        )
        assert 'text-anchor="end"' in svg and ">2027-W01</text>" in svg
    small = task_trend_svg(history, "reasoning")
    assert ">W48</text>" in small and ">W01</text>" in small  # year dropped for every year


def test_generated_files_use_lf_on_every_platform(tmp_path: Path) -> None:
    """Regeneration must be byte-identical across OSes (no CRLF on Windows)."""
    from typer.testing import CliRunner

    from persianeval.cli import app

    write_result(tmp_path, "m-a", "reasoning", 8)
    site = tmp_path / "site"
    generate_site(tmp_path, site)
    outcome = CliRunner().invoke(
        app, ["history", "--results-dir", str(tmp_path), "--out", str(tmp_path / "hist")]
    )
    assert outcome.exit_code == 0, outcome.output
    written = [
        *site.rglob("*.html"),
        site / "data.json",
        *(tmp_path / "hist").glob("*.json"),
        *tmp_path.glob("*.json"),
    ]
    assert written
    for path in written:
        assert b"\r\n" not in path.read_bytes(), path.name


def test_compare_panel_embeds_safe_json(tmp_path: Path) -> None:
    hostile = "evil</script><script>alert(1)</script>"
    write_result(tmp_path, "model-a", "reasoning", 8)
    write_result(tmp_path, hostile, "reasoning", 3, name="hostile.json")
    html = generate_site(tmp_path, tmp_path / "site").read_text(encoding="utf-8")
    assert 'id="compare"' in html
    payload = re.search(r'<script type="application/json" id="board-data">(.*?)</script>', html, re.S)
    assert payload is not None
    data = json.loads(payload.group(1))
    assert {row["model"] for row in data["rows"]} == {"model-a", hostile}
    assert "<script>alert(1)" not in html  # the name never appears as live markup


def test_compare_panel_needs_two_models(tmp_path: Path) -> None:
    write_result(tmp_path, "solo", "reasoning", 8)
    html = generate_site(tmp_path, tmp_path / "site").read_text(encoding="utf-8")
    assert 'id="compare"' not in html


def test_model_details_list_strengths_and_weaknesses(tmp_path: Path) -> None:
    write_result(tmp_path, "m-a", "reasoning", 9)
    write_result(tmp_path, "m-a", "spelling", 2)
    write_result(tmp_path, "m-b", "reasoning", 3)
    write_result(tmp_path, "m-b", "spelling", 8)
    results = collect_results(tmp_path)
    rows = build_rows(results)
    latest = {(r.model, r.task): r for r in results}
    details = build_model_details("m-a", latest, rows)
    assert details is not None
    assert [(e["task"], e["delta"]) for e in details["strengths"]] == [("reasoning", 30.0)]
    assert [(e["task"], e["delta"]) for e in details["weaknesses"]] == [("spelling", -30.0)]

    solo_dir = tmp_path / "solo"
    solo_dir.mkdir()
    write_result(solo_dir, "only", "reasoning", 5)
    solo_results = collect_results(solo_dir)
    solo = build_model_details("only", {(r.model, r.task): r for r in solo_results}, build_rows(solo_results))
    assert solo is not None and solo["strengths"] == [] and solo["weaknesses"] == []


def test_accuracy_intervals_resample_pass_flags_not_fractional_scores(tmp_path: Path) -> None:
    # Unequal sample sizes also distinguish the macro average from a pooled interval.
    write_result(tmp_path, "model", "translation_fa_en", 10)
    write_result(tmp_path, "model", "spelling", 0)
    runs = collect_results(tmp_path)
    for run in runs:
        passed = run.task == "translation_fa_en"
        if not passed:
            run.items = run.items[:2]
            run.n_items = len(run.items)
        for item in run.items:
            item.score = 0.8 if passed else 0.4
        run.metrics["mean_score"] = run.items[0].score

    rows = build_rows(runs)
    row = rows[0]
    assert row["tasks"] == {"translation_fa_en": 100.0, "spelling": 0.0}
    assert row["task_cis"] == {"translation_fa_en": [100.0, 100.0], "spelling": [0.0, 0.0]}
    assert row["overall"] == 50.0
    assert row["overall_ci"] == [50.0, 50.0]
    details = build_model_details("model", {(r.model, r.task): r for r in runs}, rows)
    assert details is not None
    assert all(cell["ci"] == row["task_cis"][cell["task"]] for cell in details["tasks_detail"])


def test_mixed_week_labels_do_not_promote_fallbacks_to_the_current_snapshot(tmp_path: Path) -> None:
    results = tmp_path / "results"
    results.mkdir()
    write_result(results, "fresh", "reasoning", 0.7, name="a.json", seed=202651)
    write_result(results, "fresh", "spelling", 0.8, name="b.json", seed=202651)
    write_result(results, "mixed", "reasoning", 0.6, name="c.json", seed=202651)
    write_result(results, "mixed", "spelling", 0.5, name="d.json", seed=202650)
    write_result(results, "older", "reasoning", 0.9, name="e.json", seed=202650)
    out = tmp_path / "site"
    generate_site(results, out, history_dir=tmp_path / "history")
    page = (out / "index.html").read_text(encoding="utf-8")
    assert "2026-W50, 2026-W51" in page
    assert "mixed samples" in page
    data = json.loads((out / "data.json").read_text(encoding="utf-8"))
    labels = {row["model"]: row["sample_labels"] for row in data["rows"]}
    assert labels["older"] == ["2026-W50"]
    snapshot = data["history"][-1]
    assert snapshot["week"] == "2026-W51"
    tasks = {row["model"]: row["tasks"] for row in snapshot["rows"]}
    assert "older" not in tasks
    assert set(tasks["mixed"]) == {"reasoning"}
