"""Typer-based command line interface for PersianEval.

Examples:
    persianeval tasks
    persianeval run --task reasoning --provider openai --model gpt-4o --rpm 60
    persianeval run --task spelling --provider ollama --model qwen2.5:7b-instruct
    persianeval leaderboard --results-dir results --out leaderboard
    persianeval validate-results results
    persianeval compare glm-4-plus qwen2.5:1.5b-instruct
"""

from __future__ import annotations

import asyncio
import json
import logging
from importlib import metadata
from pathlib import Path
from typing import Annotated, Final

import typer

from persianeval.harness.bootstrap import (
    bootstrap_ci,
    bootstrap_ci_stratified,
    permutation_paired_p,
    permutation_paired_p_stratified,
    significance_marker,
    stable_seed,
)
from persianeval.harness.providers import ProviderError, create_provider
from persianeval.harness.results import RunResult, save_json, save_parquet
from persianeval.harness.runner import run_task
from persianeval.harness.validation import collect_json_files, validate_file
from persianeval.leaderboard.generate import collect_results, current_snapshot, generate_site
from persianeval.tasks import get_task

app: Final[typer.Typer] = typer.Typer(
    name="persianeval",
    help="Open-source benchmark for Persian (Farsi) LLMs.",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_show_locals=False,
)

_LOGGING_FORMAT: Final[str] = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"persianeval {metadata.version('persianeval')}")
        raise typer.Exit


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


