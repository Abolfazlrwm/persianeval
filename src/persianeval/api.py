"""One-call evaluation API for scripts and notebooks.

>>> from persianeval import evaluate
>>> result = evaluate("reasoning", provider="dummy", model="demo", limit=5)
>>> result.n_items
5

:func:`evaluate` owns its event loop and provider; :func:`aevaluate` is the
same call for code that is already async (Jupyter cells, web services).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from persianeval.harness.providers import BaseProvider, create_provider
from persianeval.harness.results import RunResult
from persianeval.harness.runner import run_task
from persianeval.tasks import AbstractTask, get_task

#: Default response cache, shared with the CLI.
DEFAULT_CACHE_DIR = Path(".persianeval_cache")


async def aevaluate(
    task: str | AbstractTask,
    *,
    provider: str | BaseProvider = "openai",
    model: str | None = None,
    judge_model: str | None = None,
    base_url: str | None = None,
    api_key_env: str | None = None,
    rpm: int | None = None,
    limit: int | None = None,
    seed: int = 42,
    cache_dir: Path | None = DEFAULT_CACHE_DIR,
    **run_options: Any,
) -> RunResult:
    """Evaluate one task and return its :class:`RunResult` (async).

    Args:
        task: Task name (``"reasoning"``) or a task instance.
        provider: Provider name (see ``persianeval run --help``) or a ready
            provider instance. Instances are used as-is and not closed.
        model: Model identifier; required when ``provider`` is a name.
        judge_model: Separate judge for judge-scored tasks (same provider).
        base_url: Endpoint override, as on the CLI.
        api_key_env: Environment variable holding the API key.
        rpm: Requests-per-minute cap shared by the model and its judge.
        limit: Seeded random subset size; ``None`` evaluates every item.
        seed: Subset seed.
        cache_dir: Response/verdict cache; ``None`` disables caching.
        **run_options: Forwarded to :func:`persianeval.harness.run_task`
            (``temperature``, ``max_tokens``, ``concurrency``, ...).

    Returns:
        The run result; persist it with ``persianeval.harness.results.save_json``.

    Raises:
        ValueError: If ``provider`` is a name and ``model`` is missing.
        KeyError: On an unknown task name.
        ProviderError: On provider configuration or API failures.
    """
    task_obj = get_task(task) if isinstance(task, str) else task
    owned: list[BaseProvider] = []
    if isinstance(provider, BaseProvider):
        provider_obj = provider
    else:
        if not model:
            msg = "model is required when provider is given by name"
            raise ValueError(msg)
        provider_obj = create_provider(provider, model, base_url=base_url, api_key_env=api_key_env, rpm=rpm)
        owned.append(provider_obj)
    judge_obj: BaseProvider | None = None
    if judge_model is not None and judge_model != provider_obj.model:
        provider_name = provider if isinstance(provider, str) else provider_obj.provider_name
        judge_obj = create_provider(
            provider_name, judge_model, base_url=base_url, api_key_env=api_key_env, rpm=rpm
        )
        judge_obj.share_rate_limit(provider_obj)
        owned.append(judge_obj)
    try:
        return await run_task(
            task_obj,
            provider_obj,
            judge_provider=judge_obj,
            limit=limit,
            seed=seed,
            cache_root=cache_dir,
            **run_options,
        )
    finally:
        for client in owned:
            await client.aclose()


def evaluate(task: str | AbstractTask, **options: Any) -> RunResult:
    """Evaluate one task and return its :class:`RunResult` (blocking).

    Accepts the same keyword arguments as :func:`aevaluate`.

    Raises:
        RuntimeError: When called from a running event loop (e.g. a Jupyter
            cell); use ``await aevaluate(...)`` there instead.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(aevaluate(task, **options))
    msg = (
        "evaluate() cannot run inside an active event loop (Jupyter, async code); use `await aevaluate(...)`"
    )
    raise RuntimeError(msg)
