"""End-to-end runner, cache, rate-limiter and provider tests (fully offline)."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from persianeval.harness.providers import (
    AnthropicProvider,
    DummyProvider,
    LLMResponse,
    OllamaProvider,
    OpenAIProvider,
    ProviderError,
    RateLimiter,
    ScriptedProvider,
    ZaiProvider,
    create_provider,
)
from persianeval.harness.results import load_json, save_json, save_parquet
from persianeval.harness.runner import Cache, run_task
from persianeval.tasks import get_task


# ---------------------------------------------------------------- rate limiter
def test_rate_limiter_enforces_window() -> None:
    async def scenario() -> float:
        # 3 slots per 0.3 s window: the 4th request must wait ~0.3 s.
        limiter = RateLimiter(requests_per_minute=3, window_seconds=0.3)
        start = time.perf_counter()
        for _ in range(4):
            await limiter.acquire()
        return time.perf_counter() - start

    elapsed = asyncio.run(scenario())
    assert 0.15 <= elapsed <= 2.0


def test_rate_limiter_unlimited_is_noop() -> None:
    async def scenario() -> float:
        limiter = RateLimiter(None)
        start = time.perf_counter()
        for _ in range(100):
            await limiter.acquire()
        return time.perf_counter() - start

    assert asyncio.run(scenario()) < 0.2


# ------------------------------------------------------------------- providers
def test_scripted_provider_replays_in_order() -> None:
    provider = ScriptedProvider(["الف", "ب"])
    outputs = asyncio.run(gather_texts(provider, prompts=["1", "2", "3", "4"]))
    assert outputs == ["الف", "ب", "الف", "ب"]
    assert provider.calls == 4


async def gather_texts(provider: ScriptedProvider, prompts: list[str]) -> list[str]:
    responses: list[str] = []
    for prompt in prompts:
        response = await provider.complete(prompt)
        responses.append(response.text)
    return responses


def test_dummy_provider_offline_answer() -> None:
    provider = DummyProvider()
    response = asyncio.run(provider.complete("هر چیزی"))
    assert "PersianEval" in response.text


def test_create_provider_unknown_name_raises() -> None:
    with pytest.raises(ProviderError, match="unknown provider"):
        create_provider("spacegpt", "x")


def test_create_provider_openai_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="OPENAI_API_KEY"):
        create_provider("openai", "gpt-4o")


def test_create_provider_vllm_requires_base_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VLLM_BASE_URL", raising=False)
    with pytest.raises(ProviderError, match="VLLM_BASE_URL"):
        create_provider("vllm", "Qwen/Qwen2.5-7B-Instruct")


def test_openai_provider_parses_response(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["model"] == "gpt-4o"
        assert request.headers["Authorization"] == "Bearer test-key"
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "پاسخ"}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7},
            },
        )

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    provider = OpenAIProvider("gpt-4o")
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = asyncio.run(provider.complete("سلام", system="سیستم"))
    assert response.text == "پاسخ"
    assert response.input_tokens == 11 and response.output_tokens == 7
    asyncio.run(provider.aclose())


def test_openai_provider_retries_on_500_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(500, text="boom")
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    provider = OpenAIProvider("gpt-4o", max_retries=3)
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = asyncio.run(provider.complete("x"))
    assert response.text == "ok"
    assert attempts["count"] == 2
    assert provider.stats["retries"] == 1
    asyncio.run(provider.aclose())


def test_openai_provider_gives_up_after_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="down")

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    provider = OpenAIProvider("gpt-4o", max_retries=2)
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderError, match="failed after 3 attempts"):
        asyncio.run(provider.complete("x"))
    asyncio.run(provider.aclose())


def test_zai_provider_parses_response(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["model"] == "glm-4-plus"
        assert request.headers["Authorization"] == "Bearer zai-key"
        assert request.url.path.endswith("/chat/completions")
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "پاسخ"}}],
                "usage": {"prompt_tokens": 9, "completion_tokens": 4},
            },
        )

    monkeypatch.setenv("ZAI_API_KEY", "zai-key")
    provider = ZaiProvider("glm-4-plus", base_url="https://api.example.test/v4")
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = asyncio.run(provider.complete("سلام", system="سیستم"))
    assert response.text == "پاسخ"
    assert response.input_tokens == 9 and response.output_tokens == 4
    asyncio.run(provider.aclose())


def test_create_provider_zai_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ZAI_API_KEY", raising=False)
    with pytest.raises(ProviderError, match=r"Z\.ai API key missing"):
        create_provider("zai", "glm-4-plus")


def test_zai_provider_defaults_to_public_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZAI_API_KEY", "zai-key")
    provider = ZaiProvider("glm-4-plus")
    assert provider.provider_name == "zai"
    assert provider._base_url == "https://api.z.ai/api/paas/v4"
    asyncio.run(provider.aclose())


def test_openai_provider_non_retryable_4xx(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="unauthorized")

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    provider = OpenAIProvider("gpt-4o")
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderError, match="HTTP 401"):
        asyncio.run(provider.complete("x"))
    assert provider.stats["retries"] == 0
    asyncio.run(provider.aclose())


def test_anthropic_provider_parses_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "test-key"
        assert request.headers["anthropic-version"] == "2023-06-01"
        return httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "درست"}, {"type": "text", "text": " است"}],
                "usage": {"input_tokens": 5, "output_tokens": 9},
            },
        )

    provider = AnthropicProvider("claude-sonnet-4-5", api_key="test-key")
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = asyncio.run(provider.complete("q"))
    assert response.text == "درست است"
    asyncio.run(provider.aclose())


def test_anthropic_provider_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ProviderError, match="ANTHROPIC_API_KEY"):
        AnthropicProvider("claude-sonnet-4-5")


def test_ollama_provider_parses_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["stream"] is False
        assert payload["options"]["temperature"] == 0.0
        return httpx.Response(
            200,
            json={"message": {"content": "جواب محلی"}, "prompt_eval_count": 3, "eval_count": 4},
        )

    provider = OllamaProvider("qwen2.5:7b-instruct", base_url="http://mock")
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = asyncio.run(provider.complete("q"))
    assert response.text == "جواب محلی"
    assert response.input_tokens == 3
    asyncio.run(provider.aclose())


# ----------------------------------------------------------------------- cache
def test_cache_roundtrip_and_corruption(tmp_path: Path) -> None:
    cache = Cache(tmp_path)
    response = LLMResponse(text="پاسخ", input_tokens=1, output_tokens=2, latency_ms=3.0)
    kwargs: dict[str, Any] = {
        "provider_name": "openai",
        "model": "gpt-4o",
        "task_name": "reasoning",
        "seed": 42,
        "sample_id": "reasoning-0001",
        "prompt": "p",
    }
    assert cache.get(**kwargs) is None
    cache.put(**kwargs, response=response)
    hit = cache.get(**kwargs)
    assert hit is not None and hit.text == "پاسخ" and hit.output_tokens == 2

    # A corrupt entry is treated as a miss, not an exception.
    next(iter(tmp_path.rglob("*.json"))).write_text("{broken", encoding="utf-8")
    assert cache.get(**kwargs) is None


def test_cache_key_separates_seeds_and_prompts(tmp_path: Path) -> None:
    cache = Cache(tmp_path)
    base = {
        "provider_name": "p",
        "model": "m",
        "task_name": "t",
        "sample_id": "s",
        "prompt": "same-prompt",
    }
    cache.put(seed=1, **base, response=LLMResponse(text="one"))
    cache.put(seed=2, **base, response=LLMResponse(text="two"))
    assert cache.get(seed=1, **base).text == "one"  # type: ignore[union-attr]
    assert cache.get(seed=2, **base).text == "two"  # type: ignore[union-attr]


# ---------------------------------------------------------------------- runner
def test_run_task_scripted_perfect_and_cached_rerun(tmp_path: Path) -> None:
    task = get_task("cultural_knowledge")
    samples = sorted(task.load_samples(), key=lambda s: s.id)[:4]
    provider = ScriptedProvider([sample.expected for sample in samples])
    cache_root = tmp_path / "cache"

    # max_requests (not limit) keeps the deterministic first-4 subset.
    first = asyncio.run(
        run_task(task, provider, max_requests=4, seed=42, cache_root=cache_root, concurrency=2)
    )
    assert first.metrics["accuracy"] == 1.0
    assert first.n_items == 4
    assert provider.calls == 4

    second = asyncio.run(
        run_task(task, provider, max_requests=4, seed=42, cache_root=cache_root, concurrency=2)
    )
    assert second.metrics["accuracy"] == 1.0
    assert provider.calls == 4  # no new API calls
    assert second.n_cached == 4


def test_run_task_zero_accuracy_on_wrong_answers(tmp_path: Path) -> None:
    task = get_task("reasoning")
    result = asyncio.run(
        run_task(
            task,
            ScriptedProvider(["۱۲۳۴۵"]),
            limit=3,
            seed=7,
            cache_root=tmp_path / "cache",
        )
    )
    assert result.metrics["accuracy"] == 0.0
    assert all(item.score == 0.0 for item in result.items)


def test_run_task_judge_scoring_with_scripted_judge(tmp_path: Path) -> None:
    task = get_task("translation_fa_en")
    provider = ScriptedProvider(["whatever the model said"] * 3)
    judge = ScriptedProvider(
        [
            '{"score": 0.9, "rationale": "dobra"}',
            '{"score": 0.5, "rationale": "meh"}',
            '{"score": 10, "rationale": "perfect"}',  # 10-point scale rescaled to 1.0
        ]
    )
    result = asyncio.run(
        run_task(task, provider, judge_provider=judge, limit=3, seed=3, cache_root=tmp_path / "c")
    )
    assert result.metrics["accuracy"] == pytest.approx(2 / 3, abs=1e-3)
    assert result.items[0].scorer == "llm_judge"
    assert result.items[0].details["rationale"] == "dobra"


def test_run_task_max_requests_caps_items(tmp_path: Path) -> None:
    task = get_task("spelling")
    provider = DummyProvider()
    result = asyncio.run(run_task(task, provider, max_requests=2, seed=1, cache_root=tmp_path / "c"))
    assert result.n_items == 2


def test_run_result_json_roundtrip(tmp_path: Path) -> None:
    task = get_task("reading_comprehension")
    result = asyncio.run(run_task(task, DummyProvider(), limit=2, seed=5, cache_root=tmp_path / "c"))
    path = save_json(result, tmp_path / "run.json")
    loaded = load_json(path)
    assert loaded == result


def test_run_result_parquet_output(tmp_path: Path) -> None:
    pytest.importorskip("pyarrow")
    task = get_task("cultural_knowledge")
    result = asyncio.run(run_task(task, DummyProvider(), limit=3, seed=9, cache_root=tmp_path / "c"))
    path = save_parquet(result, tmp_path / "run.parquet")
    assert path.exists() and path.stat().st_size > 0
    import pyarrow.parquet as pq

    table = pq.read_table(path)
    assert table.num_rows == 3


# ------------------------------------------------------------------- CLI smoke
def test_cli_tasks_and_offline_run(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from persianeval.cli import app

    runner = CliRunner()
    listed = runner.invoke(app, ["tasks"])
    assert listed.exit_code == 0
    assert "reasoning" in listed.output

    run = runner.invoke(
        app,
        [
            "run",
            "--task",
            "reasoning",
            "--provider",
            "dummy",
            "--model",
            "demo",
            "--limit",
            "3",
            "--out",
            str(tmp_path / "results"),
            "--no-cache",
            "--org",
            "TestOrg",
            "--license",
            "Apache-2.0",
        ],
    )
    assert run.exit_code == 0, run.output
    files = list((tmp_path / "results").iterdir())
    assert {path.suffix for path in files} == {".json", ".parquet"}


def test_cli_leaderboard_command(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from persianeval.cli import app

    results_dir = tmp_path / "results"
    results_dir.mkdir()
    task = get_task("reasoning")
    result = asyncio.run(run_task(task, DummyProvider(), limit=2, seed=1, org="Org", license_id="Apache-2.0"))
    save_json(result, results_dir / "demo.json")

    runner = CliRunner()
    outcome = runner.invoke(
        app,
        ["leaderboard", "--results-dir", str(results_dir), "--out", str(tmp_path / "site")],
    )
    assert outcome.exit_code == 0, outcome.output
    assert (tmp_path / "site" / "index.html").exists()
    assert (tmp_path / "site" / "data.json").exists()


def test_cli_run_unknown_task_fails_cleanly() -> None:
    from typer.testing import CliRunner

    from persianeval.cli import app

    outcome = CliRunner().invoke(app, ["run", "--task", "nope", "--provider", "dummy", "--model", "m"])
    assert outcome.exit_code == 2


# ---------------------------------------------------------------- judge provenance
def test_run_task_records_judge_model_for_judge_tasks(tmp_path: Path) -> None:
    """Judge-scored tasks record which model judged, including a separate one."""
    task = get_task("translation_fa_en")
    provider = ScriptedProvider(["whatever"] * 2)
    judge = ScriptedProvider(['{"score": 0.9, "rationale": "ok"}'] * 2, model="judge-large")
    result = asyncio.run(run_task(task, provider, judge_provider=judge, limit=2, seed=1))
    assert result.judge_model == "judge-large"


def test_run_task_self_judge_recorded_and_exact_tasks_empty() -> None:
    task = get_task("translation_fa_en")
    provider = ScriptedProvider(["whatever"] * 2)
    result = asyncio.run(run_task(task, provider, limit=2, seed=1))
    assert result.judge_model == "scripted"  # defaults to the evaluated model

    exact_task = get_task("spelling")
    exact_result = asyncio.run(run_task(exact_task, ScriptedProvider(["یک"] * 2), limit=2, seed=1))
    assert exact_result.judge_model == ""


def test_cli_judge_model_flag(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from persianeval.cli import app

    runner = CliRunner()
    outcome = runner.invoke(
        app,
        [
            "run",
            "--task",
            "translation_fa_en",
            "--provider",
            "dummy",
            "--model",
            "demo",
            "--judge-model",
            "judge-demo",
            "--limit",
            "2",
            "--out",
            str(tmp_path / "results"),
            "--no-cache",
        ],
    )
    assert outcome.exit_code == 0, outcome.output
    assert "judge=judge-demo" in outcome.output
    (json_path,) = (tmp_path / "results").glob("*.json")
    loaded = load_json(json_path)
    assert loaded.judge_model == "judge-demo"


# ------------------------------------------------- v0.9 audit regression tests
class _LatencyProvider(ScriptedProvider):
    """Scripted provider that reports a fixed per-call API latency."""

    async def _complete_once(
        self, prompt: str, *, system: str | None, max_tokens: int | None, temperature: float
    ) -> LLMResponse:
        base = await super()._complete_once(
            prompt, system=system, max_tokens=max_tokens, temperature=temperature
        )
        return LLMResponse(text=base.text, latency_ms=250.0)


def test_item_latency_is_the_model_api_latency(tmp_path: Path) -> None:
    """Regression: latency_ms used to time the *scorer* (~0.1 ms), not the model call."""
    task = get_task("cultural_knowledge")
    result = asyncio.run(run_task(task, _LatencyProvider(["الف"]), max_requests=3, cache_root=None))
    assert [item.latency_ms for item in result.items] == [250.0, 250.0, 250.0]
    assert result.metrics["avg_latency_ms"] == 250.0


def test_cached_items_keep_their_recorded_latency(tmp_path: Path) -> None:
    task = get_task("cultural_knowledge")
    cache_root = tmp_path / "cache"
    asyncio.run(run_task(task, _LatencyProvider(["الف"]), max_requests=2, cache_root=cache_root))
    rerun = asyncio.run(run_task(task, _LatencyProvider(["الف"]), max_requests=2, cache_root=cache_root))
    assert rerun.n_cached == 2
    assert all(item.latency_ms == 250.0 for item in rerun.items)


class _RecordingJudge(ScriptedProvider):
    """Scripted judge that records the system prompt of every call."""

    def __init__(self, responses: list[str]) -> None:
        super().__init__(responses, model="judge-model")
        self.systems: list[str | None] = []

    async def _complete_once(
        self, prompt: str, *, system: str | None, max_tokens: int | None, temperature: float
    ) -> LLMResponse:
        self.systems.append(system)
        return await super()._complete_once(
            prompt, system=system, max_tokens=max_tokens, temperature=temperature
        )


def test_judge_verdicts_are_cached_across_reruns(tmp_path: Path) -> None:
    """A retried judge-scored run must not re-bill the judge for identical requests."""
    from persianeval.harness.scorers import JUDGE_SYSTEM_PROMPT

    task = get_task("translation_fa_en")
    cache_root = tmp_path / "cache"
    judge = _RecordingJudge(['{"score": 0.9, "rationale": "ok"}'])
    first = asyncio.run(
        run_task(
            task, ScriptedProvider(["answer"]), judge_provider=judge, max_requests=3, cache_root=cache_root
        )
    )
    assert judge.calls == 3
    assert judge.systems == [JUDGE_SYSTEM_PROMPT] * 3
    assert first.judge_model == "judge-model"
    assert not any(item.details.get("judge_cached") for item in first.items)

    second = asyncio.run(
        run_task(
            task, ScriptedProvider(["answer"]), judge_provider=judge, max_requests=3, cache_root=cache_root
        )
    )
    assert judge.calls == 3  # every verdict served from the cache
    assert all(item.details.get("judge_cached") for item in second.items)
    assert [item.score for item in second.items] == [item.score for item in first.items]


def test_judge_cache_is_disabled_without_a_cache_root() -> None:
    task = get_task("translation_fa_en")
    judge = _RecordingJudge(['{"score": 0.9, "rationale": "ok"}'])
    for _ in range(2):
        asyncio.run(
            run_task(
                task, ScriptedProvider(["answer"]), judge_provider=judge, max_requests=2, cache_root=None
            )
        )
    assert judge.calls == 4


def test_judge_cache_key_separates_judge_models(tmp_path: Path) -> None:
    cache = Cache(tmp_path)
    key = {"provider_name": "ollama", "system": "s", "prompt": "p"}
    cache.put_judge(model="judge-a", **key, response=LLMResponse(text="A"))
    assert cache.get_judge(model="judge-b", **key) is None
    hit = cache.get_judge(model="judge-a", **key)
    assert hit is not None and hit.text == "A"


def test_openai_null_content_is_an_empty_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: ``content: null`` used to be scored as the literal text "None"."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": None, "refusal": "no"}}]})

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    provider = OpenAIProvider("gpt-4o")
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = asyncio.run(provider.complete("x"))
    assert response.text == ""
    assert response.latency_ms >= 0.0
    assert response.raw is not None and "_latency_ms" not in response.raw
    asyncio.run(provider.aclose())


def test_openai_content_part_lists_are_joined(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        parts = [{"type": "text", "text": "سلام"}, {"type": "image_url"}, {"type": "text", "text": " دنیا"}]
        return httpx.Response(200, json={"choices": [{"message": {"content": parts}}]})

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    provider = OpenAIProvider("gpt-4o")
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert asyncio.run(provider.complete("x")).text == "سلام دنیا"
    asyncio.run(provider.aclose())


def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Replace asyncio.sleep (used by the retry backoff) with a recorder."""
    slept: list[float] = []

    async def fake_sleep(delay: float) -> None:
        slept.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    return slept


