"""Provider presets, the generic OpenAI-compatible provider and shared rate limits."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from persianeval.harness.providers import (
    OPENAI_COMPATIBLE_PRESETS,
    PROVIDER_NAMES,
    OllamaProvider,
    OpenAICompatibleProvider,
    ProviderError,
    RateLimiter,
    ScriptedProvider,
    create_provider,
)


@pytest.mark.parametrize("name", sorted(OPENAI_COMPATIBLE_PRESETS))
def test_presets_use_their_endpoint_name_and_key(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    preset = OPENAI_COMPATIBLE_PRESETS[name]
    monkeypatch.setenv(preset.api_key_env, "secret")
    provider = create_provider(name, "some/model")
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider.provider_name == name
    assert provider._base_url == preset.base_url
    assert provider._api_key == "secret"


@pytest.mark.parametrize("name", sorted(OPENAI_COMPATIBLE_PRESETS))
def test_presets_require_their_key(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(OPENAI_COMPATIBLE_PRESETS[name].api_key_env, raising=False)
    with pytest.raises(ProviderError, match=OPENAI_COMPATIBLE_PRESETS[name].api_key_env):
        create_provider(name, "m")


def test_preset_request_hits_the_preset_url(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 1},
            },
        )

    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    provider = create_provider("openrouter", "qwen/qwen-2.5-7b-instruct")
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = asyncio.run(provider.complete("سلام"))
    assert response.text == "ok"
    assert str(seen[0].url) == "https://openrouter.ai/api/v1/chat/completions"
    assert seen[0].headers["Authorization"] == "Bearer or-key"
    assert json.loads(seen[0].content)["model"] == "qwen/qwen-2.5-7b-instruct"
    asyncio.run(provider.aclose())


def test_api_key_env_overrides_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEAM_DEEPSEEK_KEY", "team")
    provider = create_provider("deepseek", "deepseek-chat", api_key_env="TEAM_DEEPSEEK_KEY")
    assert provider._api_key == "team"  # type: ignore[attr-defined]
    monkeypatch.setenv("ALT_OPENAI", "alt")
    assert create_provider("openai", "gpt-4o", api_key_env="ALT_OPENAI")._api_key == "alt"  # type: ignore[attr-defined]


def test_base_url_overrides_a_preset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "k")
    provider = create_provider("groq", "m", base_url="https://proxy.example.test/v1/")
    assert provider._base_url == "https://proxy.example.test/v1"  # type: ignore[attr-defined]


def test_compatible_provider_requires_a_base_url() -> None:
    with pytest.raises(ProviderError, match="--base-url"):
        create_provider("compatible", "m")


def test_compatible_provider_without_key_env_sends_a_placeholder() -> None:
    provider = create_provider("compatible", "local-model", base_url="http://localhost:8080/v1")
    assert provider.provider_name == "compatible"
    assert provider._api_key == "EMPTY"  # type: ignore[attr-defined]


def test_vllm_runs_are_recorded_as_vllm(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: vLLM runs used to be recorded (and cached) as provider "openai"."""
    monkeypatch.delenv("VLLM_API_KEY", raising=False)
    provider = create_provider("vllm", "Qwen/Qwen2.5-7B-Instruct", base_url="http://gpu:8000/v1")
    assert provider.provider_name == "vllm"


def test_unknown_provider_lists_every_choice() -> None:
    with pytest.raises(ProviderError) as excinfo:
        create_provider("spacegpt", "m")
    for name in PROVIDER_NAMES:
        assert name in str(excinfo.value)


def test_shared_rate_limit_caps_model_and_judge_together() -> None:
    model = ScriptedProvider(["a"])
    judge = ScriptedProvider(["b"])
    model._limiter = RateLimiter(3, window_seconds=60.0)
    judge.share_rate_limit(model)

    async def scenario() -> None:
        await model.complete("1")
        await judge.complete("2")
        await model.complete("3")
        # The window now holds three slots; a fourth call from either side must wait.
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(judge.complete("4"), timeout=0.2)

    asyncio.run(scenario())


def test_request_counter_counts_attempts() -> None:
    provider = ScriptedProvider(["x"])
    for _ in range(3):
        asyncio.run(provider.complete("q"))
    assert provider.stats["requests"] == 3


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("prediction aborted, token repeat limit reached", [512, 128, 32, 512]),
        ("temporary server failure", [512, 512, 512, 512]),
    ],
)
def test_ollama_retry_budget_is_local_to_one_completion(message: str, expected: list[int]) -> None:
    budgets: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        budgets.append(json.loads(request.content)["options"]["num_predict"])
        if len(budgets) < 3:
            return httpx.Response(500, json={"error": message})
        return httpx.Response(200, json={"message": {"content": "ok"}})

    async def scenario() -> None:
        provider = OllamaProvider("local", max_retries=2)
        provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            for prompt in ("first", "second"):
                result = await provider.complete(prompt, max_tokens=512)
                assert result.text == "ok"
        finally:
            await provider.aclose()

    asyncio.run(scenario())
    assert budgets == expected


def test_ollama_persistent_repeat_abort_still_fails() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["options"]["num_predict"] == 16
        return httpx.Response(500, json={"error": "prediction aborted, token repeat limit reached"})

    async def scenario() -> None:
        provider = OllamaProvider("local", max_retries=1)
        provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            with pytest.raises(ProviderError, match="failed after 2 attempts"):
                await provider.complete("hello", max_tokens=16)
        finally:
            await provider.aclose()

    asyncio.run(scenario())
