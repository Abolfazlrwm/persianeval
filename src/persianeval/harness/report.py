"""Per-run error analysis: accuracy by item category plus failure samples.

``persianeval report`` answers the first question anyone asks after a run —
*where* did the model fail? Items are joined with the frozen corpus by id
(result files do not carry item metadata), grouped by a metadata key
(``family``, ``category``, ``label``, ``direction``, ... — auto-detected by
default) and summarized with a 95% bootstrap interval for the overall score.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from typing import Any, Final

from jinja2 import Environment, PackageLoader, select_autoescape

from persianeval.harness.bootstrap import bootstrap_ci, stable_seed
from persianeval.harness.results import RunResult, harness_version
from persianeval.harness.scorers import normalize_text
from persianeval.harness.validation_round import STRATA_KEYS, stratum_of
from persianeval.tasks.base import AbstractTask, ScoringKind

#: Group label for result items whose id is not in the frozen corpus.
UNKNOWN_ITEM: Final[str] = "(not in corpus)"

#: Characters kept from a response/reference in the failure listing.
_SNIPPET_CHARS: Final[int] = 90


@dataclass(frozen=True, slots=True)
class GroupStat:
    """Aggregate over the items of one category."""

    key: str
    n: int
    n_passed: int
    mean_score: float

    @property
    def accuracy(self) -> float:
        """Fraction of passed items in the group."""
        return self.n_passed / self.n if self.n else 0.0


@dataclass(frozen=True, slots=True)
class RunReport:
    """Error-analysis summary of one run result."""

    task: str
    model: str
    provider: str
    seed: int
    n_items: int
    accuracy: float
    mean_score: float
    score_ci: tuple[float, float]
    group_by: str
    groups: list[GroupStat] = field(default_factory=list)
    failures: list[dict[str, Any]] = field(default_factory=list)
    n_failures: int = 0
    #: Failed items whose final response line contains the reference answer
    #: verbatim (exact/fuzzy tasks only) — usually an output-format problem,
    #: such as words after the final number, rather than a wrong answer.
    n_answer_present: int = 0

    def to_dict(self) -> dict[str, Any]:
        """JSON-serializable form (group accuracies included)."""
        payload = asdict(self)
        payload["score_ci"] = list(self.score_ci)
        payload["groups"] = [{**asdict(group), "accuracy": round(group.accuracy, 4)} for group in self.groups]
        return payload


def _contains_answer(expected: str, response: str, *, keep_zwnj: bool) -> bool:
    """Whether the reference occurs as whole tokens in the response's final line.

    Only the last non-empty line counts: step-by-step solutions often repeat
    the reference number as an intermediate value, which is not evidence of
    a formatting miss.
    """
    lines = [line for line in response.splitlines() if line.strip()]
    if not lines:
        return False
    reference = normalize_text(expected, keep_zwnj=keep_zwnj).split()
    candidate = normalize_text(lines[-1], keep_zwnj=keep_zwnj).split()
    if not reference or len(reference) > len(candidate):
        return False
    width = len(reference)
    return any(candidate[start : start + width] == reference for start in range(len(candidate) - width + 1))


def _snippet(text: str) -> str:
    """Collapse whitespace and truncate for a one-line listing."""
    flat = " ".join(text.split())
    return flat if len(flat) <= _SNIPPET_CHARS else flat[: _SNIPPET_CHARS - 1] + "…"


def build_report(
    result: RunResult, task: AbstractTask, *, group_by: str | None = None, max_failures: int = 5
) -> RunReport:
    """Build the error-analysis report for one run.

    Args:
        result: A loaded run result.
        task: The result's task (provides the frozen item metadata).
        group_by: Metadata key to group by; ``None`` auto-detects the first
            of family / axis / category / group / label / topic / ...
        max_failures: Number of failed items to list (lowest score first).

    Returns:
        The :class:`RunReport`.
    """
    samples = {sample.id: sample for sample in task.load_samples()}
    if group_by is None:
        # Resolve the default once, so the report names the key it used.
        group_by = next(
            (key for key in STRATA_KEYS if any(key in sample.metadata for sample in samples.values())),
            None,
        )
    grouped: dict[str, list[tuple[float, bool]]] = defaultdict(list)
    failed: list[tuple[float, str, str]] = []
    for item in result.items:
        sample = samples.get(item.id)
        key = stratum_of(sample, key=group_by) if sample is not None else UNKNOWN_ITEM
        grouped[key].append((float(item.score), item.passed))
        if not item.passed:
            failed.append((float(item.score), item.id, key))

    groups = sorted(
        (
            GroupStat(
                key=key,
                n=len(values),
                n_passed=sum(1 for _score, passed in values if passed),
                mean_score=round(sum(score for score, _passed in values) / len(values), 4),
            )
            for key, values in grouped.items()
        ),
        key=lambda group: (group.accuracy, -group.n, group.key),
    )

    by_id = {item.id: item for item in result.items}
    deterministic = task.scoring.kind is not ScoringKind.JUDGE
    keep_zwnj = task.scoring.normalize_keep_zwnj
    answer_present = {
        item_id
        for _score, item_id, _key in failed
        if deterministic
        and by_id[item_id].scorer != "sandbox"
        and _contains_answer(by_id[item_id].expected, by_id[item_id].response, keep_zwnj=keep_zwnj)
    }
    failures = [
        {
            "id": item_id,
            "group": key,
            "score": score,
            "expected": _snippet(by_id[item_id].expected),
            "response": _snippet(by_id[item_id].response),
            "expected_text": by_id[item_id].expected,
            "response_text": by_id[item_id].response,
            "answer_present": item_id in answer_present,
        }
        for score, item_id, key in sorted(failed)[: max(0, max_failures)]
    ]

    scores = [float(item.score) for item in result.items]
    n = len(scores)
    ci = bootstrap_ci(scores, seed=stable_seed(f"{result.model}|{result.task}")) if scores else (0.0, 0.0)
    return RunReport(
        task=result.task,
        model=result.model,
        provider=result.provider,
        seed=result.seed,
        n_items=n,
        accuracy=sum(1 for item in result.items if item.passed) / n if n else 0.0,
        mean_score=sum(scores) / n if n else 0.0,
        score_ci=(round(ci[0], 4), round(ci[1], 4)),
        group_by=group_by or "(none)",
        groups=groups,
        failures=failures,
        n_failures=len(failed),
        n_answer_present=len(answer_present),
    )


def format_report(report: RunReport) -> str:
    """Render a report as a plain-text table for the terminal."""
    lines = [
        f"{report.task} · {report.model} ({report.provider}) · seed {report.seed} · {report.n_items} items",
        f"accuracy {report.accuracy:.1%} · mean score {report.mean_score:.3f} · "
        f"95% CI [{report.score_ci[0]:.1%}, {report.score_ci[1]:.1%}]",
        "",
        f"by {report.group_by} (weakest first):",
        f"  {'group':<28} {'n':>4} {'passed':>7} {'accuracy':>9} {'mean':>7}",
    ]
    for group in report.groups:
        lines.append(
            f"  {group.key:<28} {group.n:>4} {group.n_passed:>7} "
            f"{group.accuracy:>9.1%} {group.mean_score:>7.3f}"
        )
    if report.n_answer_present:
        lines += [
            "",
            f"{report.n_answer_present} of {report.n_failures} failed items state the reference answer "
            "in their final line (likely output-format misses, e.g. extra words around the answer).",
        ]
    if report.failures:
        lines += [
            "",
            f"failures (showing {len(report.failures)} of {report.n_failures}, lowest score first):",
        ]
        for failure in report.failures:
            marker = "  [answer present]" if failure.get("answer_present") else ""
            lines.append(f"  {failure['id']} [{failure['group']}] score={failure['score']:.2f}{marker}")
            lines.append(f"    expected: {failure['expected']}")
            lines.append(f"    response: {failure['response']}")
    elif report.n_failures == 0:
        lines += ["", "no failed items."]
    return "\n".join(lines)


def render_html(report: RunReport, task: AbstractTask, *, result: RunResult | None = None) -> str:
    """Render a self-contained, shareable HTML page for a report.

    The page has no external assets or scripts (system fonts, inline CSS),
    reads right-to-left, and follows the reader's light/dark preference.

    Args:
        report: Output of :func:`build_report`.
        task: The report's task (titles).
        result: The underlying run, for provenance (harness version, time).

    Returns:
        The HTML document.
    """
    environment = Environment(
        loader=PackageLoader("persianeval", "leaderboard/templates"),
        autoescape=select_autoescape(["html", "j2"]),
    )
    return environment.get_template("report.html.j2").render(
        report=report,
        title_fa=task.title_fa,
        title_en=task.title_en,
        harness_version=result.harness_version if result is not None else "",
        finished_at=result.finished_at if result is not None else "",
        version=harness_version(),
    )