def test_retry_after_header_is_honored(monkeypatch: pytest.MonkeyPatch) -> None:
    slept = _no_sleep(monkeypatch)
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(429, headers={"Retry-After": "7"}, text="slow down")
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    provider = OpenAIProvider("gpt-4o", max_retries=2)
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert asyncio.run(provider.complete("x")).text == "ok"
    assert slept and slept[0] >= 7.0
    asyncio.run(provider.aclose())


def test_retry_after_is_capped_and_garbage_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    slept = _no_sleep(monkeypatch)
    responses = iter(
        [
            httpx.Response(503, headers={"Retry-After": "86400"}),
            httpx.Response(503, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}),
            httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}),
        ]
    )

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    provider = OpenAIProvider("gpt-4o", max_retries=3)
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: next(responses)))
    assert asyncio.run(provider.complete("x")).text == "ok"
    assert slept[0] == 60.0  # capped
    assert slept[1] < 2.0  # HTTP-date ignored -> plain backoff
    asyncio.run(provider.aclose())


def test_anthropic_overloaded_529_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    _no_sleep(monkeypatch)
    responses = iter(
        [
            httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error"}}),
            httpx.Response(200, json={"content": [{"type": "text", "text": "ok"}]}),
        ]
    )
    provider = AnthropicProvider("claude-sonnet-4-5", api_key="k", max_retries=2)
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: next(responses)))
    assert asyncio.run(provider.complete("x")).text == "ok"
    assert provider.stats["retries"] == 1
    asyncio.run(provider.aclose())


