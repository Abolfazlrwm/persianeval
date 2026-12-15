"""Human-validation round: stratified sampling, review sheets, aggregation.

The benchmark's numbers are only as good as its items. This module turns
the "human validation round" from a one-off spreadsheet into a reproducible
pipeline (ROADMAP item 3):

1. ``stratified_sample`` picks a deterministic, stratified subset of a
   task's frozen items (strata come from the item metadata when available,
   e.g. ``family`` for code items or ``axis`` for bias items).
2. ``build_review_sheet`` writes the annotator material: a CSV for the
   maintainer (full provenance), a blind RTL HTML sheet (prompt, reference
   and response only — no model names, no scores, so annotators cannot
   anchor on them) and a JSONL log template with one pre-filled row per
   sampled item.
3. ``aggregate_reviews`` merges filled logs into a validation report:
   per-task verdict counts, ambiguity rate, pairwise Cohen's kappa between
   annotators and the conflicting-item list for adjudication.
"""

from __future__ import annotations

import csv
import html
import json
import random
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Any, Final

from persianeval.tasks.base import AbstractTask, Sample

#: Metadata keys tried in order for stratification (first present wins).
_STRATA_KEYS: Final[tuple[str, ...]] = (
    "family",
    "axis",
    "category",
    "group",
    "label",
    "topic",
    "template",
    "dialect",
)

_VALID_VERDICTS: Final[frozenset[str]] = frozenset({"accept", "reject", "ambiguous"})


def stratum_of(sample: Sample, *, key: str | None = None) -> str:
    """Return the stratum label for a sample.

    Args:
        sample: The frozen sample.
        key: Metadata key to group by; when ``None`` the first present key
            of the default list (family, axis, category, ...) wins.

    Returns:
        The stratum label, ``"(unstratified)"`` when no key applies.
    """
    for candidate in (key,) if key is not None else _STRATA_KEYS:
        value = sample.metadata.get(candidate)
        if isinstance(value, (str, int, float)) and not isinstance(value, bool) and str(value):
            return str(value)
    return "(unstratified)"


#: Backwards-compatible private alias.
_stratum_of = stratum_of

#: Public view of the default stratification keys, in priority order.
STRATA_KEYS: Final[tuple[str, ...]] = _STRATA_KEYS


def stratified_sample(samples: Iterable[Sample], n: int, *, seed: int) -> list[Sample]:
    """Pick ``n`` samples, one round-robin pass per stratum, deterministically.

    Strata are ordered by a seeded shuffle and their members by item id, so
    the same ``(samples, n, seed)`` always yields the same review set — the
    validation round is as reproducible as the eval runs.

    Args:
        samples: The task's frozen samples.
        n: Requested sample count (capped at ``len(samples)``).
        seed: RNG seed for the stratum ordering.

    Returns:
        The sampled list, ordered by item id.
    """
    pool = sorted(samples, key=lambda s: s.id)
    by_stratum: dict[str, list[Sample]] = defaultdict(list)
    for sample in pool:
        by_stratum[_stratum_of(sample)].append(sample)
    strata = sorted(by_stratum)
    random.Random(seed).shuffle(strata)
    picked: list[str] = []
    round_index = 0
    while len(picked) < min(n, len(pool)):
        for stratum in strata:
            if round_index < len(by_stratum[stratum]) and len(picked) < n:
                picked.append(by_stratum[stratum][round_index].id)
        round_index += 1
    return [sample for sample in pool if sample.id in set(picked)]


@dataclass(frozen=True, slots=True)
class ReviewRow:
    """One row of a review sheet: the item plus (optionally) its responses."""

    item_id: str
    task: str
    stratum: str
    prompt: str
    expected: str
    responses: dict[str, str] = field(default_factory=dict)  # model -> response
    scores: dict[str, float] = field(default_factory=dict)  # model -> score


