"""Async evaluation runner: concurrency, caching, scoring, aggregation."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from persianeval.harness.providers import BaseProvider, LLMResponse
from persianeval.harness.results import ItemResult, RunResult, harness_version, utc_now_iso
from persianeval.harness.sandbox import SANDBOX_SUPPORTED, sandbox_score
from persianeval.harness.scorers import (
    JUDGE_SYSTEM_PROMPT,
    ExactScorer,
    FuzzyScorer,
    LLMJudgeScorer,
    ScoreResult,
)
from persianeval.tasks.base import AbstractTask, Sample, ScoringKind

_LOGGER = logging.getLogger(__name__)


class Cache:
    """Filesystem response cache keyed by provider+model+task+seed+prompt.

    Cached runs are bit-for-bit reproducible: a cache hit returns the exact
    stored response, so re-running with the same seed never re-bills the
    API for already-seen prompts.

    Args:
        root: Directory for cache entries; created on demand.
    """

    def __init__(self, root: Path) -> None:
        self._root = root

    def _path(self, parts: list[str]) -> Path:
        digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()
        return self._root / digest[:2] / f"{digest}.json"

    def _read(self, parts: list[str]) -> LLMResponse | None:
        path = self._path(parts)
        if not path.exists():
            return None
        try:
            payload: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            return LLMResponse(
                text=str(payload["text"]),
                input_tokens=payload.get("input_tokens"),
                output_tokens=payload.get("output_tokens"),
                latency_ms=float(payload.get("latency_ms", 0.0)),
            )
        except (OSError, ValueError, KeyError, TypeError):
            _LOGGER.warning("ignoring corrupt cache entry %s", path)
            return None

    def _write(self, parts: list[str], response: LLMResponse) -> None:
        path = self._path(parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "text": response.text,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
            "latency_ms": response.latency_ms,
        }
        # A unique temp name per writer: concurrent writers of the same key
        # (two runs sharing a cache directory) must not clobber each other's
        # half-written temp file before the atomic rename.
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8", newline="\n")
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)

    def get(
        self,
        *,
        provider_name: str,
        model: str,
        task_name: str,
        seed: int,
        sample_id: str,
        prompt: str,
    ) -> LLMResponse | None:
        """Return the cached response for this key, or ``None``.

        Corrupt or unreadable entries are logged and treated as misses.
        """
        return self._read([provider_name, model, task_name, str(seed), sample_id, prompt])

    def put(
        self,
        *,
        provider_name: str,
        model: str,
        task_name: str,
        seed: int,
        sample_id: str,
        prompt: str,
        response: LLMResponse,
    ) -> None:
        """Store a response atomically (write to temp file, then rename)."""
        self._write([provider_name, model, task_name, str(seed), sample_id, prompt], response)

    @staticmethod
    def _judge_parts(provider_name: str, model: str, system: str, prompt: str) -> list[str]:
        # The "judge-v1" namespace keeps verdicts disjoint from model responses.
        return ["judge-v1", provider_name, model, system, prompt]

    def get_judge(self, *, provider_name: str, model: str, system: str, prompt: str) -> LLMResponse | None:
        """Return a cached judge verdict for this exact judge prompt, or ``None``.

        The key covers the judge provider, judge model, system prompt and the
        fully rendered judge prompt (which embeds the evaluated response), so
        a hit is only possible for a byte-identical judging request.
        """
        return self._read(self._judge_parts(provider_name, model, system, prompt))

    def put_judge(
        self, *, provider_name: str, model: str, system: str, prompt: str, response: LLMResponse
    ) -> None:
        """Store a judge verdict atomically."""
        self._write(self._judge_parts(provider_name, model, system, prompt), response)


def score_deterministic(
    task: AbstractTask, expected: str, response_text: str
) -> tuple[ScoreResult, str] | None:
    """Score a response with the task's deterministic scorer, if it has one.

    Exact and fuzzy scoring need no model, so the same function serves the
    runner and offline re-verification of submitted result files
    (``persianeval validate-results``).

    Args:
        task: The task whose scoring spec applies.
        expected: Frozen reference answer.
        response_text: Raw model response.

    Returns:
        ``(score_result, scorer_name)``, or ``None`` for judge-scored tasks.
    """
    spec = task.scoring
    if spec.kind is ScoringKind.EXACT:
        exact = ExactScorer(task.exact_strip_tokens, keep_zwnj=spec.normalize_keep_zwnj)
        return exact.score(expected, response_text), exact.name
    if spec.kind is ScoringKind.FUZZY:
        fuzzy = FuzzyScorer(spec.fuzzy_threshold, keep_zwnj=spec.normalize_keep_zwnj)
        return fuzzy.score(expected, response_text), fuzzy.name
    return None


async def _score_item(
    task: AbstractTask,
    sample: Sample,
    response_text: str,
    judge_provider: BaseProvider | None,
    *,
    sandbox_code: bool = False,
    cache: Cache | None = None,
) -> tuple[float, bool, dict[str, Any], str]:
    """Score one response according to the task's scoring spec.

    Args:
        task: The task being scored.
        sample: The frozen item.
        response_text: Raw model response.
        judge_provider: Judge provider (``JUDGE`` tasks only).
        sandbox_code: When ``True``, items carrying frozen executable
            tests (``metadata["tests"]`` + ``metadata["signature"]``) are
            scored by sandboxed execution instead of the LLM judge.
        cache: Optional response cache; judge verdicts are cached in it so a
            retried run never re-bills the judge for an identical request.

    Returns:
        Tuple ``(score, passed, details, scorer_name)``.
    """
    if sandbox_code:
        # The executor blocks on a subprocess for up to its timeout; running
        # it in a worker thread keeps the event loop (and every other
        # in-flight API request) moving meanwhile.
        sandboxed = await asyncio.to_thread(
            sandbox_score, sample.metadata, response_text, expected=sample.expected
        )
        if sandboxed is not None:
            return sandboxed.score, sandboxed.passed, sandboxed.details, "sandbox"
    deterministic = score_deterministic(task, sample.expected, response_text)
    if deterministic is not None:
        scored, scorer_name = deterministic
        return scored.score, scored.passed, scored.details, scorer_name

    # ScoringKind.JUDGE
    spec = task.scoring
    if spec.judge_prompt is None:  # guarded by ScoringSpec validation
        msg = f"task '{task.name}' has a judge spec without a prompt"
        raise RuntimeError(msg)
    if judge_provider is None:
        msg = (
            f"task '{task.name}' is scored by an LLM judge and therefore requires "
            "a provider; pass --provider or --judge-model"
        )
        raise RuntimeError(msg)
    judge = LLMJudgeScorer(spec.judge_prompt, spec.score_pass_threshold)
    prompt = judge.build_prompt(task.judge_context(sample), response_text)
    judge_key = {
        "provider_name": judge_provider.provider_name,
        "model": judge_provider.model,
        "system": JUDGE_SYSTEM_PROMPT,
        "prompt": prompt,
    }
    judge_response = cache.get_judge(**judge_key) if cache is not None else None
    judge_cached = judge_response is not None
    if judge_response is None:
        judge_response = await judge_provider.complete(
            prompt,
            system=JUDGE_SYSTEM_PROMPT,
            max_tokens=512,
            temperature=0.0,
        )
        if cache is not None:
            cache.put_judge(**judge_key, response=judge_response)
    result = judge.score(judge_response.text)
    details = dict(result.details)
    if judge_cached:
        details["judge_cached"] = True
    return result.score, result.passed, details, judge.name


async def run_task(
    task: AbstractTask,
    provider: BaseProvider,
    *,
    judge_provider: BaseProvider | None = None,
    limit: int | None = None,
    max_requests: int | None = None,
    seed: int = 42,
    temperature: float = 0.0,
    max_tokens: int = 1024,
    concurrency: int = 4,
    cache_root: Path | None = None,
    org: str = "",
    license_id: str = "",
    sandbox_code: bool = False,
    on_item: Callable[[ItemResult], None] | None = None,
) -> RunResult:
    """Evaluate a task against a provider and return the full run result.

    The run is reproducible: a fixed ``seed`` selects the sample subset,
    temperature defaults to 0 and responses are cached per
    provider+model+task+seed+prompt.

    Args:
        task: The task to evaluate.
        provider: The model under evaluation.
        judge_provider: Provider used for LLM-as-judge scoring; defaults to
            the evaluation provider itself.
        limit: Random (seeded) subset size; ``None`` evaluates everything.
        max_requests: Hard cap on evaluated items (API budget control).
        seed: RNG seed for subset selection.
        temperature: Sampling temperature for the evaluated model.
        max_tokens: Completion budget per item.
        concurrency: Maximum in-flight API requests.
        cache_root: Enables the response cache when given.
        org: Organization metadata recorded in the result.
        license_id: License metadata recorded in the result.
        sandbox_code: Opt-in sandboxed execution for items that carry
            frozen hidden tests (see ``harness.sandbox``); items without
            executable test data fall back to the task's own scorer.
        on_item: Called with every scored item as soon as it completes
            (progress reporting); must not block.

    Returns:
        The aggregated :class:`RunResult`.

    Raises:
        ValueError: If ``concurrency`` is below 1.
        RuntimeError: On judge tasks without a judge provider, or when
            ``sandbox_code`` is requested on a platform without the POSIX
            primitives the executor needs.
    """
    if concurrency < 1:
        msg = f"concurrency must be >= 1, got {concurrency} (0 would block forever)"
        raise ValueError(msg)
    if sandbox_code and not SANDBOX_SUPPORTED:
        msg = "sandboxed code execution requires a POSIX platform (Linux/macOS); it is unavailable on Windows"
        raise RuntimeError(msg)
    samples = sorted(task.load_samples(), key=lambda s: s.id)
    rng = random.Random(seed)
    if limit is not None and limit < len(samples):
        samples = sorted(rng.sample(samples, limit), key=lambda s: s.id)
    if max_requests is not None and max_requests < len(samples):
        samples = samples[:max_requests]

    cache = Cache(cache_root) if cache_root is not None else None
    effective_judge = judge_provider if judge_provider is not None else provider
    # Judge provenance: only judge-scored tasks consult a judge, and only then
    # is the field populated. Empty string = no LLM was involved in scoring.
    judge_model = effective_judge.model if task.scoring.kind is ScoringKind.JUDGE else ""
    semaphore = asyncio.Semaphore(concurrency)
    started_at = utc_now_iso()

    async def evaluate(sample: Sample) -> ItemResult:
        async with semaphore:
            prompt = task.build_prompt(sample)
            was_cached = False
            cached = (
                cache.get(
                    provider_name=provider.provider_name,
                    model=provider.model,
                    task_name=task.name,
                    seed=seed,
                    sample_id=sample.id,
                    prompt=prompt,
                )
                if cache is not None
                else None
            )
            if cached is not None:
                response = cached
                was_cached = True
            else:
                response = await provider.complete(
                    prompt,
                    system=task.system_prompt,
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
                if cache is not None:
                    cache.put(
                        provider_name=provider.provider_name,
                        model=provider.model,
                        task_name=task.name,
                        seed=seed,
                        sample_id=sample.id,
                        prompt=prompt,
                        response=response,
                    )
            score, passed, details, scorer_name = await _score_item(
                task, sample, response.text, effective_judge, sandbox_code=sandbox_code, cache=cache
            )
            item = ItemResult(
                id=sample.id,
                score=score,
                passed=passed,
                response=response.text,
                expected=sample.expected,
                scorer=scorer_name,
                details=details,
                # Latency of the evaluated model's API call (for cached items:
                # the latency recorded when the response was first produced).
                latency_ms=round(response.latency_ms, 2),
                cached=was_cached,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
            )
            if on_item is not None:
                on_item(item)
            return item

    _LOGGER.info(
        "running task '%s' on %s:%s (%d items)",
        task.name,
        provider.provider_name,
        provider.model,
        len(samples),
    )
    items = list(await asyncio.gather(*(evaluate(sample) for sample in samples)))
    n_cached = sum(1 for item in items if item.cached)
    n_passed = sum(1 for item in items if item.passed)
    mean_score = sum(item.score for item in items) / len(items) if items else 0.0
    avg_latency = sum(item.latency_ms for item in items) / len(items) if items else 0.0
    metrics: dict[str, float] = {
        "accuracy": round(n_passed / len(items), 4) if items else 0.0,
        "mean_score": round(mean_score, 4),
        "avg_latency_ms": round(avg_latency, 2),
    }
    # Token totals only when the provider reported usage for every item;
    # a partial sum would understate cost without saying so.
    if items and all(item.input_tokens is not None for item in items):
        metrics["input_tokens"] = sum(item.input_tokens or 0 for item in items)
    if items and all(item.output_tokens is not None for item in items):
        metrics["output_tokens"] = sum(item.output_tokens or 0 for item in items)
    # Sandbox provenance: when sandboxed execution replaced the judge for
    # every item, no LLM judged anything — an honest judge_model is empty.
    if sandbox_code and items and all(item.scorer == "sandbox" for item in items):
        judge_model = ""

    return RunResult(
        run_id=uuid.uuid4().hex[:12],
        task=task.name,
        model=provider.model,
        provider=provider.provider_name,
        judge_model=judge_model,
        org=org,
        license=license_id,
        seed=seed,
        temperature=temperature,
        max_tokens=max_tokens,
        concurrency=concurrency,
        started_at=started_at,
        finished_at=utc_now_iso(),
        n_items=len(items),
        n_cached=n_cached,
        metrics=metrics,
        items=items,
        harness_version=harness_version(),
    )
