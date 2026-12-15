"""Static leaderboard site generator (Jinja2 + pure-SVG charts).

Reads ``RunResult`` JSON files, keeps the latest run per (model, task),
computes the overall score as the mean of per-task accuracies and renders
a self-contained static site (sortable table with 95% bootstrap confidence
intervals, radar chart, weekly score-history chart, per-model detail
pages, ``data.json``) for GitHub Pages — no external JavaScript
dependencies, no external assets.
"""

from __future__ import annotations

import json
import logging
import math
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from jinja2 import Environment, PackageLoader, select_autoescape
from pydantic import ValidationError

from persianeval.harness.bootstrap import bootstrap_ci, bootstrap_ci_stratified, stable_seed
from persianeval.harness.results import RunResult, model_slug
from persianeval.tasks import builtin_task_classes

#: Table column labels: (task name, English, Persian). The task name is the
#: lookup key into each row's per-task scores — it MUST match
#: ``AbstractTask.name``; the 2026-11-29 page audit caught short labels
#: ("reading", "culture") rendering dashes for six of eight columns.
TASK_LABELS: Final[list[tuple[str, str, str]]] = [
    ("reasoning", "Reasoning", "استدلال"),
    ("reading_comprehension", "Reading", "درک مطلب"),
    ("spelling", "Spelling", "املا"),
    ("cultural_knowledge", "Culture", "فرهنگ"),
    ("translation_fa_en", "Translation", "ترجمه"),
    ("rag_faithfulness", "RAG", "وفاداری RAG"),
    ("bias_detection", "Bias", "تعصب"),
    ("code_with_persian_comments", "Code", "کد"),
    ("sentiment_analysis", "Sentiment", "احساسات"),
    ("persian_idioms", "Idioms", "اصطلاحات"),
    ("summarization_faithfulness", "Summarization", "وفاداری خلاصه"),
    ("persian_ner", "NER", "نام‌های اختصاصی"),
    ("persian_dialects", "Dialects", "محاوره و معیار"),
]

#: English/Persian metadata per task name, derived from TASK_LABELS once.
TASK_META: Final[dict[str, tuple[str, str]]] = {name: (en, fa) for name, en, fa in TASK_LABELS}

#: Tailwind-free, dependency-free stylesheet embedded into the template.
PALETTE: Final[list[str]] = ["#0ea5a4", "#6366f1", "#f59e0b", "#ef4444", "#10b981", "#a855f7"]

#: Maximum number of models drawn on one chart (radar and history alike).
MAX_CHART_MODELS: Final[int] = 6

_LOGGER = logging.getLogger(__name__)


def _mode_seed(results: list[RunResult]) -> int:
    """Return the most common seed across runs (the weekly protocol seed)."""
    seeds = Counter(result.seed for result in results)
    return seeds.most_common(1)[0][0]


def collect_results(results_dir: Path) -> list[RunResult]:
    """Load every valid ``*.json`` run result in a directory.

    Invalid or unrelated JSON files are logged and skipped.

    Args:
        results_dir: Directory to scan (non-recursive).

    Returns:
        All parseable run results, in directory order.
    """
    results: list[RunResult] = []
    for path in sorted(results_dir.glob("*.json")):
        try:
            results.append(RunResult.model_validate_json(path.read_text(encoding="utf-8")))
        except (OSError, ValidationError, UnicodeDecodeError) as exc:
            # A transient disk/transfer glitch can leave a file that is not
            # even valid UTF-8. One corrupt file must not take down the
            # whole leaderboard pipeline — skip it loudly and keep going.
            _LOGGER.warning("skipping unreadable result file %s: %s", path, type(exc).__name__)
            continue
    return results