@dataclass(frozen=True, slots=True)
class ReviewSheet:
    """A complete review round for one task."""

    task: str
    seed: int
    strata_used: list[str]
    rows: list[ReviewRow]

    def to_manifest(self) -> dict[str, Any]:
        """Provenance payload stored next to the sheet."""
        return {
            "task": self.task,
            "seed": self.seed,
            "strata": self.strata_used,
            "item_ids": [row.item_id for row in self.rows],
            "n_items": len(self.rows),
        }


def _latest_runs(results_dir: Path, task_name: str) -> dict[str, Any]:
    """Latest run result per model for one task, by ``finished_at``."""
    from persianeval.harness.results import RunResult, finish_key

    latest: dict[str, RunResult] = {}
    for path in sorted(results_dir.glob(f"{task_name}__*.json")):
        try:
            result = RunResult.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if result.task != task_name:
            continue
        current = latest.get(result.model)
        if current is None or finish_key(result) >= finish_key(current):
            latest[result.model] = result
    return latest


def build_review_sheet(
    task: AbstractTask,
    *,
    n: int,
    seed: int,
    results_dir: Path | None = None,
) -> ReviewSheet:
    """Sample the task and attach each sampled item's recorded responses.

    Args:
        task: The task under review.
        n: Number of items to review.
        seed: Sampling seed (use the weekly protocol seed for traceability).
        results_dir: When given, the latest recorded response per model is
            attached to every sampled item.

    Returns:
        The :class:`ReviewSheet` for this round.
    """
    sampled = stratified_sample(task.load_samples(), n, seed=seed)
    runs = _latest_runs(results_dir, task.name) if results_dir is not None else {}
    rows: list[ReviewRow] = []
    for sample in sampled:
        responses: dict[str, str] = {}
        scores: dict[str, float] = {}
        for model, result in runs.items():
            item = next((item for item in result.items if item.id == sample.id), None)
            if item is not None:
                responses[model] = item.response
                scores[model] = float(item.score)
        rows.append(
            ReviewRow(
                item_id=sample.id,
                task=task.name,
                stratum=_stratum_of(sample),
                prompt=sample.prompt,
                expected=sample.expected,
                responses=responses,
                scores=scores,
            )
        )
    return ReviewSheet(
        task=task.name,
        seed=seed,
        strata_used=sorted({_stratum_of(s) for s in sampled}),
        rows=rows,
    )