def test_non_json_body_is_retried_then_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    """A gateway HTML page must surface as ProviderError, not a raw JSONDecodeError."""
    _no_sleep(monkeypatch)
    provider = OllamaProvider("m", base_url="http://mock", max_retries=1)
    provider._client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text="<html>bad gateway</html>"))
    )
    with pytest.raises(ProviderError, match="not valid JSON"):
        asyncio.run(provider.complete("x"))
    assert provider.stats["retries"] == 2
    asyncio.run(provider.aclose())


def test_non_object_json_body_is_a_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = OllamaProvider("m", base_url="http://mock")
    provider._client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=[1]))
    )
    with pytest.raises(ProviderError, match="expected a JSON object"):
        asyncio.run(provider.complete("x"))
    asyncio.run(provider.aclose())


# --------------------------------------------------------- CLI: multi-task run
def _invoke(args: list[str]) -> Any:
    from typer.testing import CliRunner

    from persianeval.cli import app

    return CliRunner().invoke(app, args)


def test_cli_run_multiple_tasks_dedupes_and_summarizes(tmp_path: Path) -> None:
    out = tmp_path / "results"
    outcome = _invoke(
        [
            "run",
            "--task",
            "reasoning,cultural_knowledge",
            "--task",
            "reasoning",
            "--provider",
            "dummy",
            "--model",
            "demo",
            "--limit",
            "2",
            "--no-cache",
            "--out",
            str(out),
        ]
    )
    assert outcome.exit_code == 0, outcome.output
    assert sorted(path.name for path in out.glob("*.json")) == [
        "cultural_knowledge__demo.json",
        "reasoning__demo.json",
    ]
    assert "task                            accuracy" in outcome.output


