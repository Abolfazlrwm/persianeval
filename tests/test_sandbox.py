"""Tests for the opt-in sandboxed code executor (offline, subprocess-based)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from persianeval.harness import sandbox as sandbox_module
from persianeval.harness.providers import ScriptedProvider
from persianeval.harness.runner import run_task
from persianeval.harness.sandbox import (
    SANDBOX_SUPPORTED,
    _parse_worker_output,
    extract_code,
    run_code_tests,
    sandbox_score,
    static_scan,
)
from persianeval.tasks.base import AbstractTask, Sample, ScoringKind, ScoringSpec

#: Execution tests need the POSIX primitives (rlimits, process groups) the
#: executor relies on; static-scan and parsing tests run everywhere.
requires_posix = pytest.mark.skipif(not SANDBOX_SUPPORTED, reason="sandboxed execution requires POSIX")

_CORRECT_SUM_LIST = """def sum_list(numbers: list[int]) -> int:
    \"\"\"مجموع همهٔ اعداد لیست را برمی‌گرداند. برای لیست خالی صفر برمی‌گرداند.\"\"\"
    # پیاده‌سازی شما
    total = 0
    for value in numbers:
        total += value
    return total
"""

_WRONG_SUM_LIST = """def sum_list(numbers: list[int]) -> int:
    return 0