def build_rows(results: list[RunResult]) -> list[dict[str, Any]]:
    """Aggregate run results into one leaderboard row per model.

    For every (model, task) pair the latest run by ``finished_at`` wins;
    the overall score is the mean of that model's per-task accuracies.
    Each score ships with a 95% percentile-bootstrap confidence interval
    computed from its per-item pass flags (stratified across tasks for the
    overall number), seeded deterministically from the model/task pair so
    regenerating the page reproduces the published intervals exactly.

    Args:
        results: Parsed run results.

    Returns:
        Rows sorted by overall score (descending), each with ``rank``,
        ``model``, ``org``, ``license``, ``overall``, ``overall_ci``,
        ``overall_pm``, per-task scores with ``task_cis``, the protocol
        ``seed``, the detail-page path ``page`` and the judge provenance
        ``judges`` (task -> judge_model, empty when no external judge was
        used — an empty dict means the evaluated model judged itself), the
        task coverage ``n_tasks`` / ``total_tasks`` and ``partial`` (fewer
        tasks than the best-covered row, so the overall is not comparable).
    """
    latest: dict[tuple[str, str], RunResult] = {}
    for result in results:
        key = (result.model, result.task)
        current = latest.get(key)
        if current is None or result.finished_at >= current.finished_at:
            latest[key] = result

    per_model: dict[str, dict[str, float]] = defaultdict(dict)
    pass_flags: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    judge_by_model: dict[str, dict[str, str]] = defaultdict(dict)
    meta: dict[str, tuple[str, str]] = {}
    for (model, task), result in latest.items():
        per_model[model][task] = float(result.metrics.get("accuracy", 0.0))
        pass_flags[model][task] = [float(item.passed) for item in result.items]
        if result.judge_model:
            judge_by_model[model][task] = result.judge_model
        meta[model] = (result.org, result.license)

    total_tasks = len(builtin_task_classes())
    rows: list[dict[str, Any]] = []
    for model, task_scores in per_model.items():
        overall = sum(task_scores.values()) / len(task_scores) if task_scores else 0.0
        org, license_id = meta.get(model, ("", ""))
        overall_low, overall_high = bootstrap_ci_stratified(
            dict(pass_flags[model]), seed=stable_seed(f"{model}|overall")
        )
        task_cis = {
            task: list(bootstrap_ci(scores, seed=stable_seed(f"{model}|{task}")))
            for task, scores in pass_flags[model].items()
        }
        seeds = Counter(latest[(model, task)].seed for task in task_scores)
        rows.append(
            {
                "model": model,
                "org": org,
                "license": license_id,
                "overall": round(overall * 100.0, 1),
                "overall_ci": [round(overall_low * 100.0, 1), round(overall_high * 100.0, 1)],
                "overall_pm": round((overall_high - overall_low) / 2.0 * 100.0, 1),
                "tasks": {task: round(score * 100.0, 1) for task, score in task_scores.items()},
                "task_cis": {
                    task: [round(low * 100.0, 1), round(high * 100.0, 1)]
                    for task, (low, high) in task_cis.items()
                },
                "seed": seeds.most_common(1)[0][0],
                "sample_labels": [seed_label(seed) for seed in sorted(seeds)],
                "n_tasks": len(task_scores),
                "total_tasks": total_tasks,
                "judges": {
                    task: judge_by_model[model][task] for task in sorted(judge_by_model.get(model, {}))
                },
                "colors": PALETTE[len(rows) % len(PALETTE)],
            }
        )
    rows.sort(key=lambda row: row["overall"], reverse=True)
    max_tasks = max((row["n_tasks"] for row in rows), default=0)
    for index, row in enumerate(rows, start=1):
        row["rank"] = index
        row["page"] = f"models/{model_slug(row['model'])}.html"
        # The overall score is a mean over the tasks a model actually ran, so
        # rows covering fewer tasks than the best-covered row are not
        # directly comparable; the page flags them instead of hiding it.
        row["partial"] = row["n_tasks"] < max_tasks
    return rows


def coverage_note(rows: list[dict[str, Any]]) -> str:
    """Explain task coverage when rows are averaged over different task sets.

    Args:
        rows: Leaderboard rows as produced by :func:`build_rows`.

    Returns:
        A bilingual note, or an empty string when every row covers the same
        number of tasks.
    """
    counts = sorted({int(row["n_tasks"]) for row in rows})
    if len(counts) < 2:
        return ""
    return (
        "امتیاز کل میانگینِ تسک‌هایی است که هر مدل اجرا کرده؛ ردیف‌های علامت‌دار (⚠) تسک‌های کمتری "
        "دارند و امتیاز کلشان مستقیماً قابل مقایسه نیست."
    )


