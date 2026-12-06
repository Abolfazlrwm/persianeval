"""Tests for `persianeval doctor` and its checks."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

import httpx
import pytest
from typer.testing import CliRunner

from persianeval.cli import app
from persianeval.harness import doctor
from persianeval.harness.doctor import (
    Check,
    check_cache,
    check_datasets,
    check_ollama,
    check_providers,
    run_checks,
)
from persianeval.tasks.base import DATA_ROOT

runner = CliRunner()
KEY_VARS = [
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "OPENROUTER_API_KEY",
    "DEEPSEEK_API_KEY",
    "GROQ_API_KEY",
    "GEMINI_API_KEY",
    "ZAI_API_KEY",
]


def test_installed_datasets_match_their_checksums() -> None:
    checks = {check.name: check for check in check_datasets()}
    assert checks["dataset checksums"].status == "ok"
    assert checks["dataset checksums"].detail.startswith("13/13")
    assert checks["tasks"].status == "ok" and "2,600 items" in checks["tasks"].detail


def test_tampered_dataset_is_reported(tmp_path: Path) -> None:
    copy = tmp_path / "v1"
    shutil.copytree(DATA_ROOT, copy)
    target = copy / "reasoning.jsonl"
    target.write_bytes(target.read_bytes() + b"\n")
    checks = {check.name: check for check in check_datasets(copy)}
    assert checks["dataset checksums"].status == "fail"
    assert "reasoning.jsonl" in checks["dataset checksums"].detail


def test_missing_manifest_is_a_failure(tmp_path: Path) -> None:
    (check,) = check_datasets(tmp_path)
    assert check.status == "fail" and "SHA256SUMS" in check.detail


def test_api_keys_are_reported_without_values(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in KEY_VARS:
        monkeypatch.delenv(var, raising=False)
    (check,) = check_providers()
    assert check.status == "warn" and "OPENROUTER_API_KEY" in check.detail

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-super-secret-value")
    (check,) = check_providers()
    assert check.status == "ok" and "openrouter (OPENROUTER_API_KEY)" in check.detail
    assert "sk-super-secret-value" not in check.detail


def test_ollama_reachability(monkeypatch: pytest.MonkeyPatch) -> None:
    def reachable(url: str, timeout: float) -> httpx.Response:
        return httpx.Response(
            200, json={"models": [{"name": "a"}, {"name": "b"}]}, request=httpx.Request("GET", url)
        )

    monkeypatch.setattr(httpx, "get", reachable)
    check = check_ollama("http://ollama.test:11434")
    assert check.status == "ok" and "2 model(s)" in check.detail

    def unreachable(url: str, timeout: float) -> httpx.Response:
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "get", unreachable)
    check = check_ollama("http://ollama.test:11434")
    assert check.status == "warn" and "not reachable" in check.detail


def test_cache_check_counts_entries(tmp_path: Path) -> None:
    assert "(empty)" in check_cache(tmp_path / "missing").detail
    (tmp_path / "ab").mkdir()
    (tmp_path / "ab" / "x.json").write_text("{}", encoding="utf-8")
    assert "1 entries" in check_cache(tmp_path).detail


def test_run_checks_skips_the_network_by_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> httpx.Response:
        raise AssertionError("doctor must stay offline without --network")

    monkeypatch.setattr(httpx, "get", forbidden)
    names = [check.name for check in run_checks(cache_dir=tmp_path)]
    assert "ollama" not in names
    assert names[0] == "persianeval" and names[-1] == "cache"


def test_cli_doctor_text_json_and_exit_codes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    outcome = runner.invoke(app, ["doctor", "--cache-dir", str(tmp_path)])
    assert outcome.exit_code == 0, outcome.output
    assert "dataset checksums" in outcome.output

    outcome = runner.invoke(app, ["doctor", "--json", "--cache-dir", str(tmp_path)])
    payload = json.loads(outcome.output)
    assert {entry["name"] for entry in payload} >= {"python", "dataset checksums", "sandboxed code"}

    monkeypatch.setattr(doctor, "run_checks", lambda **kwargs: [Check("datasets", "fail", "tampered")])
    outcome = runner.invoke(app, ["doctor"])
    assert outcome.exit_code == 1
    assert "FAIL" in outcome.output


def test_shell_completion_is_offered() -> None:
    outcome = runner.invoke(app, ["--help"])
    # rich colors the help on CI (it detects GITHUB_ACTIONS); escape codes can split option names.
    plain = re.sub(r"\x1b\[[0-9;]*m", "", outcome.output)
    assert "--install-completion" in plain