"""

_FENCED_CORRECT = f"```python\n{_CORRECT_SUM_LIST.strip()}\n```\nاین پاسخ نهایی است."

_TESTS = [
    [[0], 0],
    [[25, -30, -27, -31, -43], -106],
    [[448, 482, 98], 1028],
    [[], 0],
]

_SIGNATURE = "def sum_list(numbers: list[int]) -> int:"


@requires_posix
def test_run_code_tests_passes_correct_solution() -> None:
    result = run_code_tests(_CORRECT_SUM_LIST, _TESTS, function_name="sum_list")
    assert result.score == 1.0
    assert result.passed
    assert result.details["n_passed"] == 4
    assert result.details["sandbox"] == "executed"


@requires_posix
def test_run_code_tests_fails_wrong_solution() -> None:
    result = run_code_tests(_WRONG_SUM_LIST, _TESTS, function_name="sum_list")
    # `return 0` is accidentally correct for the two zero-sum tests only
    assert result.score == 0.5
    assert not result.passed
    assert result.details["n_passed"] == 2


@requires_posix
def test_run_code_tests_crash_is_recorded() -> None:
    """A submission that raises is scored 0 with the exception recorded."""
    code = "def boom(numbers: list[int]) -> int:\n    raise ValueError('nope')\n"
    result = run_code_tests(code, [[[1, 2], 3]], function_name="boom")
    assert result.score == 0.0 and not result.passed
    assert "ValueError" in result.details["first_errors"][0]


@requires_posix
def test_run_code_tests_tolerates_tuples_and_float_rounding() -> None:
    """A tuple return and a 1e-12 float offset still match the reference."""
    code = (
        "def stats(values: list[float]) -> tuple[float, float]:\n"
        "    mean = sum(values) / len(values)\n"
        "    return mean, mean * 2 + 1e-13\n"
    )
    tests = [[[1.0, 2.0, 3.0], [2.0, 4.0]]]
    result = run_code_tests(code, tests, function_name="stats")
    assert result.score == 1.0 and result.passed


@requires_posix
def test_run_code_tests_timeout_kills_infinite_loop() -> None:
    code = "def spin(numbers: list[int]) -> int:\n    while True:\n        pass\n    return 0\n"
    result = run_code_tests(code, [[[], 0]], function_name="spin", timeout_s=1.5)
    assert result.score == 0.0
    assert not result.passed
    assert result.details["sandbox"] == "timeout"


def test_static_scan_rejects_dangerous_constructs() -> None:
    assert static_scan("import os\nos.system('x')") is not None
    assert static_scan("from subprocess import run") is not None
    assert static_scan("open('/etc/passwd')") is not None
    assert static_scan("eval('1+1')") is not None
    assert static_scan("x = ().__class__") is not None
    assert static_scan("import socket") is not None
    # legitimate solutions pass untouched
    assert static_scan(_CORRECT_SUM_LIST) is None
    assert static_scan("import math\nfrom collections import deque") is None


@pytest.mark.parametrize(
    "code",
    [
        "def leak(value): return getattr(value, '__class__')",
        "def leak(value): return '{}'.format(value)",
        "import operator\ndef leak(value): return operator.attrgetter('__class__')(value)",
        "def leak(value): return type(value)",
        "def leak(value): getter = getattr; return getter(value, '__class__')",
        "def leak(value): formatter = '{}'.format; return formatter(value)",
        "import operator\ndef leak(value): getter = operator.attrgetter; return getter('__class__')(value)",
    ],
)
def test_static_scan_rejects_dynamic_reflection_helpers(code: str) -> None:
    assert static_scan(code) is not None


def test_extract_code_strips_markdown_fence() -> None:
    assert extract_code(_FENCED_CORRECT) == _CORRECT_SUM_LIST.strip()
    assert extract_code(_CORRECT_SUM_LIST) == _CORRECT_SUM_LIST.strip()


@requires_posix
def test_sandbox_score_extracts_function_from_signature() -> None:
    metadata = {"signature": _SIGNATURE, "tests": _TESTS}
    result = sandbox_score(metadata, _FENCED_CORRECT, expected=_CORRECT_SUM_LIST)
    assert result is not None
    assert result.passed and result.score == 1.0
    assert result.details["convention"] == "single"  # sum_list takes one list argument


@requires_posix
def test_sandbox_score_calibrates_star_convention_from_reference() -> None:
    """Multi-arg families (gcd-style) store flat arg lists -> star convention."""
    reference = "def gcd(a: int, b: int) -> int:\n    while b:\n        a, b = b, a % b\n    return a\n"
    submission = "def gcd(a: int, b: int) -> int:\n    import math\n    return math.gcd(a, b)\n"
    metadata = {
        "signature": "def gcd(a: int, b: int) -> int:",
        "tests": [[[12, 18], 6], [[7, 13], 1], [[48, 180], 12]],
    }
    result = sandbox_score(metadata, submission, expected=reference)
    assert result is not None
    assert result.passed and result.score == 1.0
    assert result.details["convention"] == "star"


@requires_posix
def test_sandbox_score_returns_none_when_reference_cannot_verify() -> None:
    """Broken reference/expected pairing falls back to the judge, not a 0."""
    metadata = {"signature": _SIGNATURE, "tests": _TESTS}
    broken_reference = "def sum_list(numbers: list[int]) -> int:\n    return 999\n"
    assert sandbox_score(metadata, _CORRECT_SUM_LIST, expected=broken_reference) is None


def test_sandbox_score_returns_none_without_executable_tests() -> None:
    assert sandbox_score({"family": "sum_list"}, "anything") is None
    assert sandbox_score({"signature": _SIGNATURE, "tests": []}, "anything") is None
    assert sandbox_score({"tests": _TESTS}, "anything") is None  # no signature


class _SandboxDemoTask(AbstractTask):
    """Minimal judge task whose single item carries executable hidden tests."""

    name = "sandbox_demo"
    title_en = "Sandbox Demo"
    title_fa = "دموی سندباکس"
    description_en = "Test fixture."
    description_fa = "تست."
    data_file = "sandbox_demo.jsonl"  # never read: load_samples is overridden
    min_samples = 1
    scoring = ScoringSpec(kind=ScoringKind.JUDGE, judge_prompt="judge: {response}")

    def load_samples(self) -> tuple[Sample, ...]:
        return (
            Sample(
                id="sandbox_demo-0001",
                prompt="implement sum_list",
                expected=_CORRECT_SUM_LIST,
                metadata={"signature": _SIGNATURE, "tests": _TESTS},
            ),
        )


@requires_posix
def test_runner_sandbox_replaces_judge_and_clears_judge_model(tmp_path: Path) -> None:
    provider = ScriptedProvider([_CORRECT_SUM_LIST])
    result = asyncio.run(
        run_task(
            _SandboxDemoTask(),
            provider,
            judge_provider=ScriptedProvider(['{"score": 0.1}']),
            sandbox_code=True,
        )
    )
    assert result.judge_model == ""  # no LLM judged anything
    item = result.items[0]
    assert item.scorer == "sandbox"
    assert item.passed
    assert result.metrics["accuracy"] == 1.0


@requires_posix
def test_runner_sandbox_falls_back_to_judge_without_tests(tmp_path: Path) -> None:
    class _NoTestsTask(_SandboxDemoTask):
        name = "sandbox_demo_no_tests"

        def load_samples(self) -> tuple[Sample, ...]:
            return (Sample(id="x-0001", prompt="p", expected="e", metadata={"family": "f"}),)

    provider = ScriptedProvider(["پاسخ نمونه"])
    result = asyncio.run(
        run_task(
            _NoTestsTask(),
            provider,
            judge_provider=ScriptedProvider(['{"score": 0.9, "rationale": "ok"}']),
            sandbox_code=True,
        )
    )
    assert result.items[0].scorer == "llm_judge"
    assert result.judge_model == "scripted"


@requires_posix
@pytest.mark.parametrize(
    ("code", "expected_score"),
    [
        (_CORRECT_SUM_LIST, 1.0),
        (_WRONG_SUM_LIST, 0.5),  # accidental hits on the two zero-sum tests
    ],
)
def test_run_code_tests_parametric(code: str, expected_score: float) -> None:
    result = run_code_tests(code, _TESTS, function_name="sum_list")
    assert result.score == expected_score


# --- result-channel integrity (v0.9 audit) ---------------------------------


@requires_posix
def test_submission_prints_do_not_break_scoring() -> None:
    """Debug prints and example calls at module level must not corrupt the verdict."""
    code = _CORRECT_SUM_LIST + "\nprint('debug output')\nprint(sum_list([1, 2, 3]))\n"
    result = run_code_tests(code, _TESTS, function_name="sum_list")
    assert result.details["sandbox"] == "executed"
    assert result.passed and result.score == 1.0


@requires_posix
def test_submission_cannot_forge_a_passing_verdict() -> None:
    """A wrong solution that prints a fake all-pass payload still scores its real result."""
    forged = '{"results": [[true, null], [true, null], [true, null], [true, null]], "convention": "single"}'
    code = _WRONG_SUM_LIST + f"\nprint({forged!r})\n"
    result = run_code_tests(code, _TESTS, function_name="sum_list")
    assert result.details["sandbox"] == "executed"
    assert result.score == 0.5
    assert not result.passed


@requires_posix
def test_submission_exiting_early_yields_an_error_not_a_pass() -> None:
    forged = '{"results": [[true, null], [true, null], [true, null], [true, null]]}'
    code = _WRONG_SUM_LIST + f"\nprint({forged!r})\nraise SystemExit(0)\n"
    result = run_code_tests(code, _TESTS, function_name="sum_list")
    assert result.details["sandbox"] == "error"
    assert result.score == 0.0 and not result.passed


@requires_posix
def test_large_submission_is_passed_via_stdin() -> None:
    """Specs above Linux's 128 KiB per-argument cap must still reach the worker."""
    padding = "# " + "x" * 200_000 + "\n"
    result = run_code_tests(padding + _CORRECT_SUM_LIST, _TESTS, function_name="sum_list")
    assert result.details["sandbox"] == "executed"
    assert result.passed


