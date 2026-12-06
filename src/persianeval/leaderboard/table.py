"""Leaderboard rows rendered for terminals, Markdown, CSV and JSON.

``persianeval scores`` prints the same ranking the static site shows, built
by :func:`persianeval.leaderboard.generate.build_rows`, so the two can never
disagree.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Sequence
from typing import Any, Final, Literal

from persianeval.leaderboard.generate import TASK_LABELS

#: Output formats accepted by :func:`render_scores`.
ScoresFormat = Literal["table", "markdown", "csv", "json"]
SCORES_FORMATS: Final[tuple[str, ...]] = ("table", "markdown", "csv", "json")

_PARTIAL_NOTE: Final[str] = "* fewer tasks than the best-covered model; overall not directly comparable"


def _task_columns(rows: Sequence[dict[str, Any]]) -> list[tuple[str, str]]:
    """``(task name, short label)`` for every task scored by at least one row."""
    return [(name, en) for name, en, _fa in TASK_LABELS if any(name in row["tasks"] for row in rows)]


def _cells(rows: Sequence[dict[str, Any]], *, with_tasks: bool) -> tuple[list[str], list[list[str]]]:
    header = ["#", "Model", "Overall", "95% CI", "Tasks"]
    columns = _task_columns(rows) if with_tasks else []
    header += [label for _name, label in columns]
    body: list[list[str]] = []
    for row in rows:
        low, high = row["overall_ci"]
        line = [
            str(row["rank"]),
            row["model"] + (" *" if row.get("partial") else ""),
            f"{row['overall']:.1f}",
            f"{low:.1f}-{high:.1f}",
            f"{row['n_tasks']}/{row['total_tasks']}",
        ]
        line += [f"{row['tasks'][name]:.1f}" if name in row["tasks"] else "-" for name, _label in columns]
        body.append(line)
    return header, body


def _plain_table(header: list[str], body: list[list[str]]) -> str:
    widths = [max(len(line[index]) for line in [header, *body]) for index in range(len(header))]

    # Text columns (model) left-aligned, numbers right-aligned.
    def fmt(line: list[str]) -> str:
        return "  ".join(
            cell.ljust(widths[index]) if index == 1 else cell.rjust(widths[index])
            for index, cell in enumerate(line)
        )

    rule = "  ".join("-" * width for width in widths)
    return "\n".join([fmt(header), rule, *(fmt(line) for line in body)])


def _markdown(header: list[str], body: list[list[str]]) -> str:
    align = ["--:", ":--", "--:", ":-:", ":-:"] + ["--:"] * (len(header) - 5)
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join(align) + "|"]
    lines += ["| " + " | ".join(cell.replace("|", "\\|") for cell in line) + " |" for line in body]
    return "\n".join(lines)


def _csv(rows: Sequence[dict[str, Any]], *, with_tasks: bool) -> str:
    columns = _task_columns(rows) if with_tasks else []
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        ["rank", "model", "org", "license", "overall", "ci_low", "ci_high", "n_tasks", "total_tasks"]
        + [name for name, _label in columns]
    )
    for row in rows:
        writer.writerow(
            [
                row["rank"],
                row["model"],
                row["org"],
                row["license"],
                row["overall"],
                row["overall_ci"][0],
                row["overall_ci"][1],
                row["n_tasks"],
                row["total_tasks"],
            ]
            + [row["tasks"].get(name, "") for name, _label in columns]
        )
    return buffer.getvalue().rstrip("\n")


def _json(rows: Sequence[dict[str, Any]]) -> str:
    keys = ("rank", "model", "org", "license", "overall", "overall_ci", "n_tasks", "total_tasks", "partial")
    payload = [
        {key: row[key] for key in keys} | {"tasks": row["tasks"], "task_cis": row["task_cis"]} for row in rows
    ]
    return json.dumps(payload, ensure_ascii=False, indent=2)


def render_scores(
    rows: Sequence[dict[str, Any]], fmt: ScoresFormat = "table", *, with_tasks: bool = False
) -> str:
    """Render leaderboard rows in one of :data:`SCORES_FORMATS`.

    Args:
        rows: Output of :func:`~persianeval.leaderboard.generate.build_rows`.
        fmt: ``table`` (aligned text), ``markdown``, ``csv`` or ``json``.
        with_tasks: Add one column per scored task (JSON always includes them).

    Returns:
        The rendered text, without a trailing newline.
    """
    if fmt == "json":
        return _json(rows)
    if fmt == "csv":
        return _csv(rows, with_tasks=with_tasks)
    header, body = _cells(rows, with_tasks=with_tasks)
    rendered = _markdown(header, body) if fmt == "markdown" else _plain_table(header, body)
    if any(row.get("partial") for row in rows):
        rendered += "\n\n" + _PARTIAL_NOTE
    return rendered