def test_cli_run_all_expands_to_every_task(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from persianeval import cli as cli_module
    from persianeval.tasks import all_task_classes

    seen: list[str] = []

    async def fake_run_task(task: Any, provider: Any, **kwargs: Any) -> Any:
        seen.append(task.name)
        raise ProviderError("offline test")  # short-circuit: no scoring needed

    monkeypatch.setattr(cli_module, "run_task", fake_run_task)
    outcome = _invoke(
        ["run", "--task", "all", "--provider", "dummy", "--model", "demo", "--out", str(tmp_path)]
    )
    assert seen == list(all_task_classes())
    assert outcome.exit_code == 1
    assert f"{len(seen)} of {len(seen)} task(s) failed" in outcome.output


def test_cli_run_keeps_finished_tasks_when_a_later_task_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from persianeval import cli as cli_module

    real_run_task = run_task

    async def flaky_run_task(task: Any, provider: Any, **kwargs: Any) -> Any:
        if task.name == "spelling":
            raise ProviderError("ollama:demo failed after 6 attempts: boom")
        return await real_run_task(task, provider, **kwargs)

    monkeypatch.setattr(cli_module, "run_task", flaky_run_task)
    out = tmp_path / "results"
    outcome = _invoke(
        [
            "run",
            "--task",
            "reasoning,spelling",
            "--provider",
            "dummy",
            "--model",
            "demo",
            "--limit",
            "1",
            "--no-cache",
            "--out",
            str(out),
        ]
    )
    assert outcome.exit_code == 1
    assert (out / "reasoning__demo.json").exists()  # earlier work is kept
    assert not (out / "spelling__demo.json").exists()
    assert "task spelling failed" in outcome.output
    assert "Traceback" not in outcome.output


@pytest.mark.parametrize(
    "extra",
    [
        ["--concurrency", "0"],
        ["--limit", "0"],
        ["--max-tokens", "0"],
        ["--rpm", "0"],
        ["--temperature", "-1"],
    ],
)
def test_cli_run_rejects_invalid_numbers(extra: list[str]) -> None:
    outcome = _invoke(["run", "--task", "reasoning", "--provider", "dummy", "--model", "demo", *extra])
    assert outcome.exit_code == 2


def test_cli_run_unknown_task_lists_choices() -> None:
    outcome = _invoke(["run", "--task", "nope", "--provider", "dummy", "--model", "demo"])
    assert outcome.exit_code == 2
    assert "reasoning" in outcome.output


def test_cli_run_model_name_cannot_escape_out_dir(tmp_path: Path) -> None:
    out = tmp_path / "results"
    outcome = _invoke(
        [
            "run",
            "--task",
            "reasoning",
            "--provider",
            "dummy",
            "--model",
            "../../../evil\\..\\x",
            "--limit",
            "1",
            "--no-cache",
            "--out",
            str(out),
        ]
    )
    assert outcome.exit_code == 0, outcome.output
    written = list(out.glob("*.json"))
    assert len(written) == 1
    assert written[0].parent == out
    assert "/" not in written[0].name and "\\" not in written[0].name


def test_run_task_rejects_zero_concurrency() -> None:
    with pytest.raises(ValueError, match="concurrency"):
        asyncio.run(run_task(get_task("reasoning"), DummyProvider(), concurrency=0))


def test_run_result_records_the_harness_version(tmp_path: Path) -> None:
    from persianeval.harness.results import harness_version

    result = asyncio.run(run_task(get_task("reasoning"), DummyProvider(), limit=1, cache_root=None))
    assert result.harness_version == harness_version()
    assert result.harness_version  # never empty for new runs


class _UsageProvider(ScriptedProvider):
    """Scripted provider that reports token usage."""

    async def _complete_once(
        self, prompt: str, *, system: str | None, max_tokens: int | None, temperature: float
    ) -> LLMResponse:
        base = await super()._complete_once(
            prompt, system=system, max_tokens=max_tokens, temperature=temperature
        )
        return LLMResponse(text=base.text, input_tokens=100, output_tokens=7)


def test_token_usage_is_recorded_per_item_and_totaled(tmp_path: Path) -> None:
    cache_root = tmp_path / "cache"
    task = get_task("cultural_knowledge")
    first = asyncio.run(run_task(task, _UsageProvider(["الف"]), max_requests=3, cache_root=cache_root))
    assert [(item.input_tokens, item.output_tokens) for item in first.items] == [(100, 7)] * 3
    assert first.metrics["input_tokens"] == 300
    assert first.metrics["output_tokens"] == 21
    cached = asyncio.run(run_task(task, _UsageProvider(["الف"]), max_requests=3, cache_root=cache_root))
    assert cached.n_cached == 3 and cached.metrics["input_tokens"] == 300  # usage survives the cache


def test_token_totals_are_omitted_when_usage_is_unknown() -> None:
    result = asyncio.run(run_task(get_task("reasoning"), DummyProvider(), limit=2, cache_root=None))
    assert "input_tokens" not in result.metrics
    assert "output_tokens" not in result.metrics


def test_on_item_receives_every_scored_item() -> None:
    seen: list[str] = []
    result = asyncio.run(
        run_task(
            get_task("reasoning"),
            DummyProvider(),
            limit=4,
            cache_root=None,
            on_item=lambda item: seen.append(item.id),
        )
    )
    assert sorted(seen) == sorted(item.id for item in result.items)


def test_cli_run_prints_token_usage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from persianeval import cli as cli_module

    monkeypatch.setattr(cli_module, "create_provider", lambda *args, **kwargs: _UsageProvider(["الف"]))
    outcome = _invoke(
        [
            "run",
            "--task",
            "cultural_knowledge",
            "--model",
            "m",
            "--limit",
            "2",
            "--no-cache",
            "--out",
            str(tmp_path),
        ]
    )
    assert outcome.exit_code == 0, outcome.output
    assert "tokens   : 200 in / 14 out" in outcome.output


def test_progress_bar_is_silent_without_a_terminal() -> None:
    from persianeval.cli import _ProgressBar
    from persianeval.harness.results import ItemResult

    bar = _ProgressBar("reasoning", 2, enabled=True)  # pytest's stderr is not a TTY
    bar.advance(ItemResult(id="x", score=1.0, passed=True, response="r", expected="e", scorer="exact"))
    bar.close()
    assert bar._progress is None


def test_progress_bar_tracks_items_on_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    from persianeval.cli import _ProgressBar
    from persianeval.harness.results import ItemResult

    monkeypatch.setattr(sys.stderr, "isatty", lambda: True, raising=False)
    bar = _ProgressBar("reasoning", 2, enabled=True)
    assert bar._progress is not None and bar._task_id is not None
    item = ItemResult(id="x", score=1.0, passed=True, response="r", expected="e", scorer="exact", cached=True)
    bar.advance(item)
    task = bar._progress.tasks[0]
    assert (task.completed, task.total, task.fields["cached"]) == (1, 2, 1)
    bar.close()
    assert bar._progress is None
