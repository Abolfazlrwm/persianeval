"""Explicit result schemas (pydantic) with JSON and Parquet persistence."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from functools import cache
from importlib import metadata
from pathlib import Path
from typing import Any, Final

from pydantic import BaseModel, Field

#: Version of the on-disk result schema; bumped on breaking changes.
SCHEMA_VERSION: Final[str] = "1.0"


class ItemResult(BaseModel):
    """Scored outcome for a single sample."""

    id: str
    score: float
    passed: bool
    response: str
    expected: str
    scorer: str
    details: dict[str, Any] = Field(default_factory=dict)
    latency_ms: float = 0.0
    cached: bool = False
    #: Token usage of the evaluated model's call, when the provider reports it.
    input_tokens: int | None = None
    output_tokens: int | None = None


class RunResult(BaseModel):
    """Complete, self-describing output of one evaluation run."""

    schema_version: str = SCHEMA_VERSION
    run_id: str
    task: str
    model: str
    provider: str
    judge_model: str = ""
    org: str = ""
    license: str = ""
    seed: int
    temperature: float
    max_tokens: int
    concurrency: int
    started_at: str
    finished_at: str
    n_items: int
    n_cached: int = 0
    metrics: dict[str, float] = Field(default_factory=dict)
    items: list[ItemResult] = Field(default_factory=list)
    #: persianeval version that produced the run (empty for files written
    #: before v0.9.0, which did not record it). Additive and optional, so
    #: schema 1.0 readers and writers stay compatible in both directions.
    harness_version: str = ""


def parse_timestamp(raw: str) -> datetime:
    """Parse an ISO-8601 timestamp, assuming UTC for naive values.

    Args:
        raw: Timestamp string from a result file.

    Returns:
        A timezone-aware datetime.

    Raises:
        ValueError: If the string is not valid ISO-8601.
    """
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def finish_key(result: RunResult) -> tuple[bool, datetime]:
    """Order valid runs by instant; never let a malformed legacy date outrank one."""
    try:
        return True, parse_timestamp(result.finished_at)
    except ValueError:
        return False, datetime.min.replace(tzinfo=UTC)


def latest_runs(results: list[RunResult]) -> dict[tuple[str, str], RunResult]:
    """Latest run per (model, task), keeping the last input on an exact tie."""
    latest: dict[tuple[str, str], RunResult] = {}
    for result in results:
        key = (result.model, result.task)
        current = latest.get(key)
        if current is None or finish_key(result) >= finish_key(current):
            latest[key] = result
    return latest


@cache
def harness_version() -> str:
    """Return the installed persianeval version (``0.0.0.dev0`` from a bare checkout)."""
    try:
        return metadata.version("persianeval")
    except metadata.PackageNotFoundError:  # pragma: no cover - source checkout without install
        return "0.0.0.dev0"


def utc_now_iso() -> str:
    """Return the current UTC time as an ISO-8601 string."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def save_json(result: RunResult, path: Path) -> Path:
    """Persist a run result as UTF-8 JSON.

    Args:
        result: The run to persist.
        path: Destination file (parent directories are created).

    Returns:
        The written path.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json(indent=2), encoding="utf-8", newline="\n")
    return path


def load_json(path: Path) -> RunResult:
    """Load a run result from JSON.

    Args:
        path: Source file.

    Returns:
        The validated :class:`RunResult`.
    """
    return RunResult.model_validate_json(path.read_text(encoding="utf-8"))


def save_parquet(result: RunResult, path: Path) -> Path:
    """Persist the run's items (plus run metadata) as Parquet.

    Args:
        result: The run to persist.
        path: Destination file (parent directories are created).

    Returns:
        The written path.

    Raises:
        RuntimeError: If ``pyarrow`` is not importable.
    """
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError as exc:  # pragma: no cover - pyarrow is a core dependency
        msg = "pyarrow is required for Parquet output: pip install pyarrow"
        raise RuntimeError(msg) from exc

    rows: list[dict[str, Any]] = []
    for item in result.items:
        rows.append(
            {
                "run_id": result.run_id,
                "task": result.task,
                "model": result.model,
                "provider": result.provider,
                "org": result.org,
                "license": result.license,
                "seed": result.seed,
                "temperature": result.temperature,
                "harness_version": result.harness_version,
                "item_id": item.id,
                "score": item.score,
                "passed": item.passed,
                "response": item.response,
                "expected": item.expected,
                "scorer": item.scorer,
                "details_json": json.dumps(item.details, ensure_ascii=False),
                "latency_ms": item.latency_ms,
                "cached": item.cached,
                "input_tokens": item.input_tokens,
                "output_tokens": item.output_tokens,
            }
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pylist(rows)
    pq.write_table(table, path, compression="snappy")
    return path


def model_slug(model: str) -> str:
    """Return a filesystem-safe slug for a model identifier."""
    return "".join(char if char.isalnum() or char in "-._" else "-" for char in model).strip("-")