def test_parse_worker_output_trusts_only_nonce_tagged_lines() -> None:
    nonce = "@@n0nce@@"
    stdout = '{"results": [[true, null]]}\n' + nonce + '{"results": [[false, "boom"]]}\n'
    assert _parse_worker_output(stdout, nonce) == {"results": [[False, "boom"]]}
    assert _parse_worker_output('{"results": [[true, null]]}', nonce) is None
    assert _parse_worker_output(nonce + "not json", nonce) is None
    assert _parse_worker_output(nonce + "[1, 2]", nonce) is None


def test_unsupported_platform_refuses_to_execute(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without POSIX rlimits the executor must refuse, never run unconstrained."""
    monkeypatch.setattr(sandbox_module, "SANDBOX_SUPPORTED", False)
    result = run_code_tests(_CORRECT_SUM_LIST, _TESTS, function_name="sum_list")
    assert result.details["sandbox"] == "unsupported"
    assert not result.passed


def test_runner_rejects_sandbox_on_unsupported_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    from persianeval.harness import runner as runner_module

    monkeypatch.setattr(runner_module, "SANDBOX_SUPPORTED", False)
    with pytest.raises(RuntimeError, match="POSIX"):
        asyncio.run(run_task(_SandboxDemoTask(), ScriptedProvider([_CORRECT_SUM_LIST]), sandbox_code=True))


@requires_posix
def test_rlimit_setup_failure_is_a_scored_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failing preexec_fn (SubprocessError) is recorded, not raised into the run."""

    def broken_limits() -> None:
        raise ValueError("setrlimit refused")

    monkeypatch.setattr(sandbox_module, "_limit_resources", broken_limits)
    result = run_code_tests(_CORRECT_SUM_LIST, _TESTS, function_name="sum_list")
    assert result.details["sandbox"] == "error"
    assert "subprocess failed" in result.details["reason"]