def judge_note(rows: list[dict[str, Any]]) -> str:
    """Build the judge-provenance footnote for the leaderboard page.

    Data-driven and deterministic: with no external judge recorded the note
    explains self-judging (ADR 0002); otherwise it names the external
    judge(s) actually recorded in the result files (ADR 0005).

    Args:
        rows: Leaderboard rows as produced by :func:`build_rows`.

    Returns:
        The footnote text (Persian; model names stay in Latin script).
    """
    external: set[str] = set()
    for row in rows:
        for _task, judge in row.get("judges", {}).items():
            if judge != row["model"]:
                external.add(judge)
    if not external:
        return (
            "سلول‌های تسک‌های داوری‌شده با خودِ مدلِ تحت ارزیابی داوری شده‌اند (ADR 0002)؛ "
            "داورِ هر تسک در صفحهٔ مدل و در فیلد judge_model فایل نتیجه ثبت است."
        )
    return (
        "داورِ هر سلولِ داوری‌شده در فیلد judge_model فایل نتیجه ثبت می‌شود؛ داور خارجیِ فعال: "
        + "، ".join(external)
        + " — داور ثابت ورک‌فلوی هفتگی (ADR 0005)."
    )


def radar_svg(rows: list[dict[str, Any]], *, size: int = 420) -> str:
    """Render a pure-SVG radar chart comparing up to six models.

    Only tasks with a recorded score for at least one model become axes, so
    a newly added task without archived results does not drag every polygon
    to the chart center (2026-12-05: ``summarization_faithfulness`` shipped
    before the first weekly run scored it).

    Args:
        rows: Leaderboard rows (only the first six are drawn).
        size: Square canvas size in pixels.

    Returns:
        SVG markup as a string (empty string when there is no data).
    """
    if not rows:
        return ""
    rows = rows[:MAX_CHART_MODELS]
    all_task_names = [task_class().name for task_class in builtin_task_classes()]
    task_names = [name for name in all_task_names if any(row["tasks"].get(name) is not None for row in rows)]
    center = size / 2
    radius = size / 2 - 70
    axes = len(task_names)

    def point_at(fraction: float, value: float) -> str:
        angle = 2.0 * math.pi * fraction - math.pi / 2.0
        return (
            f"{center + radius * value * math.cos(angle):.1f},{center + radius * value * math.sin(angle):.1f}"
        )

    parts: list[str] = [
        f'<svg viewBox="0 0 {size} {size}" role="img" aria-label="Radar chart" '
        f'xmlns="http://www.w3.org/2000/svg">',
        f'<rect width="{size}" height="{size}" fill="transparent"/>',
    ]
    for ring in (0.25, 0.5, 0.75, 1.0):
        ring_points = " ".join(point_at(i / axes, ring) for i in range(axes))
        parts.append(
            f'<polygon points="{ring_points}" fill="none" stroke="currentColor" '
            f'stroke-opacity="0.15" stroke-width="1"/>'
        )
    for index, task_name in enumerate(task_names):
        x, y = (float(v) for v in point_at(index / axes, 1.0).split(","))
        parts.append(
            f'<line x1="{center}" y1="{center}" x2="{x:.1f}" y2="{y:.1f}" '
            f'stroke="currentColor" stroke-opacity="0.15" stroke-width="1"/>'
        )
        label_x = center + (radius + 22.0) * math.cos(2.0 * math.pi * index / axes - math.pi / 2.0)
        label_y = center + (radius + 22.0) * math.sin(2.0 * math.pi * index / axes - math.pi / 2.0)
        anchor = "middle" if abs(label_x - center) < 1.0 else ("start" if label_x > center else "end")
        parts.append(
            f'<text x="{label_x:.1f}" y="{label_y:.1f}" text-anchor="{anchor}" '
            f'dominant-baseline="middle" font-size="12" fill="currentColor" fill-opacity="0.7">'
            f"{TASK_META[task_name][1]}</text>"
        )
    for row in rows:
        values = [row["tasks"].get(task_name, 0.0) / 100.0 for task_name in task_names]
        polygon_points = " ".join(point_at(i / axes, max(values[i], 0.02)) for i in range(axes))
        parts.append(
            f'<polygon points="{polygon_points}" fill="{row["colors"]}" fill-opacity="0.12" '
            f'stroke="{row["colors"]}" stroke-width="2"/>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _edge_anchor(index: int, count: int) -> str:
    """SVG ``text-anchor`` for an x-axis label so edge labels stay inside the canvas.

    The first and last labels sit on the plot's outer edges; centering them
    clipped half the text ("2026-W" instead of "2026-W49").
    """
    if count < 2:
        return "middle"
    if index == 0:
        return "start"
    if index == count - 1:
        return "end"
    return "middle"


def seed_label(seed: int) -> str:
    """Format the weekly protocol seed as an ISO week label.

    ADR 0003 sets the weekly seed to ``ISO year * 100 + ISO week``
    (``date -u +%G%V``), so ``202648`` renders as ``2026-W48``. Seeds that
    do not follow the protocol keep a neutral ``seed-<n>`` label instead of
    rendering a bogus week.
    """
    year, week = divmod(int(seed), 100)
    if 1 <= week <= 53 and 2020 <= year <= 2100:
        return f"{year}-W{week:02d}"
    return f"seed-{seed}"


def history_snapshot(rows: list[dict[str, Any]], *, seed: int, captured_at: str) -> dict[str, Any]:
    """Build one weekly archive snapshot from leaderboard rows.

    ``captured_at`` is derived from the run timestamps (max ``finished_at``)
    rather than wall-clock time so that regenerating the snapshot from the
    same results is byte-identical — weekly archive commits stay clean.

    Args:
        rows: Leaderboard rows (``build_rows`` output).
        seed: Weekly protocol seed (``202648`` -> ``2026-W48``).
        captured_at: ISO timestamp of the newest underlying run.

    Returns:
        JSON-serializable snapshot dict.
    """
    return {
        "week": seed_label(seed),
        "seed": int(seed),
        "captured_at": captured_at,
        "rows": [
            {
                "model": row["model"],
                "rank": row["rank"],
                "overall": row["overall"],
                "tasks": dict(row["tasks"]),
            }
            for row in rows
        ],
    }


def current_snapshot(results: list[RunResult]) -> dict[str, Any]:
    """Build the snapshot for the currently committed results.

    Args:
        results: Parsed run results (may be empty).

    Returns:
        Snapshot dict; empty dict when there are no results.
    """
    if not results:
        return {}
    rows = build_rows(results)
    captured_at = max(result.finished_at for result in results)
    return history_snapshot(rows, seed=_mode_seed(results), captured_at=captured_at)


def load_history(history_dir: Path) -> list[dict[str, Any]]:
    """Load and sort weekly snapshots from an archive directory.

    Malformed or unrelated JSON files are skipped; when the same week
    appears more than once the last file in sort order wins.

    Args:
        history_dir: Directory holding ``<week>.json`` snapshots.

    Returns:
        Snapshots sorted by week label ascending.
    """
    by_week: dict[str, dict[str, Any]] = {}
    for path in sorted(history_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            week = data["week"]
            rows = data["rows"]
            if not isinstance(week, str) or not isinstance(rows, list):
                continue
            by_week[week] = data
        except (OSError, KeyError, TypeError, json.JSONDecodeError, ValueError):
            continue
    return [by_week[week] for week in sorted(by_week)]


def history_color_map(history: list[dict[str, Any]]) -> dict[str, str]:
    """Assign one color per model, shared by every chart on the site.

    Models are ranked by their latest archived overall score and the top
    :data:`MAX_CHART_MODELS` get consecutive palette entries. Sharing this
    mapping between the overall chart, the per-task small multiples and the
    per-model page keeps a model's color stable across the whole page.

    Args:
        history: Snapshots sorted oldest to newest.

    Returns:
        Mapping from model name to hex color.
    """
    latest_overall: dict[str, float] = {}
    for snapshot in history:
        for row in snapshot["rows"]:
            latest_overall[row["model"]] = float(row["overall"])
    ranked = sorted(latest_overall, key=lambda model: latest_overall[model], reverse=True)[:MAX_CHART_MODELS]
    return {model: PALETTE[i % len(PALETTE)] for i, model in enumerate(ranked)}


def history_svg(history: list[dict[str, Any]], *, width: int = 560, height: int = 260) -> str:
    """Render the weekly overall-score history as a pure-SVG line chart.

    One polyline per model; weeks without a model split its line, so a
    model that joins later simply starts drawing at its first week.

    Args:
        history: Snapshots sorted oldest to newest.
        width: SVG width in pixels.
        height: SVG height in pixels.

    Returns:
        SVG markup (empty string when there is no history).
    """
    if not history:
        return ""
    color_of = history_color_map(history)
    ranked = list(color_of)

    weeks = [str(snapshot["week"]) for snapshot in history]
    left, right_margin, top, bottom = 34.0, 12.0, 14.0, 30.0
    plot_w = width - left - right_margin
    plot_h = height - top - bottom

    def x_at(index: int) -> float:
        if len(weeks) == 1:
            return left + plot_w / 2
        return left + plot_w * index / (len(weeks) - 1)

    def y_at(value: float) -> float:
        return top + plot_h * (1.0 - max(0.0, min(100.0, value)) / 100.0)

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Score history chart" '
        f'xmlns="http://www.w3.org/2000/svg">',
        f'<rect width="{width}" height="{height}" fill="transparent"/>',
    ]
    for level in (0, 25, 50, 75, 100):
        y = y_at(float(level))
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width - right_margin}" y2="{y:.1f}" '
            f'stroke="currentColor" stroke-opacity="0.12" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{left - 6}" y="{y:.1f}" text-anchor="end" dominant-baseline="middle" '
            f'font-size="10" fill="currentColor" fill-opacity="0.55">{level}</text>'
        )
    label_every = max(1, math.ceil(len(weeks) / 8))
    for index, week in enumerate(weeks):
        if index % label_every != 0 and index != len(weeks) - 1:
            continue
        # direction=ltr keeps the ISO week label from being bidi-reordered
        # inside the RTL page ("2026-W48" must not display as "W48-2026").
        parts.append(
            f'<text x="{x_at(index):.1f}" y="{height - 8}" text-anchor="{_edge_anchor(index, len(weeks))}" '
            f'font-size="10" direction="ltr" unicode-bidi="embed" fill="currentColor" fill-opacity="0.55">'
            f"{week}</text>"
        )
    for model in ranked:
        segments: list[list[tuple[int, float]]] = []
        for index, snapshot in enumerate(history):
            row = next((r for r in snapshot["rows"] if r["model"] == model), None)
            if row is None:
                continue
            if segments and index == segments[-1][-1][0] + 1:
                segments[-1].append((index, float(row["overall"])))
            else:
                segments.append([(index, float(row["overall"]))])
        for segment in segments:
            points = " ".join(f"{x_at(i):.1f},{y_at(v):.1f}" for i, v in segment)
            parts.append(
                f'<polyline points="{points}" fill="none" stroke="{color_of[model]}" '
                f'stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'
            )
            x, y = x_at(segment[-1][0]), y_at(segment[-1][1])
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{color_of[model]}"/>')
    parts.append("</svg>")
    return "".join(parts)