@app.command()
def run(
    task: Annotated[str, typer.Option(help="Task name (see `persianeval tasks`).")],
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
    provider: Annotated[
        str, typer.Option(help="openai | anthropic | ollama | vllm | zai | dummy")
    ] = "openai",
    base_url: Annotated[str | None, typer.Option(help="Endpoint override (vLLM/self-hosted).")] = None,
    org: Annotated[str, typer.Option(help="Organization metadata for the leaderboard.")] = "",
    license_id: Annotated[str, typer.Option("--license", help="Model license metadata.")] = "",
    limit: Annotated[int | None, typer.Option(help="Seeded random subset size.")] = None,
    max_requests: Annotated[
        int | None, typer.Option("--max-requests", help="Hard cap on evaluated items (API budget).")
    ] = None,
    max_requests_per_minute: Annotated[
        int | None,
        typer.Option("--max-requests-per-minute", help="Per-provider rate limit (RPM)."),
    ] = None,
    max_tokens: Annotated[int, typer.Option(help="Completion budget per item.")] = 1024,
    concurrency: Annotated[int, typer.Option(help="Maximum in-flight API requests.")] = 4,
    sandboxed_code: Annotated[
        bool,
        typer.Option(
            "--sandboxed-code",
            help="Experimental trusted-local execution in a resource-limited subprocess, "
            "not a security sandbox. Never use with untrusted model output or on a host "
            "with secrets. Public weekly leaderboard does not enable this. Falls back "
            "to the task's own scorer for items without executable tests.",
        ),
    ] = False,
    request_timeout: Annotated[
        float,
        typer.Option(
            "--request-timeout",
            help="Per-request HTTP timeout in seconds. CPU-served local models (Ollama on a "
            "runner without a GPU) routinely need more than the 120s default.",
        ),
    ] = 120.0,
    seed: Annotated[int, typer.Option(help="RNG seed for subset selection.")] = 42,
    temperature: Annotated[float, typer.Option(help="Sampling temperature (default 0.0).")] = 0.0,
    out_dir: Annotated[Path, typer.Option("--out", help="Directory for result files.")] = Path("results"),
    cache_dir: Annotated[Path, typer.Option(help="Response cache directory.")] = Path(".persianeval_cache"),
    no_cache: Annotated[bool, typer.Option(help="Disable the response cache.")] = False,
) -> None:
    """Evaluate a task against a model and write JSON + Parquet results."""
    logging.basicConfig(level=logging.INFO, format=_LOGGING_FORMAT)
    try:
        task_obj = get_task(task)
        provider_obj = create_provider(
            provider, model, base_url=base_url, rpm=max_requests_per_minute, timeout_s=request_timeout
        )
        judge_provider_obj = None
        if judge_model is not None and judge_model != model:
            judge_provider_obj = create_provider(
                provider,
                judge_model,
                base_url=base_url,
                rpm=max_requests_per_minute,
                timeout_s=request_timeout,
            )
    except (KeyError, ProviderError, ValueError) as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from exc

    typer.echo(
        f"task={task_obj.name} provider={provider_obj.provider_name} model={model} "
        f"judge={judge_provider_obj.model if judge_provider_obj is not None else model} "
        f"seed={seed} temperature={temperature} concurrency={concurrency} "
        f"sandbox={sandboxed_code}"
    )

    async def _run_and_close() -> RunResult:
        """Run the task and close the provider inside the same event loop.

        httpx/anyio async primitives are bound to the event loop that created
        them; closing the client from a second ``asyncio.run`` loop raised
        ``RuntimeError: Event loop is closed`` after a successful run, which
        made the CLI exit non-zero *before* ``save_json`` and silently
        discarded the finished run's results (leaderboard postmortem
        2026-11-17: every judge-scored task lost its results on all 3 retry
        attempts because judge calls are never cache hits).
        """
        try:
            return await run_task(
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
            )
        finally:
            await provider_obj.aclose()
            if judge_provider_obj is not None:
                await judge_provider_obj.aclose()

    result = asyncio.run(_run_and_close())

    slug = f"{result.task}__{model}".replace("/", "-").replace(":", "-")
    json_path = save_json(result, out_dir / f"{slug}.json")
    parquet_path = save_parquet(result, out_dir / f"{slug}.parquet")

    accuracy = result.metrics.get("accuracy", 0.0)
    mean_score = result.metrics.get("mean_score", 0.0)
    typer.echo("-" * 56)
    typer.echo(f"accuracy : {accuracy:.2%}   mean score: {mean_score:.3f}")
    typer.echo(f"items    : {result.n_items} ({result.n_cached} served from cache)")
    typer.echo(f"results  : {json_path}")
    typer.echo(f"results  : {parquet_path}")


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
    path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
    header = (
        f"{'task':<30} {'n':>4} {'A%':>7} {'B%':>7} {'delta%':>8}   "
        f"{'95% CI of delta':<18} {'p(perm)':>8}  sig"
    )
    typer.echo(f"{model_a} (A)  vs  {model_b} (B)   —   results: {results_dir}")
    typer.echo("-" * len(header))
    typer.echo(header)
    typer.echo("-" * len(header))
    for task in shared:
        scores_a = {item.id: float(item.score) for item in runs_a[task].items}
        scores_b = {item.id: float(item.score) for item in runs_b[task].items}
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
    # Overalls follow the leaderboard definition — the unweighted mean of
    # per-task accuracies — computed on the same paired item subsets as the
    # per-task rows so the three columns stay mutually consistent.
    task_acc_a: list[float] = []
    task_acc_b: list[float] = []
    for task, diffs in diffs_by_task.items():
        scores_a = {item.id: float(item.score) for item in runs_a[task].items}
        scores_b = {item.id: float(item.score) for item in runs_b[task].items}
        common = sorted(set(scores_a) & set(scores_b))
        acc_b = sum(scores_b[item_id] for item_id in common) / len(common)
        acc_a = acc_b + sum(diffs) / len(diffs)
        task_acc_a.append(acc_a)
        task_acc_b.append(acc_b)
    overall_a_pct = sum(task_acc_a) / len(task_acc_a) * 100.0
    overall_b_pct = sum(task_acc_b) / len(task_acc_b) * 100.0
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
        json.dumps(sheet.to_manifest(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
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
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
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