def write_review_sheet(sheet: ReviewSheet, out_dir: Path) -> dict[str, Path]:
    """Write the CSV (full provenance), blind HTML sheet and JSONL log template.

    Args:
        sheet: The review round to materialize.
        out_dir: Destination directory (created on demand).

    Returns:
        Mapping of artifact kind to written path: ``csv``, ``html`` and
        ``log_template``.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    base = f"{sheet.task}_seed{sheet.seed}"

    csv_path = out_dir / f"{base}_review.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        models = sorted({model for row in sheet.rows for model in row.responses})
        writer.writerow(["item_id", "task", "stratum", "prompt", "expected", "response", "model", "score"])
        for row in sheet.rows:
            for model in models:
                writer.writerow(
                    [
                        row.item_id,
                        row.task,
                        row.stratum,
                        row.prompt,
                        row.expected,
                        row.responses.get(model, ""),
                        model,
                        row.scores.get(model, ""),
                    ]
                )

    html_path = out_dir / f"{base}_review.html"
    html_path.write_text(_render_blind_html(sheet), encoding="utf-8", newline="\n")

    template_path = out_dir / f"{base}_log_template.jsonl"
    with template_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in sheet.rows:
            handle.write(
                json.dumps(
                    {
                        "item_id": row.item_id,
                        "task": sheet.task,
                        "annotator": "",
                        "verdict": "",
                        "issue_type": "",
                        "note": "",
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
    return {"csv": csv_path, "html": html_path, "log_template": template_path}


def _render_blind_html(sheet: ReviewSheet) -> str:
    """Render the blind annotator sheet: no model names, no scores."""
    parts: list[str] = [
        "<!DOCTYPE html>",
        '<html lang="fa" dir="rtl"><head><meta charset="utf-8">',
        f"<title>برگهٔ بازبینی — {html.escape(sheet.task)}</title>",
        "<style>",
        "  body { font-family: Vazirmatn, 'Segoe UI', Tahoma, sans-serif; max-width: 900px;",
        "         margin: 2rem auto; padding: 0 1rem; line-height: 1.8; color: #0f172a; }",
        "  .item { border: 1px solid #e2e8f0; border-radius: 12px; padding: 1rem 1.25rem;",
        "          margin: 1.25rem 0; }",
        "  .item h3 { margin: 0 0 .5rem; font-size: 1rem; direction: ltr; unicode-bidi: embed; }",
        "  pre { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px;",
        "        padding: .6rem .8rem; white-space: pre-wrap; font-size: .85rem; }",
        "  .label { font-size: .78rem; color: #64748b; margin: .6rem 0 .2rem; }",
        "</style></head><body>",
        f"<h1>برگهٔ بازبینی انسانی — {html.escape(sheet.task)}</h1>",
        f"<p>seed <bdi>{sheet.seed}</bdi> · {len(sheet.rows)} آیتم · حکم‌های مجاز: "
        "accept / reject / ambiguous</p>",
    ]
    for row in sheet.rows:
        parts.append('<div class="item">')
        parts.append(f"<h3>{row.item_id}</h3>")
        parts.append('<div class="label">صورت آیتم · Item</div>')
        parts.append(f"<pre>{html.escape(row.prompt)}</pre>")
        parts.append('<div class="label">پاسخ مرجع · Reference</div>')
        parts.append(f"<pre>{html.escape(row.expected)}</pre>")
        for position, (_model, response) in enumerate(sorted(row.responses.items()), start=1):
            parts.append(f'<div class="label">پاسخ مدل {position}</div>')
            parts.append(f"<pre>{html.escape(response)}</pre>")
        if not row.responses:
            parts.append('<div class="label">(پاسخی ثبت نشده — بازبینی فقط صورت آیتم)</div>')
        parts.append("</div>")
    parts.append("</body></html>")
    return "".join(parts)


@dataclass(frozen=True, slots=True)
class ValidationReport:
    """Aggregated outcome of one validation round."""

    n_logs: int
    verdicts: dict[str, Counter[str]]  # task -> verdict -> count
    kappa: dict[tuple[str, str], float | None]  # (annotator_a, annotator_b) -> kappa
    conflicts: list[dict[str, str]]  # item disagreements across annotators
    issue_counts: Counter[str]

    def to_dict(self) -> dict[str, Any]:
        """JSON-serializable report."""
        return {
            "n_logs": self.n_logs,
            "verdicts": {task: dict(counter) for task, counter in self.verdicts.items()},
            "kappa": {
                f"{a} vs {b}": (None if value is None else round(value, 4))
                for (a, b), value in self.kappa.items()
            },
            "conflicts": self.conflicts,
            "issue_counts": dict(self.issue_counts),
        }


def _cohen_kappa(a: list[str], b: list[str]) -> float | None:
    """Pairwise Cohen's kappa for two annotators over the same items.

    Returns ``None`` when kappa is undefined (degenerate agreement).
    """
    if len(a) != len(b) or not a:
        return None
    categories = sorted(set(a) | set(b))
    n = len(a)
    observed = sum(1 for x, y in zip(a, b, strict=True) if x == y) / n
    counts_a = Counter(a)
    counts_b = Counter(b)
    expected = sum(counts_a[c] * counts_b[c] for c in categories) / (n * n)
    if expected == 1.0:
        return None
    return (observed - expected) / (1.0 - expected)


def load_review_logs(paths: Iterable[Path]) -> list[dict[str, str]]:
    """Load annotator log rows from ``*.jsonl`` files, validating verdicts."""
    rows: list[dict[str, str]] = []
    for path in paths:
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{lineno}: invalid JSON ({exc})") from exc
            verdict = str(record.get("verdict", "")).strip().lower()
            if verdict and verdict not in _VALID_VERDICTS:
                raise ValueError(
                    f"{path}:{lineno}: verdict '{verdict}' is not one of accept/reject/ambiguous"
                )
            rows.append(
                {
                    key: str(record.get(key, ""))
                    for key in ("item_id", "task", "annotator", "verdict", "issue_type", "note")
                }
            )
    return rows


def aggregate_reviews(rows: list[dict[str, str]]) -> ValidationReport:
    """Aggregate validated log rows into a :class:`ValidationReport`."""
    completed = [row for row in rows if row["verdict"]]
    verdicts: dict[str, Counter[str]] = defaultdict(Counter)
    issue_counts: Counter[str] = Counter()
    for row in completed:
        verdicts[row["task"] or "(unknown)"][row["verdict"]] += 1
        if row["issue_type"]:
            issue_counts[row["issue_type"]] += 1

    by_item: dict[str, dict[str, str]] = defaultdict(dict)
    for row in completed:
        if row["item_id"] and row["annotator"]:
            by_item[row["item_id"]][row["annotator"]] = row["verdict"]

    kappa: dict[tuple[str, str], float | None] = {}
    conflicts: list[dict[str, str]] = []
    for annotator_a, annotator_b in combinations(sorted({r["annotator"] for r in completed}), 2):
        shared = sorted(
            item_id
            for item_id, verdicts_by_annotator in by_item.items()
            if annotator_a in verdicts_by_annotator and annotator_b in verdicts_by_annotator
        )
        if not shared:
            continue
        kappa[(annotator_a, annotator_b)] = _cohen_kappa(
            [by_item[item_id][annotator_a] for item_id in shared],
            [by_item[item_id][annotator_b] for item_id in shared],
        )
        for item_id in shared:
            va = by_item[item_id][annotator_a]
            vb = by_item[item_id][annotator_b]
            if va != vb:
                conflicts.append(
                    {
                        "item_id": item_id,
                        annotator_a: va,
                        annotator_b: vb,
                    }
                )
    return ValidationReport(
        n_logs=len(completed),
        verdicts=dict(verdicts),
        kappa=kappa,
        conflicts=conflicts,
        issue_counts=issue_counts,
    )


def format_report(report: ValidationReport) -> str:
    """Render the report as a fixed-width terminal table."""
    lines: list[str] = [f"reviewed verdicts: {report.n_logs}"]
    for task, counter in sorted(report.verdicts.items()):
        total = sum(counter.values())
        accept = counter.get("accept", 0)
        ambiguous = counter.get("ambiguous", 0)
        reject = counter.get("reject", 0)
        lines.append(
            f"{task:<32} accept {accept:>4} ({accept / total:>5.1%})  "
            f"ambiguous {ambiguous:>3}  reject {reject:>3}  n={total}"
        )
    for (annotator_a, annotator_b), value in sorted(report.kappa.items()):
        kappa_text = "n/a" if value is None else f"{value:+.3f}"
        lines.append(f"kappa {annotator_a} vs {annotator_b}: {kappa_text}")
    if report.issue_counts:
        issues = ", ".join(f"{issue}×{count}" for issue, count in report.issue_counts.most_common())
        lines.append(f"issues: {issues}")
    if report.conflicts:
        lines.append(f"conflicting items: {len(report.conflicts)} — adjudicate before v1")
        for conflict in report.conflicts[:10]:
            detail = ", ".join(
                f"{annotator}={verdict}" for annotator, verdict in conflict.items() if annotator != "item_id"
            )
            lines.append(f"  - {conflict['item_id']}: {detail}")
    return "\n".join(lines)


__all__ = [
    "ReviewRow",
    "ReviewSheet",
    "ValidationReport",
    "aggregate_reviews",
    "build_review_sheet",
    "format_report",
    "load_review_logs",
    "stratified_sample",
    "write_review_sheet",
]