def task_trend_svg(
    history: list[dict[str, Any]], task_name: str, *, width: int = 240, height: int = 150
) -> str:
    """Render one task's weekly score trend as a pure-SVG small multiple.

    One polyline per model (same colors as the overall chart); models that
    miss a week simply break their line. The score domain is fixed to
    0-100 so small multiples stay visually comparable.

    Args:
        history: Snapshots sorted oldest to newest.
        task_name: ``AbstractTask.name`` whose per-task scores are drawn.
        width: SVG width in pixels.
        height: SVG height in pixels.

    Returns:
        SVG markup (empty string when no snapshot records this task).
    """
    series: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for index, snapshot in enumerate(history):
        for row in snapshot["rows"]:
            value = row.get("tasks", {}).get(task_name)
            if value is not None:
                series[row["model"]].append((index, float(value)))
    if not series:
        return ""
    color_of = history_color_map(history)

    weeks = [str(snapshot["week"]) for snapshot in history]
    left, right_margin, top, bottom = 26.0, 8.0, 10.0, 22.0
    plot_w = width - left - right_margin
    plot_h = height - top - bottom

    def x_at(index: int) -> float:
        if len(weeks) == 1:
            return left + plot_w / 2
        return left + plot_w * index / (len(weeks) - 1)

    def y_at(value: float) -> float:
        return top + plot_h * (1.0 - max(0.0, min(100.0, value)) / 100.0)

    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Score trend for {task_name}" '
        f'xmlns="http://www.w3.org/2000/svg">',
        f'<rect width="{width}" height="{height}" fill="transparent"/>',
    ]
    for level in (0, 50, 100):
        y = y_at(float(level))
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width - right_margin}" y2="{y:.1f}" '
            f'stroke="currentColor" stroke-opacity="0.12" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{left - 4}" y="{y:.1f}" text-anchor="end" dominant-baseline="middle" '
            f'font-size="9" fill="currentColor" fill-opacity="0.55">{level}</text>'
        )
    label_every = max(1, math.ceil(len(weeks) / 4))
    for index, week in enumerate(weeks):
        if index % label_every != 0 and index != len(weeks) - 1:
            continue
        # Drop the year prefix ("2026-W48" -> "W48") for any year, not just 2026.
        short = week.split("-", 1)[1] if "-W" in week else week
        parts.append(
            f'<text x="{x_at(index):.1f}" y="{height - 6}" text-anchor="{_edge_anchor(index, len(weeks))}" '
            f'font-size="9" direction="ltr" unicode-bidi="embed" fill="currentColor" fill-opacity="0.55">'
            f"{short}</text>"
        )
    for model, points in series.items():
        color = color_of.get(model, PALETTE[0])
        for start in range(len(points)):
            run: list[tuple[int, float]] = [points[start]]
            for point in points[start + 1 :]:
                if point[0] == run[-1][0] + 1:
                    run.append(point)
                else:
                    break
            if len(run) > 1 or len(points) == 1:
                coords = " ".join(f"{x_at(i):.1f},{y_at(v):.1f}" for i, v in run)
                parts.append(
                    f'<polyline points="{coords}" fill="none" stroke="{color}" '
                    f'stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>'
                )
            x, y = x_at(points[-1][0]), y_at(points[-1][1])
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.5" fill="{color}"/>')
    parts.append("</svg>")
    return "".join(parts)


