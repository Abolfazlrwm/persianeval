"""Async LLM providers: OpenAI, Anthropic, Ollama, vLLM + offline helpers.

All providers share a token-bucket-free sliding-window rate limiter, retry
with exponential backoff on 429/5xx and transport errors, and are built on
``httpx.AsyncClient``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass
from typing import Any, Final

import httpx

_DEFAULT_TIMEOUT_S: Final[float] = 120.0
_DEFAULT_MAX_RETRIES: Final[int] = 5
#: 408 request timeout, 429 rate limit, 5xx server errors and Anthropic's
#: 529 "overloaded" are transient and worth retrying.
_RETRYABLE_STATUS: Final[frozenset[int]] = frozenset({408, 429, 500, 502, 503, 504, 529})
#: Upper bound for a server-requested ``Retry-After`` wait, in seconds.
_MAX_RETRY_AFTER_S: Final[float] = 60.0


class ProviderError(RuntimeError):
    """Raised for configuration, authentication or unrecoverable API errors."""


@dataclass(frozen=True, slots=True)
class LLMResponse:
    """A single completion returned by any provider.

    Attributes:
        text: The assistant text content.
        input_tokens: Prompt token count when the provider reports it.
        output_tokens: Completion token count when the provider reports it.
        latency_ms: Wall-clock latency of the API call in milliseconds.
        raw: Provider-specific payload kept for debugging (never uploaded).
    """

    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: float = 0.0
    raw: dict[str, Any] | None = None


class RateLimiter:
    """Sliding-window rate limiter shared per provider instance.

    Args:
        requests_per_minute: Maximum requests allowed in the window;
            ``None`` disables limiting.
        window_seconds: Width of the sliding window in seconds. The
            production default is 60; tests shrink it to keep runtime low.
    """

    def __init__(self, requests_per_minute: int | None, *, window_seconds: float = 60.0) -> None:
        self._rpm = requests_per_minute
        self._window = window_seconds
        self._slots: deque[float] = deque()
        self._lock = asyncio.Lock()

    @property
    def requests_per_minute(self) -> int | None:
        """Configured limit, or ``None`` when unlimited."""
        return self._rpm

    async def acquire(self) -> None:
        """Await until one request slot is available."""
        if self._rpm is None:
            return
        async with self._lock:
            while True:
                now = time.monotonic()
                while self._slots and now - self._slots[0] >= self._window:
                    self._slots.popleft()
                if len(self._slots) < self._rpm:
                    self._slots.append(now)
                    return
                delay = self._window - (now - self._slots[0]) + 0.005
                await asyncio.sleep(delay)


class BaseProvider(ABC):
    """Common async plumbing for all providers.

    Subclasses implement :meth:`_complete_once`; :meth:`complete` adds the
    rate limiter and retry/backoff loop on top.

    Args:
        model: Model identifier sent to the API.
        rpm: Optional per-provider requests-per-minute limit.
        timeout_s: HTTP timeout in seconds.
        max_retries: Number of retries after the first failed attempt.
    """

    #: Short name used in result files and the cache key. A plain attribute
    #: (not a ClassVar) so preset-driven instances can carry their own name.
    provider_name: str = "base"

    def __init__(
        self,
        model: str,
        *,
        rpm: int | None = None,
        timeout_s: float = _DEFAULT_TIMEOUT_S,
        max_retries: int = _DEFAULT_MAX_RETRIES,
    ) -> None:
        self.model = model
        self.stats: dict[str, int] = {"requests": 0, "retries": 0}
        self._limiter = RateLimiter(rpm)
        self._timeout_s = timeout_s
        self._max_retries = max_retries
        self._client: httpx.AsyncClient | None = None

    def share_rate_limit(self, other: BaseProvider) -> None:
        """Draw request slots from ``other``'s limiter instead of a private one.

        Used for a judge served by the same endpoint as the evaluated model,
        so ``--rpm`` caps the combined traffic rather than each client alone.
        """
        self._limiter = other._limiter

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(self._timeout_s))
        return self._client

    async def aclose(self) -> None:
        """Close the underlying HTTP client."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def complete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> LLMResponse:
        """Complete a prompt with rate limiting and retries.

        Args:
            prompt: The user prompt.
            system: Optional system prompt.
            max_tokens: Optional completion budget forwarded to the API.
            temperature: Sampling temperature; PersianEval pins 0.0 for
                reproducibility.

        Returns:
            The parsed :class:`LLMResponse`.

        Raises:
            ProviderError: After exhausting all retries, or on a
                non-retryable HTTP error.
        """
        last_error: Exception | None = None
        for attempt in range(self._max_retries + 1):
            await self._limiter.acquire()
            self.stats["requests"] += 1
            try:
                return await self._complete_once(
                    prompt, system=system, max_tokens=max_tokens, temperature=temperature
                )
            except (httpx.TransportError, _RetryableStatusError) as exc:
                last_error = exc
                self.stats["retries"] += 1
                if attempt >= self._max_retries:
                    break
                # Ollama aborts a looping prediction without returning any text.
                # Retrying the same deterministic input with the same ceiling
                # reproduces the abort. Reduce only this request's upper bound.
                if (
                    self.provider_name == "ollama"
                    and isinstance(exc, _RetryableStatusError)
                    and str(exc).startswith("HTTP 500:")
                    and "prediction aborted, token repeat limit reached" in str(exc)
                    and max_tokens is not None
                    and max_tokens > 32
                ):
                    max_tokens = max(32, max_tokens // 4)
                    logging.getLogger(__name__).warning(
                        "Ollama repeat abort for %s: retrying with num_predict=%d", self.model, max_tokens
                    )
                delay = 0.5 * (2**attempt) + random.uniform(0.0, 0.25)
                if isinstance(exc, _RetryableStatusError) and exc.retry_after is not None:
                    delay = max(delay, exc.retry_after)
                await asyncio.sleep(delay)
        msg = f"{self.provider_name}:{self.model} failed after {self._max_retries + 1} attempts: {last_error}"
        raise ProviderError(msg) from last_error

    async def _post_json(
        self, url: str, payload: dict[str, Any], *, headers: dict[str, str] | None = None
    ) -> tuple[dict[str, Any], float]:
        """POST a JSON payload and return ``(decoded body, latency_ms)``.

        Raises:
            _RetryableStatusError: On transient HTTP statuses or a body that
                is not valid JSON (typically a proxy/gateway error page).
            ProviderError: On any other HTTP error or a non-object body.
        """
        client = self._ensure_client()
        start = time.perf_counter()
        response = await client.post(url, json=payload, headers=headers or {})
        latency_ms = (time.perf_counter() - start) * 1000.0
        status = response.status_code
        if status >= 400:
            detail = f"HTTP {status}: {response.text[:200]}"
            if status in _RETRYABLE_STATUS:
                raise _RetryableStatusError(detail, retry_after=_retry_after_seconds(response))
            raise ProviderError(detail)
        try:
            data: Any = response.json()
        except ValueError as exc:
            msg = f"HTTP {status} with a body that is not valid JSON: {response.text[:200]!r}"
            raise _RetryableStatusError(msg) from exc
        if not isinstance(data, dict):
            msg = f"HTTP {status}: expected a JSON object, got {type(data).__name__}"
            raise ProviderError(msg)
        return data, latency_ms

    @abstractmethod
    async def _complete_once(
        self,
        prompt: str,
        *,
        system: str | None,
        max_tokens: int | None,
        temperature: float,
    ) -> LLMResponse:
        """Perform exactly one API call (no retries)."""


class _RetryableStatusError(RuntimeError):
    """Internal signal for HTTP statuses worth retrying.

    Args:
        message: Human-readable description of the failure.
        retry_after: Server-requested wait in seconds (``Retry-After``).
    """

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def _retry_after_seconds(response: httpx.Response) -> float | None:
    """Parse a numeric ``Retry-After`` header, capped at a sane maximum.

    HTTP-date values and garbage are ignored (``None``): the exponential
    backoff still applies, so ignoring them is safe.
    """
    raw = response.headers.get("retry-after")
    if raw is None:
        return None
    try:
        seconds = float(raw)
    except ValueError:
        return None
    if seconds < 0 or seconds != seconds:  # negative or NaN
        return None
    return min(seconds, _MAX_RETRY_AFTER_S)


def _text_content(value: Any) -> str:
    """Coerce a provider ``content`` field to text.

    ``None`` (refusals, tool-call-only turns) must become an empty answer,
    never the literal string ``"None"`` that would then be scored.
    OpenAI-style content-part lists are joined by their ``text`` fields.
    """
    if value is None:
        return ""
    if isinstance(value, list):
        return "".join(
            str(part.get("text", ""))
            for part in value
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return str(value)


class OpenAIProvider(BaseProvider):
    """OpenAI Chat Completions provider (also speaks vLLM / OpenAI-compatible).

    Args:
        model: e.g. ``"gpt-4o"``.
        base_url: API root; defaults to ``https://api.openai.com/v1``.
        api_key: Bearer token; defaults to ``OPENAI_API_KEY``.
    """

    provider_name: str = "openai"

    def __init__(
        self,
        model: str,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(model, **kwargs)
        self._base_url = base_url or os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
        resolved_key = api_key or os.environ.get("OPENAI_API_KEY")
        if not resolved_key:
            msg = "OpenAI API key missing: set OPENAI_API_KEY or pass api_key explicitly"
            raise ProviderError(msg)
        self._api_key = resolved_key

    async def _complete_once(
        self,
        prompt: str,
        *,
        system: str | None,
        max_tokens: int | None,
        temperature: float,
    ) -> LLMResponse:
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        data, latency_ms = await self._post_json(
            f"{self._base_url.rstrip('/')}/chat/completions",
            payload,
            headers={"Authorization": f"Bearer {self._api_key}"},
        )
        choices = data.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            msg = f"OpenAI-compatible endpoint returned no choices: {str(data)[:200]}"
            raise ProviderError(msg)
        message = choices[0].get("message") or {}
        usage = data.get("usage") or {}
        return LLMResponse(
            text=_text_content(message.get("content")),
            input_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
            latency_ms=latency_ms,
            raw=data,
        )


class ZaiProvider(OpenAIProvider):
    """Z.ai (Zhipu) Chat Completions provider for GLM models.

    Z.ai exposes an OpenAI-compatible ``/chat/completions`` endpoint, so the
    request/response handling is inherited from :class:`OpenAIProvider`; only
    the defaults for the endpoint and the credential differ.

    Args:
        model: e.g. ``"glm-4-plus"``.
        base_url: API root; defaults to ``ZAI_BASE_URL`` or
            ``https://api.z.ai/api/paas/v4``.
        api_key: Bearer token; defaults to ``ZAI_API_KEY``.
    """

    provider_name: str = "zai"

    def __init__(
        self,
        model: str,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        **kwargs: Any,
    ) -> None:
        resolved_key = api_key or os.environ.get("ZAI_API_KEY")
        if not resolved_key:
            msg = "Z.ai API key missing: set ZAI_API_KEY or pass api_key explicitly"
            raise ProviderError(msg)
        super().__init__(
            model,
            base_url=base_url or os.environ.get("ZAI_BASE_URL", "https://api.z.ai/api/paas/v4"),
            api_key=resolved_key,
            **kwargs,
        )


@dataclass(frozen=True, slots=True)
class EndpointPreset:
    """A hosted OpenAI-compatible endpoint: default base URL and key variable."""

    base_url: str
    api_key_env: str


#: Hosted services that speak the OpenAI chat-completions protocol. Base URLs
#: are taken from each service's API documentation; an explicit ``--base-url``
#: always wins. ``zai`` keeps its dedicated class for backwards compatibility.
OPENAI_COMPATIBLE_PRESETS: Final[dict[str, EndpointPreset]] = {
    "openrouter": EndpointPreset("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "deepseek": EndpointPreset("https://api.deepseek.com", "DEEPSEEK_API_KEY"),
    "groq": EndpointPreset("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "gemini": EndpointPreset("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
}


class OpenAICompatibleProvider(OpenAIProvider):
    """Any OpenAI-compatible chat-completions endpoint under its own name.

    The name is what result files and the cache key record, so a run against
    OpenRouter or a local vLLM server is never mislabeled as ``openai``.

    Args:
        model: Model identifier as the endpoint expects it.
        name: Provider label recorded in results (e.g. ``"openrouter"``).
        base_url: API root, the part before ``/chat/completions``.
        api_key: Bearer token (some local servers accept any value).
    """

    def __init__(self, model: str, *, name: str, base_url: str, api_key: str, **kwargs: Any) -> None:
        super().__init__(model, base_url=base_url, api_key=api_key, **kwargs)
        self.provider_name = name


class AnthropicProvider(BaseProvider):
    """Anthropic Messages API provider.

    Args:
        model: e.g. ``"claude-sonnet-4-5"``.
        base_url: API root; defaults to ``https://api.anthropic.com``.
        api_key: API key; defaults to ``ANTHROPIC_API_KEY``.
    """

    provider_name: str = "anthropic"

    def __init__(
        self,
        model: str,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(model, **kwargs)
        self._base_url = base_url or os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com")
        resolved_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not resolved_key:
            msg = "Anthropic API key missing: set ANTHROPIC_API_KEY or pass api_key explicitly"
            raise ProviderError(msg)
        self._api_key = resolved_key

    async def _complete_once(
        self,
        prompt: str,
        *,
        system: str | None,
        max_tokens: int | None,
        temperature: float,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens if max_tokens is not None else 1024,
            "temperature": temperature,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            payload["system"] = system
        data, latency_ms = await self._post_json(
            f"{self._base_url.rstrip('/')}/v1/messages",
            payload,
            headers={
                "x-api-key": self._api_key,
                "anthropic-version": "2023-06-01",
            },
        )
        blocks = data.get("content") or []
        text = "".join(
            str(block.get("text", ""))
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        )
        usage = data.get("usage") or {}
        return LLMResponse(
            text=text,
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
            latency_ms=latency_ms,
            raw=data,
        )


class OllamaProvider(BaseProvider):
    """Ollama provider for local open-source models.

    Args:
        model: e.g. ``"qwen2.5:7b-instruct"``.
        base_url: Ollama root; defaults to ``OLLAMA_BASE_URL`` or
            ``http://localhost:11434``.
    """

    provider_name: str = "ollama"

    def __init__(self, model: str, *, base_url: str | None = None, **kwargs: Any) -> None:
        super().__init__(model, **kwargs)
        self._base_url = (base_url or os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")).rstrip("/")

    async def _complete_once(
        self,
        prompt: str,
        *,
        system: str | None,
        max_tokens: int | None,
        temperature: float,
    ) -> LLMResponse:
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        options: dict[str, Any] = {"temperature": temperature}
        if max_tokens is not None:
            options["num_predict"] = max_tokens
        data, latency_ms = await self._post_json(
            f"{self._base_url}/api/chat",
            {"model": self.model, "messages": messages, "stream": False, "options": options},
        )
        message = data.get("message") or {}
        return LLMResponse(
            text=_text_content(message.get("content")),
            input_tokens=data.get("prompt_eval_count"),
            output_tokens=data.get("eval_count"),
            latency_ms=latency_ms,
            raw=data,
        )


class ScriptedProvider(BaseProvider):
    """Deterministic offline provider returning pre-scripted responses.

    Used by the test suite and for pipeline validation runs; it never talks
    to a network. Responses are returned in order and the list cycles when
    exhausted.

    Args:
        responses: The canned responses to replay.
    """

    provider_name: str = "scripted"

    def __init__(self, responses: list[str], model: str = "scripted", **kwargs: Any) -> None:
        super().__init__(model=model, **kwargs)
        if not responses:
            msg = "ScriptedProvider requires at least one response"
            raise ProviderError(msg)
        self._responses = responses
        self._cursor = 0

    @property
    def calls(self) -> int:
        """Number of completed API calls (used by tests and cache checks)."""
        return self._cursor

    async def _complete_once(
        self,
        prompt: str,
        *,
        system: str | None,
        max_tokens: int | None,
        temperature: float,
    ) -> LLMResponse:
        text = self._responses[self._cursor % len(self._responses)]
        self._cursor += 1
        return LLMResponse(text=text, latency_ms=0.0)


class DummyProvider(ScriptedProvider):
    """Offline provider for validating the CLI pipeline end to end.

    Returns a single fixed Persian string; never intended for real scoring.
    """

    provider_name: str = "dummy"

    def __init__(self, model: str = "demo", **kwargs: Any) -> None:
        super().__init__(
            responses=["پاسخ آفلاین نمونه برای اعتبارسنجی خط لوله PersianEval."],
            model=model,
            **kwargs,
        )


#: Every name accepted by :func:`create_provider`, in help-text order.
PROVIDER_NAMES: Final[tuple[str, ...]] = (
    "openai",
    "anthropic",
    "ollama",
    "vllm",
    "zai",
    *OPENAI_COMPATIBLE_PRESETS,
    "compatible",
    "dummy",
)


def _require_key(env_var: str, provider: str) -> str:
    key = os.environ.get(env_var)
    if not key:
        msg = f"{provider} API key missing: set {env_var}"
        raise ProviderError(msg)
    return key


def create_provider(
    provider: str,
    model: str,
    *,
    base_url: str | None = None,
    api_key_env: str | None = None,
    rpm: int | None = None,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    max_retries: int = _DEFAULT_MAX_RETRIES,
) -> BaseProvider:
    """Factory mapping CLI provider names to provider instances.

    Args:
        provider: One of :data:`PROVIDER_NAMES`.
        model: Model identifier.
        base_url: Endpoint override. Required for ``compatible``; ``vllm``
            also accepts ``VLLM_BASE_URL``.
        api_key_env: Environment variable holding the API key, overriding the
            provider's default (required for ``compatible`` unless the server
            needs no key, in which case it may be omitted).
        rpm: Requests-per-minute cap for this provider instance.
        timeout_s: HTTP timeout in seconds.
        max_retries: Retry budget per request.

    Returns:
        A configured, ready-to-use provider.

    Raises:
        ProviderError: On unknown provider names or missing configuration.
    """
    common: dict[str, Any] = {"rpm": rpm, "timeout_s": timeout_s, "max_retries": max_retries}
    if provider == "openai":
        key = _require_key(api_key_env, "OpenAI") if api_key_env else None
        return OpenAIProvider(model, base_url=base_url, api_key=key, **common)
    if provider == "anthropic":
        key = _require_key(api_key_env, "Anthropic") if api_key_env else None
        return AnthropicProvider(model, base_url=base_url, api_key=key, **common)
    if provider == "ollama":
        return OllamaProvider(model, base_url=base_url, **common)
    if provider == "vllm":
        resolved_url = base_url or os.environ.get("VLLM_BASE_URL")
        if not resolved_url:
            msg = "vLLM requires --base-url or the VLLM_BASE_URL environment variable"
            raise ProviderError(msg)
        return OpenAICompatibleProvider(
            model,
            name="vllm",
            base_url=resolved_url.rstrip("/"),
            api_key=os.environ.get(api_key_env or "VLLM_API_KEY", "EMPTY"),
            **common,
        )
    if provider == "zai":
        key = _require_key(api_key_env, "Z.ai") if api_key_env else None
        return ZaiProvider(model, base_url=base_url, api_key=key, **common)
    if provider in OPENAI_COMPATIBLE_PRESETS:
        preset = OPENAI_COMPATIBLE_PRESETS[provider]
        return OpenAICompatibleProvider(
            model,
            name=provider,
            base_url=(base_url or preset.base_url).rstrip("/"),
            api_key=_require_key(api_key_env or preset.api_key_env, provider),
            **common,
        )
    if provider == "compatible":
        if not base_url:
            msg = "the 'compatible' provider requires --base-url (the part before /chat/completions)"
            raise ProviderError(msg)
        key = _require_key(api_key_env, "endpoint") if api_key_env else "EMPTY"
        return OpenAICompatibleProvider(
            model, name="compatible", base_url=base_url.rstrip("/"), api_key=key, **common
        )
    if provider == "dummy":
        return DummyProvider(model=model, **common)
    msg = f"unknown provider '{provider}'; expected one of: {', '.join(PROVIDER_NAMES)}"
    raise ProviderError(msg)
