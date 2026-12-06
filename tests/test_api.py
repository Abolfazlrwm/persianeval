"""Tests for the one-call evaluate()/aevaluate() API."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from persianeval import aevaluate, evaluate
from persianeval.harness.providers import ScriptedProvider
from persianeval.tasks import get_task


def test_evaluate_by_name_runs_offline(tmp_path: Path) -> None:
    result = evaluate("reasoning", provider="dummy", model="demo", limit=3, cache_dir=tmp_path / "cache")
    assert result.task == "reasoning"
    assert result.n_items == 3
    assert result.provider == "dummy"
    assert any((tmp_path / "cache").rglob("*.json"))  # responses were cached


def test_evaluate_accepts_a_task_instance_and_disables_cache() -> None:
    result = evaluate(get_task("spelling"), provider="dummy", model="demo", limit=2, cache_dir=None)
    assert result.task == "spelling" and result.n_cached == 0


def test_provider_instances_are_used_and_left_open() -> None:
    provider = ScriptedProvider(["الف"], model="mine")
    result = evaluate("cultural_knowledge", provider=provider, limit=2, cache_dir=None)
    assert result.model == "mine"
    assert provider.calls == 2


def test_run_options_are_forwarded() -> None:
    result = evaluate("reasoning", provider="dummy", model="demo", limit=2, cache_dir=None, max_tokens=64)
    assert result.max_tokens == 64


def test_model_is_required_with_a_provider_name() -> None:
    with pytest.raises(ValueError, match="model is required"):
        evaluate("reasoning", provider="dummy", limit=1)


def test_unknown_task_raises_key_error() -> None:
    with pytest.raises(KeyError):
        evaluate("no_such_task", provider="dummy", model="demo")


def test_evaluate_refuses_to_nest_inside_a_running_loop() -> None:
    async def inside() -> None:
        with pytest.raises(RuntimeError, match="aevaluate"):
            evaluate("reasoning", provider="dummy", model="demo", limit=1, cache_dir=None)

    asyncio.run(inside())


def test_aevaluate_with_a_separate_judge(tmp_path: Path) -> None:
    async def scenario() -> None:
        result = await aevaluate(
            "translation_fa_en",
            provider="dummy",
            model="model-under-test",
            judge_model="judge",
            limit=2,
            cache_dir=None,
        )
        assert result.judge_model == "judge"
        assert all(item.scorer == "llm_judge" for item in result.items)

    asyncio.run(scenario())