def model_trend_svg(history: list[dict[str, Any]], model: str, *, width: int = 560, height: int = 200) -> str:
    """Render one model's overall-score trend as a single filled line chart.

    Args:
        history: Snapshots sorted oldest to newest.
        model: Model whose archived overall scores are drawn.
        width: SVG width in pixels.
        height: SVG height in pixels.

    Returns:
        SVG markup (empty string when the model has no archived weeks).
    """
    points: list[tuple[int, float]] = []
    for index, snapshot in enumerate(history):
        row = next((r for r in snapshot["rows"] if r["model"] == model), None)
        if row is not None:
            points.append((index, float(row["overall"])))
    if not points:
        return ""
    color = history_color_map(history).get(model, PALETTE[0])

    weeks = [str(snapshot["week"]) for snapshot in history]
    left, right_margin, top, bottom = 34.0, 12.0, 14.0, 30.0
    plot_w = width - left - right_margin
    plot_h = height - top - bottom

    def x_at(index: int) -> float:
        if len(weeks) == 1:
            return left + plot_w / 2
        return left + plot_w * index / (len(weeks) - 1)

    def y_at(value: float) -> float:
        return top + plot_h * (1.0 - max(0.0, min(100.0, value)) / 100.0)

    coords = [(x_at(index), y_at(value)) for index, value in points]
    parts: list[str] = [
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Overall score trend for {model}" '
        f'xmlns="http://www.w3.org/2000/svg">',
        f'<rect width="{width}" height="{height}" fill="transparent"/>',
    ]
    for level in (0, 25, 50, 75, 100):
        y = y_at(float(level))
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width - right_margin}" y2="{y:.1f}" '
            f'stroke="currentColor" stroke-opacity="0.12" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{left - 6}" y="{y:.1f}" text-anchor="end" dominant-baseline="middle" '
            f'font-size="10" fill="currentColor" fill-opacity="0.55">{level}</text>'
        )
    label_every = max(1, math.ceil(len(weeks) / 8))
    for index, week in enumerate(weeks):
        if index % label_every != 0 and index != len(weeks) - 1:
            continue
        parts.append(
            f'<text x="{x_at(index):.1f}" y="{height - 8}" text-anchor="{_edge_anchor(index, len(weeks))}" '
            f'font-size="10" direction="ltr" unicode-bidi="embed" fill="currentColor" fill-opacity="0.55">'
            f"{week}</text>"
        )
    if len(coords) > 1:
        baseline = top + plot_h
        area_points = (
            f"{coords[0][0]:.1f},{baseline:.1f} "
            + " ".join(f"{x:.1f},{y:.1f}" for x, y in coords)
            + f" {coords[-1][0]:.1f},{baseline:.1f}"
        )
        parts.append(f'<polygon points="{area_points}" fill="{color}" fill-opacity="0.12"/>')
    line_points = " ".join(f"{x:.1f},{y:.1f}" for x, y in coords)
    parts.append(
        f'<polyline points="{line_points}" fill="none" stroke="{color}" '
        f'stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>'
    )
    for x, y in coords:
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{color}"/>')
    parts.append("</svg>")
    return "".join(parts)


