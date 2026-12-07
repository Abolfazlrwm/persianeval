"""Typer-based command line interface for PersianEval.

Examples:
    persianeval tasks
    persianeval run --task reasoning --provider openai --model gpt-4o --rpm 60
    persianeval run --task all --provider ollama --model qwen2.5:1.5b-instruct --limit 20
    persianeval report results/reasoning__gpt-4o.json --by family --html report.html
    persianeval scores results --tasks --format markdown
    persianeval run --task spelling --provider ollama --model qwen2.5:7b-instruct
    persianeval leaderboard --results-dir results --out leaderboard
    persianeval validate-results results
    persianeval compare glm-4-plus qwen2.5:1.5b-instruct
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from enum import StrEnum
from importlib import metadata
from pathlib import Path
from typing import Annotated, Final, cast

import typer
from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, TaskID, TextColumn, TimeElapsedColumn

from persianeval.harness.bootstrap import (
    bootstrap_ci,
    bootstrap_ci_stratified,
    permutation_paired_p,
    permutation_paired_p_stratified,
    significance_marker,
    stable_seed,
)
from persianeval.harness.providers import PROVIDER_NAMES, ProviderError, create_provider
from persianeval.harness.results import ItemResult, RunResult, load_json, model_slug, save_json, save_parquet
from persianeval.harness.runner import run_task
from persianeval.harness.sandbox import SANDBOX_SUPPORTED
from persianeval.harness.validation import collect_json_files, validate_file
from persianeval.leaderboard.generate import build_rows, collect_results, current_snapshot, generate_site
from persianeval.leaderboard.table import SCORES_FORMATS, ScoresFormat
from persianeval.tasks import AbstractTask, get_task

app: Final[typer.Typer] = typer.Typer(
    name="persianeval",
    help="Open-source benchmark for Persian (Farsi) LLMs.",
    no_args_is_help=True,
    add_completion=True,
    pretty_exceptions_show_locals=False,
)

_LOGGING_FORMAT: Final[str] = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"persianeval {metadata.version('persianeval')}")
        raise typer.Exit


@app.command()
def doctor(
    cache_dir: Annotated[Path, typer.Option(help="Response cache directory to inspect.")] = Path(
        ".persianeval_cache"
    ),
    network: Annotated[
        bool,
        typer.Option("--network", help="Also check that the Ollama server (OLLAMA_BASE_URL) is reachable."),
    ] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print the checks as JSON.")] = False,
) -> None:
    """Check the installation: versions, dataset integrity, API keys, sandbox, cache.

    Dataset files are verified against the published SHA256SUMS, so a
    modified local corpus is caught before it produces incomparable scores.
    API keys are reported as set or unset, never printed. Exits 1 if any
    check fails.
    """
    from persianeval.harness.doctor import as_dicts, run_checks

    checks = run_checks(cache_dir=cache_dir, network=network)
    if as_json:
        typer.echo(json.dumps(as_dicts(checks), ensure_ascii=False, indent=2))
    else:
        colors = {"ok": typer.colors.GREEN, "warn": typer.colors.YELLOW, "fail": typer.colors.RED}
        width = max(len(check.name) for check in checks)
        for check in checks:
            label = typer.style(f"{check.status.upper():<4}", fg=colors[check.status], bold=True)
            typer.echo(f"{label}  {check.name:<{width}}  {check.detail}")
    if any(check.status == "fail" for check in checks):
        raise typer.Exit(code=1)


@app.command()
def tasks() -> None:
    """List all registered evaluation tasks."""
    from persianeval.tasks import all_task_classes

    typer.echo(f"{'TASK':<28} {'MIN SAMPLES':>11}  TITLE")
    for task_class in all_task_classes().values():
        instance = task_class()
        typer.echo(
            f"{instance.name:<28} {instance.min_samples:>11}  {instance.title_en} — {instance.title_fa}"
        )


def _configure_logging(verbose: bool) -> None:
    """INFO-level logs on request; otherwise warnings only.

    httpx logs every request at INFO, which buried the run summary under
    hundreds of lines on a normal run.
    """
    logging.basicConfig(level=logging.INFO if verbose else logging.WARNING, format=_LOGGING_FORMAT)
    if not verbose:
        logging.getLogger("httpx").setLevel(logging.WARNING)


class _ProgressBar:
    """Per-task progress on stderr; silent when stderr is not a terminal."""

    def __init__(self, label: str, total: int, *, enabled: bool) -> None:
        self._progress: Progress | None = None
        self._task_id: TaskID | None = None
        self._label = label
        self._cached = 0
        if enabled and sys.stderr.isatty():
            self._progress = Progress(
                TextColumn("[bold]{task.description}"),
                BarColumn(),
                MofNCompleteColumn(),
                TextColumn("{task.fields[cached]} cached"),
                TimeElapsedColumn(),
                console=Console(stderr=True),
                transient=True,
            )
            self._progress.start()
            self._task_id = self._progress.add_task(label, total=total, cached=0)

    def advance(self, item: ItemResult) -> None:
        if self._progress is None or self._task_id is None:
            return
        self._cached += int(item.cached)
        self._progress.update(self._task_id, advance=1, cached=self._cached)

    def close(self) -> None:
        if self._progress is not None:
            self._progress.stop()
            self._progress = None


def _planned_items(task: AbstractTask, limit: int | None, max_requests: int | None) -> int:
    """Number of items run_task will evaluate (mirrors its subset rules)."""
    count = len(task.load_samples())
    for cap in (limit, max_requests):
        if cap is not None:
            count = min(count, cap)
    return count


def _resolve_tasks(values: list[str]) -> list[AbstractTask]:
    """Expand ``--task`` values (repeatable, comma-separated, ``all``) into tasks.

    Order follows the command line; duplicates are dropped; ``all`` expands
    to every registered task in canonical order.

    Raises:
        KeyError: On an unknown task name (message lists the valid names).
    """
    from persianeval.tasks import all_task_classes

    registry = all_task_classes()
    names: list[str] = []
    for value in values:
        for raw in value.split(","):
            name = raw.strip()
            if not name:
                continue
            expanded = list(registry) if name == "all" else [name]
            for candidate in expanded:
                if candidate not in names:
                    names.append(candidate)
    if not names:
        msg = "no task given; pass --task <name> (repeatable or comma-separated) or --task all"
        raise KeyError(msg)
    return [get_task(name) for name in names]


def _result_stem(task_name: str, model: str) -> str:
    """File stem for a run's outputs: ``<task>__<model-slug>``.

    ``model_slug`` keeps only ``[A-Za-z0-9._-]``, so a model identifier can
    never introduce a path separator (``/`` or Windows ``\\``) into the
    output path. Typical identifiers map exactly as before
    (``qwen2.5:1.5b-instruct`` -> ``qwen2.5-1.5b-instruct``).
    """
    return f"{task_name}__{model_slug(model) or 'model'}"


@app.command()
def run(
    task: Annotated[
        list[str],
        typer.Option(
            help="Task name(s) (see `persianeval tasks`): repeat the option, comma-separate, "
            "or pass `all` to run every registered task in sequence."
        ),
    ],
    model: Annotated[str, typer.Option(help="Model identifier, e.g. gpt-4o or qwen2.5:7b-instruct.")],
    judge_model: Annotated[
        str | None,
        typer.Option(
            "--judge-model",
            help="Separate judge model for JUDGE-scored tasks (same provider class as the "
            "evaluation provider). Defaults to the evaluated model itself; the judge "
            "used is recorded in every result file as judge_model.",
        ),
    ] = None,
    provider: Annotated[str, typer.Option(help=f"One of: {', '.join(PROVIDER_NAMES)}.")] = "openai",
    base_url: Annotated[
        str | None,
        typer.Option(
            help="Endpoint override; required for `compatible` (the part before /chat/completions)."
        ),
    ] = None,
    api_key_env: Annotated[
        str | None,
        typer.Option(
            "--api-key-env",
            help="Environment variable that holds the API key, overriding the provider default "
            "(e.g. OPENROUTER_API_KEY). The key itself is never passed on the command line.",
        ),
    ] = None,
    org: Annotated[str, typer.Option(help="Organization metadata for the leaderboard.")] = "",
    license_id: Annotated[str, typer.Option("--license", help="Model license metadata.")] = "",
    limit: Annotated[int | None, typer.Option(min=1, help="Seeded random subset size.")] = None,
    max_requests: Annotated[
        int | None,
        typer.Option("--max-requests", min=1, help="Hard cap on evaluated items per task (API budget)."),
    ] = None,
    max_requests_per_minute: Annotated[
        int | None,
        typer.Option("--max-requests-per-minute", "--rpm", min=1, help="Per-provider rate limit (RPM)."),
    ] = None,
    max_tokens: Annotated[int, typer.Option(min=1, help="Completion budget per item.")] = 1024,
    concurrency: Annotated[int, typer.Option(min=1, help="Maximum in-flight API requests.")] = 4,
    sandboxed_code: Annotated[
        bool,
        typer.Option(
            "--sandboxed-code",
            help="Experimental trusted-local execution in a resource-limited subprocess, "
            "not a security sandbox. Never use with untrusted model output or on a host "
            "with secrets. Public weekly leaderboard does not enable this. Falls back "
            "to the task's own scorer for items without executable tests. POSIX only.",
        ),
    ] = False,
    request_timeout: Annotated[
        float,
        typer.Option(
            "--request-timeout",
            min=1.0,
            help="Per-request HTTP timeout in seconds. CPU-served local models (Ollama on a "
            "runner without a GPU) routinely need more than the 120s default.",
        ),
    ] = 120.0,
    seed: Annotated[int, typer.Option(help="RNG seed for subset selection.")] = 42,
    temperature: Annotated[
        float, typer.Option(min=0.0, max=2.0, help="Sampling temperature (default 0.0).")
    ] = 0.0,
    out_dir: Annotated[Path, typer.Option("--out", help="Directory for result files.")] = Path("results"),
    cache_dir: Annotated[Path, typer.Option(help="Response cache directory.")] = Path(".persianeval_cache"),
    no_cache: Annotated[bool, typer.Option(help="Disable the response and judge-verdict caches.")] = False,
    verbose: Annotated[
        bool, typer.Option("--verbose", "-v", help="Log every request and cache event.")
    ] = False,
    progress: Annotated[
        bool,
        typer.Option("--progress/--no-progress", help="Progress bar on stderr (interactive terminals only)."),
    ] = True,
) -> None:
    """Evaluate one or more tasks against a model and write JSON + Parquet results.

    Tasks run in sequence and share one provider (and therefore one rate
    limiter). Each task's results are written as soon as it finishes, so a
    later failure never discards earlier work; the command exits 1 if any
    task failed. Re-running the same command reuses cached responses and
    judge verdicts, so a retry only pays for what is missing.
    """
    _configure_logging(verbose)
    if sandboxed_code and not SANDBOX_SUPPORTED:
        typer.secho(
            "error: --sandboxed-code requires a POSIX platform (Linux/macOS); it is unavailable here",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)
    try:
        task_objs = _resolve_tasks(task)
        provider_obj = create_provider(
            provider,
            model,
            base_url=base_url,
            api_key_env=api_key_env,
            rpm=max_requests_per_minute,
            timeout_s=request_timeout,
        )
        judge_provider_obj = None
        if judge_model is not None and judge_model != model:
            judge_provider_obj = create_provider(
                provider,
                judge_model,
                base_url=base_url,
                api_key_env=api_key_env,
                rpm=max_requests_per_minute,
                timeout_s=request_timeout,
            )
            # Same endpoint, same budget: --rpm caps model and judge together.
            judge_provider_obj.share_rate_limit(provider_obj)
    except (KeyError, ProviderError, ValueError) as exc:
        message = exc.args[0] if isinstance(exc, KeyError) and exc.args else exc
        typer.secho(f"error: {message}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from exc

    typer.echo(
        f"tasks={','.join(t.name for t in task_objs)} provider={provider_obj.provider_name} model={model} "
        f"judge={judge_provider_obj.model if judge_provider_obj is not None else model} "
        f"seed={seed} temperature={temperature} concurrency={concurrency} "
        f"sandbox={sandboxed_code}"
    )

    completed: list[tuple[str, RunResult, Path]] = []
    failed: list[tuple[str, str]] = []

    async def _run_all_and_close() -> None:
        """Run every task and close the providers inside the same event loop.

        httpx/anyio async primitives are bound to the event loop that created
        them; closing the client from a second ``asyncio.run`` loop raised
        ``RuntimeError: Event loop is closed`` after a successful run, which
        made the CLI exit non-zero *before* ``save_json`` and silently
        discarded the finished run's results (leaderboard postmortem
        2026-11-17: every judge-scored task lost its results on all 3 retry
        attempts because judge calls were never cache hits).
        """
        try:
            for task_obj in task_objs:
                bar = _ProgressBar(
                    task_obj.name, _planned_items(task_obj, limit, max_requests), enabled=progress
                )
                try:
                    result = await run_task(
                        task_obj,
                        provider_obj,
                        judge_provider=judge_provider_obj,
                        limit=limit,
                        max_requests=max_requests,
                        seed=seed,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        concurrency=concurrency,
                        cache_root=None if no_cache else cache_dir,
                        org=org,
                        license_id=license_id,
                        sandbox_code=sandboxed_code,
                        on_item=bar.advance,
                    )
                except (ProviderError, RuntimeError) as exc:
                    bar.close()
                    failed.append((task_obj.name, str(exc)))
                    typer.secho(f"error: task {task_obj.name} failed: {exc}", fg=typer.colors.RED, err=True)
                    continue
                bar.close()
                stem = _result_stem(result.task, model)
                json_path = save_json(result, out_dir / f"{stem}.json")
                save_parquet(result, out_dir / f"{stem}.parquet")
                completed.append((task_obj.name, result, json_path))
                _echo_run_summary(result, json_path)
        finally:
            await provider_obj.aclose()
            if judge_provider_obj is not None:
                await judge_provider_obj.aclose()

    asyncio.run(_run_all_and_close())

    if len(task_objs) > 1:
        typer.echo("=" * 56)
        typer.echo(f"{'task':<30} {'accuracy':>9} {'items':>6} {'cached':>7}")
        for name, result, _path in completed:
            accuracy = result.metrics.get("accuracy", 0.0)
            typer.echo(f"{name:<30} {accuracy:>9.1%} {result.n_items:>6} {result.n_cached:>7}")
        for name, _message in failed:
            typer.echo(f"{name:<30} {'FAILED':>9}")
    if failed:
        typer.secho(
            f"{len(failed)} of {len(task_objs)} task(s) failed; re-run the same command to retry — cached "
            "responses and judge verdicts are reused.",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=1)


def _echo_run_summary(result: RunResult, json_path: Path) -> None:
    """Print the per-task summary block after a successful run."""
    accuracy = result.metrics.get("accuracy", 0.0)
    mean_score = result.metrics.get("mean_score", 0.0)
    typer.echo("-" * 56)
    typer.echo(f"task     : {result.task}")
    typer.echo(f"accuracy : {accuracy:.2%}   mean score: {mean_score:.3f}")
    typer.echo(f"items    : {result.n_items} ({result.n_cached} served from cache)")
    if "input_tokens" in result.metrics or "output_tokens" in result.metrics:
        tokens_in = int(result.metrics.get("input_tokens", 0))
        tokens_out = int(result.metrics.get("output_tokens", 0))
        typer.echo(f"tokens   : {tokens_in:,} in / {tokens_out:,} out (evaluated model)")
    typer.echo(f"results  : {json_path}")
    typer.echo(f"results  : {json_path.with_suffix('.parquet')}")


@app.command()
def report(
    result_file: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="A run-result JSON file (results/*.json).")
    ],
    by: Annotated[
        str | None,
        typer.Option(
            "--by",
            help="Item metadata key to group by (e.g. family, category, label, direction, "
            "register, unfaithful_type). Default: auto-detect.",
        ),
    ] = None,
    failures: Annotated[int, typer.Option(min=0, help="Number of failed items to list.")] = 5,
    as_json: Annotated[bool, typer.Option("--json", help="Print the report as JSON.")] = False,
    html: Annotated[
        Path | None,
        typer.Option("--html", dir_okay=False, help="Also write a self-contained HTML report to this file."),
    ] = None,
) -> None:
    """Error analysis for one run: accuracy per item category plus failed items.

    Items are joined with the frozen corpus by id to recover their metadata
    (family, category, label, ...); groups are listed weakest first, the
    overall score carries a 95% bootstrap interval.
    """
    from persianeval.harness.report import build_report, format_report

    try:
        result = load_json(result_file)
    except (OSError, ValueError) as exc:
        summary = str(exc).split("For more information", maxsplit=1)[0].strip()
        typer.secho(f"error: not a valid RunResult JSON file: {summary}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from exc
    try:
        task_obj = get_task(result.task)
    except KeyError as exc:
        typer.secho(f"error: {exc.args[0] if exc.args else exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from exc
    run_report = build_report(result, task_obj, group_by=by, max_failures=failures)
    if as_json:
        typer.echo(json.dumps(run_report.to_dict(), ensure_ascii=False, indent=2))
    else:
        typer.echo(format_report(run_report))
    if html is not None:
        from persianeval.harness.report import render_html

        html.parent.mkdir(parents=True, exist_ok=True)
        html.write_text(render_html(run_report, task_obj, result=result), encoding="utf-8", newline="\n")
        typer.echo(f"html report written to {html}", err=as_json)


@app.command()
def scores(
    results_dir: Annotated[
        Path,
        typer.Argument(exists=True, file_okay=False, help="Directory of run-result JSON files."),
    ] = Path("results"),
    output_format: Annotated[
        str,
        typer.Option("--format", "-f", help=f"Output format: {', '.join(SCORES_FORMATS)}."),
    ] = "table",
    with_tasks: Annotated[bool, typer.Option("--tasks", help="One column per scored task.")] = False,
    top: Annotated[int | None, typer.Option(min=1, help="Show only the first N models.")] = None,
) -> None:
    """Rank the models in a results directory, as the leaderboard does.

    Overall = mean of per-task accuracies with a stratified 95% bootstrap
    interval; the latest run per (model, task) wins. Markdown/CSV/JSON
    output is ready to paste into a report or feed into other tools.
    """
    from persianeval.leaderboard.table import render_scores

    if output_format not in SCORES_FORMATS:
        typer.secho(
            f"error: unknown format '{output_format}'; expected one of: {', '.join(SCORES_FORMATS)}",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)
    rows = build_rows(collect_results(results_dir))
    if not rows:
        typer.secho(f"error: no valid run results in {results_dir}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2)
    fmt = cast(ScoresFormat, output_format)  # validated against SCORES_FORMATS above
    typer.echo(render_scores(rows[:top] if top else rows, fmt, with_tasks=with_tasks))


@app.command()
def leaderboard(
    results_dir: Annotated[
        Path, typer.Option(exists=True, file_okay=False, help="Directory containing *.json run results.")
    ],
    out: Annotated[Path, typer.Option(help="Output directory for the static site.")] = Path("leaderboard"),
    title: Annotated[str, typer.Option(help="Site title.")] = "PersianEval Leaderboard",
    history_dir: Annotated[
        Path | None,
        typer.Option(
            "--history-dir",
            help="Directory of weekly archive snapshots (*.json) to render the score-history chart.",
        ),
    ] = None,
) -> None:
    """Build the static leaderboard site from run results."""
    index_path = generate_site(results_dir, out, title=title, history_dir=history_dir)
    typer.echo(f"leaderboard written to {index_path}")


@app.command("history")
def history(
    results_dir: Annotated[
        Path, typer.Option(exists=True, file_okay=False, help="Directory containing *.json run results.")
    ],
    out: Annotated[Path, typer.Option(help="Directory for the weekly snapshot file.")] = Path("history"),
) -> None:
    """Write the current week's leaderboard snapshot for the weekly archive.

    The snapshot is keyed by the protocol seed (ISO year-week, ADR 0003),
    so re-running it against the same results is byte-identical and the
    weekly archive commit on the ``data`` branch stays clean.
    """
    snapshot = current_snapshot(collect_results(results_dir))
    if not snapshot:
        typer.secho("error: no valid run results found", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{snapshot['week']}.json"
    path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    typer.echo(f"history snapshot written to {path} (week {snapshot['week']})")


def _latest_runs(results: list[RunResult]) -> dict[tuple[str, str], RunResult]:
    """Keep the latest run per (model, task) pair by ``finished_at``."""
    latest: dict[tuple[str, str], RunResult] = {}
    for result in results:
        key = (result.model, result.task)
        current = latest.get(key)
        if current is None or result.finished_at >= current.finished_at:
            latest[key] = result
    return latest


def _fmt_ci(bounds: tuple[float, float]) -> str:
    """Format CI bounds in percent as ``[lo, hi]``."""
    return f"[{bounds[0] * 100:+.1f}, {bounds[1] * 100:+.1f}]"


class ComparisonMetric(StrEnum):
    """Choose what each matched item contributes to the paired test."""

    MEAN_SCORE = "mean-score"
    ACCURACY = "accuracy"

    def value_for(self, item: ItemResult) -> float:
        return float(item.passed) if self is ComparisonMetric.ACCURACY else item.score


@app.command()
def compare(
    model_a: Annotated[str, typer.Argument(help="First model identifier, e.g. glm-4-plus.")],
    model_b: Annotated[str, typer.Argument(help="Second model identifier.")],
    results_dir: Annotated[
        Path, typer.Option(exists=True, file_okay=False, help="Directory containing *.json run results.")
    ] = Path("results"),
    resamples: Annotated[
        int, typer.Option(min=200, help="Bootstrap resamples / permutations per comparison.")
    ] = 10_000,
    metric: Annotated[
        ComparisonMetric,
        typer.Option(help="Compare per-item scores (default) or the pass/fail accuracy shown on the board."),
    ] = ComparisonMetric.MEAN_SCORE,
) -> None:
    """Head-to-head comparison of two models with paired statistics.

    For every task both models evaluated, items are paired by id and the
    report shows the score gap with a 95% bootstrap CI of the difference
    plus a two-sided paired sign-flip permutation p-value. The overall row
    is the mean over shared tasks (the leaderboard definition), with a
    stratified interval.
    """
    if model_a == model_b:
        typer.secho("error: pick two different models", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2)

    latest = _latest_runs(collect_results(results_dir))
    available = sorted({model for model, _task in latest})
    for model in (model_a, model_b):
        if model not in available:
            typer.secho(
                f"error: model '{model}' has no results; available: {', '.join(available) or '(none)'}",
                fg=typer.colors.RED,
                err=True,
            )
            raise typer.Exit(code=2)

    runs_a = {task: run for (model, task), run in latest.items() if model == model_a}
    runs_b = {task: run for (model, task), run in latest.items() if model == model_b}
    shared = sorted(set(runs_a) & set(runs_b))
    if not shared:
        typer.secho(
            f"error: '{model_a}' and '{model_b}' share no task ({len(runs_a)} vs {len(runs_b)} tasks run)",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)

    diffs_by_task: dict[str, list[float]] = {}
    means_a: list[float] = []
    means_b: list[float] = []
    header = (
        f"{'task':<30} {'n':>4} {'A%':>7} {'B%':>7} {'delta%':>8}   "
        f"{'95% CI of delta':<18} {'p(perm)':>8}  sig"
    )
    typer.echo(f"{model_a} (A)  vs  {model_b} (B)   —   metric: {metric.value}   —   results: {results_dir}")
    typer.echo("-" * len(header))
    typer.echo(header)
    typer.echo("-" * len(header))
    for task in shared:
        scores_a = {item.id: metric.value_for(item) for item in runs_a[task].items}
        scores_b = {item.id: metric.value_for(item) for item in runs_b[task].items}
        common = sorted(set(scores_a) & set(scores_b))
        if not common:
            typer.secho(f"WARN {task}: no shared item ids — skipped", fg=typer.colors.YELLOW)
            continue
        vector_a = [scores_a[item_id] for item_id in common]
        vector_b = [scores_b[item_id] for item_id in common]
        diffs = [a - b for a, b in zip(vector_a, vector_b, strict=True)]
        diffs_by_task[task] = diffs
        acc_a = sum(vector_a) / len(vector_a) * 100.0
        acc_b = sum(vector_b) / len(vector_b) * 100.0
        means_a.append(acc_a)
        means_b.append(acc_b)
        delta = sum(diffs) / len(diffs) * 100.0
        bounds = bootstrap_ci(diffs, n_resamples=resamples, seed=stable_seed(f"{model_a}|{model_b}|{task}"))
        p_value = permutation_paired_p(
            vector_a, vector_b, n_permutations=resamples, seed=stable_seed(f"{model_a}|{model_b}|{task}|p")
        )
        typer.echo(
            f"{task:<30} {len(common):>4} {acc_a:>7.1f} {acc_b:>7.1f} {delta:>+8.1f}   "
            f"{_fmt_ci(bounds):<18} {p_value:>8.3f}  {significance_marker(p_value)}"
        )

    if not diffs_by_task:
        typer.secho("error: no task with shared item ids", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2)

    overall_bounds = bootstrap_ci_stratified(
        diffs_by_task, n_resamples=resamples, seed=stable_seed(f"{model_a}|{model_b}|overall")
    )
    overall_p = permutation_paired_p_stratified(
        diffs_by_task, n_permutations=resamples, seed=stable_seed(f"{model_a}|{model_b}|overall|p")
    )
    # Equal task weights, using only the paired observations summarized above.
    overall_a_pct = sum(means_a) / len(means_a)
    overall_b_pct = sum(means_b) / len(means_b)
    overall_delta_pct = overall_a_pct - overall_b_pct
    typer.echo("-" * len(header))
    typer.echo(
        f"{'OVERALL (' + str(len(diffs_by_task)) + ' shared tasks)':<30} "
        f"{sum(len(d) for d in diffs_by_task.values()):>4} "
        f"{overall_a_pct:>7.1f} {overall_b_pct:>7.1f} {overall_delta_pct:>+8.1f}   "
        f"{_fmt_ci(overall_bounds):<18} {overall_p:>8.3f}  {significance_marker(overall_p)}"
    )
    typer.echo(
        "paired per item id; sig: *** p<0.001, ** p<0.01, * p<0.05 (two-sided paired sign-flip permutation)"
    )


@app.command("validation-sample")
def validation_sample(
    task: Annotated[str, typer.Option(help="Task name (see `persianeval tasks`).")],
    n: Annotated[int, typer.Option(min=1, help="Items to sample for review.")] = 20,
    seed: Annotated[
        int, typer.Option(help="Sampling seed; use the weekly protocol seed for traceability.")
    ] = 42,
    out_dir: Annotated[Path, typer.Option("--out", help="Directory for the review artifacts.")] = Path(
        "validation"
    ),
    results_dir: Annotated[
        Path | None,
        typer.Option(
            exists=True,
            file_okay=False,
            help="Attach the latest recorded response per model from these run results.",
        ),
    ] = None,
) -> None:
    """Build the human-validation material for one task (ROADMAP item 3).

    Writes three artifacts into ``--out``: a CSV with full provenance for
    the maintainer, a blind RTL HTML sheet for annotators (prompt, reference
    and responses only — no model names, no scores), and a JSONL log
    template with one pre-filled row per sampled item. Sampling is
    stratified over the item metadata (family/axis/category/...) and
    deterministic for a given seed.
    """
    from persianeval.harness.validation_round import build_review_sheet, write_review_sheet

    try:
        task_obj = get_task(task)
    except KeyError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from exc
    sheet = build_review_sheet(task_obj, n=n, seed=seed, results_dir=results_dir)
    written = write_review_sheet(sheet, out_dir)
    manifest_path = out_dir / f"{sheet.task}_seed{sheet.seed}_manifest.json"
    manifest_path.write_text(
        json.dumps(sheet.to_manifest(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    for kind, path in written.items():
        typer.echo(f"{kind:<13} {path}")
    typer.echo(f"manifest     {manifest_path}")


@app.command("validation-report")
def validation_report(
    paths: Annotated[
        list[Path], typer.Argument(help="Filled annotator log files (*.jsonl) and/or directories.")
    ],
    out: Annotated[Path | None, typer.Option("--out", help="Also write validation_report.json here.")] = None,
) -> None:
    """Aggregate filled annotator logs into a validation report.

    Reports per-task verdict counts with the acceptance rate, pairwise
    Cohen's kappa between annotators over shared items, issue-type counts
    and the conflicting-item list for adjudication. Unknown verdicts fail
    loudly — the report must not silently drop rows.
    """
    from persianeval.harness.validation_round import aggregate_reviews, format_report, load_review_logs

    jsonl_files: list[Path] = []
    for path in paths:
        if path.is_dir():
            jsonl_files.extend(sorted(path.glob("*.jsonl")))
        elif path.suffix == ".jsonl":
            jsonl_files.append(path)
    if not jsonl_files:
        typer.secho(
            "error: no *.jsonl annotator logs found in the given paths",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=2)
    try:
        rows = load_review_logs(jsonl_files)
    except ValueError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from exc
    report = aggregate_reviews(rows)
    if report.n_logs == 0:
        typer.secho("error: no completed verdicts in the given logs", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2)
    typer.echo(format_report(report))
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        report_path = out / "validation_report.json"
        report_path.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        typer.echo(f"report       {report_path}")


@app.command("validate-results")
def validate_results(
    paths: Annotated[
        list[Path], typer.Argument(help="Result JSON files and/or directories containing *.json files.")
    ],
) -> None:
    """Validate run-result JSON files before submitting them to the leaderboard.

    Errors (schema violations, metric drift, duplicate ids, unknown tasks,
    broken timestamps) exit non-zero so CI can gate results PRs; warnings
    (nondeterministic temperature, cached items, subset runs, missing
    metadata) are informational only.
    """
    json_files = collect_json_files(paths)
    if not json_files:
        typer.secho("error: no *.json files found in the given paths", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2)

    total_errors = 0
    for path in json_files:
        errors, warnings = validate_file(path)
        for message in errors:
            typer.secho(f"FAIL {path}: {message}", fg=typer.colors.RED, err=True)
        for message in warnings:
            typer.secho(f"WARN {path}: {message}", fg=typer.colors.YELLOW)
        if errors:
            total_errors += len(errors)
        else:
            suffix = f" ({len(warnings)} warning(s))" if warnings else ""
            typer.secho(f"OK   {path}{suffix}", fg=typer.colors.GREEN)

    if total_errors:
        typer.secho(f"{total_errors} error(s) in {len(json_files)} file(s)", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1)
    typer.echo(f"all {len(json_files)} file(s) valid")


@app.callback()
def _root_callback(
    version: Annotated[
        bool | None,
        typer.Option("--version", callback=_version_callback, is_eager=True, help="Show version and exit."),
    ] = None,
) -> None:
    """PersianEval command line interface."""


def main() -> None:
    """Console-script entry point (see ``[project.scripts]`` in pyproject.toml)."""
    app()


if __name__ == "__main__":  # pragma: no cover
    app()