def task_trend_grid(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build the per-task small-multiple cards for the leaderboard page.

    Args:
        history: Snapshots sorted oldest to newest.

    Returns:
        One dict per builtin task with ``name``, ``en``, ``fa`` and the
        rendered ``svg`` (empty string when the task has no archived data).
    """
    return [
        {
            "name": cls().name,
            "en": cls().title_en,
            "fa": cls().title_fa,
            "svg": task_trend_svg(history, cls().name),
        }
        for cls in builtin_task_classes()
    ]


def build_model_details(
    model: str,
    latest: dict[tuple[str, str], RunResult],
    rows: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Assemble per-task run details for one model's detail page.

    Args:
        model: Model identifier.
        latest: Latest run per (model, task) pair.
        rows: Leaderboard rows (for rank, CIs and the comparison radar).

    Returns:
        Template context dict, or ``None`` when the model has no runs.
    """
    row = next((r for r in rows if r["model"] == model), None)
    if row is None:
        return None
    task_names = [task_class().name for task_class in builtin_task_classes()]
    tasks_detail: list[dict[str, Any]] = []
    runs: list[RunResult] = []
    for task_name in task_names:
        result = latest.get((model, task_name))
        if result is None:
            continue
        runs.append(result)
        scorers = Counter(item.scorer for item in result.items)
        en, fa = TASK_META.get(task_name, (task_name, task_name))
        tasks_detail.append(
            {
                "task": task_name,
                "en": en,
                "fa": fa,
                "score": row["tasks"].get(task_name),
                "ci": row["task_cis"][task_name],
                "n_items": result.n_items,
                "n_cached": result.n_cached,
                # Before v0.9.0 item latency timed the scorer, not the model
                # call; such files carry no harness_version and show no latency.
                "mean_latency_ms": round(sum(item.latency_ms for item in result.items) / len(result.items), 1)
                if result.items and result.harness_version
                else None,
                "scorer": scorers.most_common(1)[0][0] if scorers else "—",
                "judge_model": result.judge_model or "—",
                "seed": result.seed,
            }
        )
    newest_run = max(runs, key=lambda run: run.finished_at)
    # Strengths and weaknesses: this model's score minus the field average
    # for each task (only tasks at least two models have scored).
    relative: list[dict[str, Any]] = []
    for detail in tasks_detail:
        field = [float(r["tasks"][detail["task"]]) for r in rows if detail["task"] in r["tasks"]]
        if len(field) >= 2 and detail["score"] is not None:
            average = sum(field) / len(field)
            relative.append(
                {
                    "task": detail["task"],
                    "en": detail["en"],
                    "fa": detail["fa"],
                    "score": detail["score"],
                    "field_avg": round(average, 1),
                    "delta": round(float(detail["score"]) - average, 1),
                }
            )
    relative.sort(key=lambda entry: entry["delta"], reverse=True)
    partner = next((r for r in rows if r["rank"] < row["rank"]), None)
    if partner is None:
        partner = next((r for r in rows if r["rank"] > row["rank"]), None)
    return {
        "model": model,
        "org": row["org"],
        "license": row["license"],
        "rank": row["rank"],
        "overall": row["overall"],
        "overall_ci": row["overall_ci"],
        "overall_pm": row["overall_pm"],
        "task_count": len(task_names),
        "tasks_detail": tasks_detail,
        "config": {
            "provider": newest_run.provider,
            "seed": newest_run.seed,
            "temperature": newest_run.temperature,
            "max_tokens": newest_run.max_tokens,
            "concurrency": newest_run.concurrency,
            "started_at": newest_run.started_at,
            "finished_at": newest_run.finished_at,
        },
        "radar": radar_svg([r for r in (row, partner) if r is not None]),
        "partner": partner["model"] if partner is not None else "",
        "strengths": [entry for entry in relative[:3] if entry["delta"] > 0],
        "weaknesses": [entry for entry in reversed(relative[-3:]) if entry["delta"] < 0],
        "field_size": len(rows),
    }


def generate_site(
    results_dir: Path,
    out_dir: Path,
    *,
    title: str = "PersianEval Leaderboard",
    history_dir: Path | None = None,
) -> Path:
    """Render the full static leaderboard site.

    Writes ``index.html`` (self-contained page), ``models/<slug>.html`` for
    every model (per-task CIs, judge provenance, run configuration) and
    ``data.json`` (aggregated rows plus the loaded history).

    Args:
        results_dir: Directory containing ``RunResult`` JSON files.
        out_dir: Destination directory for the site.
        title: Page title.
        history_dir: Optional directory of weekly archive snapshots; when
            given, the page renders the score-history chart and the
            current week is appended if not archived yet.

    Returns:
        Path of the generated ``index.html``.
    """
    results = collect_results(results_dir)
    rows = build_rows(results)
    history = load_history(history_dir) if history_dir is not None else []
    if results and history_dir is not None:
        live_week = seed_label(_mode_seed(results))
        if all(snapshot["week"] != live_week for snapshot in history):
            # A partially successful weekly matrix can leave old fallback
            # results in the table. Do not re-file them in the newer week.
            weekly = [result for result in results if seed_label(result.seed) == live_week]
            history.append(current_snapshot(weekly))
            history.sort(key=lambda snapshot: snapshot["week"])

    environment = Environment(
        loader=PackageLoader("persianeval", "leaderboard/templates"),
        lstrip_blocks=True,
        autoescape=select_autoescape(["html", "j2"]),
    )
    task_names = [cls().name for cls in builtin_task_classes()]
    latest: dict[tuple[str, str], RunResult] = {}
    for result in results:
        key = (result.model, result.task)
        current = latest.get(key)
        if current is None or result.finished_at >= current.finished_at:
            latest[key] = result

    template = environment.get_template("index.html.j2")
    html = template.render(
        title=title,
        rows=rows,
        task_labels=TASK_LABELS,
        task_sources=[
            {"name": cls().name, "min_samples": cls().min_samples, "fa": cls().title_fa, "en": cls().title_en}
            for cls in builtin_task_classes()
        ],
        radar=radar_svg(rows),
        history_markup=history_svg(history),
        history=history,
        trend_grid=task_trend_grid(history),
        task_names=task_names,
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        has_results=bool(rows),
        judges_note=judge_note(rows),
        coverage_note=coverage_note(rows),
        compare_data={
            "tasks": [list(label) for label in TASK_LABELS],
            "rows": [
                {key: row[key] for key in ("model", "overall", "overall_ci", "tasks", "task_cis")}
                for row in rows
            ],
        },
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    index_path = out_dir / "index.html"
    index_path.write_text(html, encoding="utf-8", newline="\n")

    data_payload: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "rows": rows,
    }
    if history:
        data_payload["history"] = history
    (out_dir / "data.json").write_text(
        json.dumps(data_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
        newline="\n",
    )

    if rows:
        models_dir = out_dir / "models"
        models_dir.mkdir(parents=True, exist_ok=True)
        model_template = environment.get_template("model.html.j2")
        for row in rows:
            details = build_model_details(str(row["model"]), latest, rows)
            if details is None:  # pragma: no cover - row and details share the source
                continue
            page_html = model_template.render(
                title=f"{row['model']} — {title}",
                details=details,
                model_trend=model_trend_svg(history, str(row["model"])),
                generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
            )
            (models_dir / f"{model_slug(str(row['model']))}.html").write_text(
                page_html, encoding="utf-8", newline="\n"
            )
    return index_path


if __name__ == "__main__":  # pragma: no cover
    generate_site(Path("results"), Path("leaderboard"))
