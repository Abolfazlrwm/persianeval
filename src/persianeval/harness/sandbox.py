"""Opt-in resource-limited code execution for trusted local experiments (not a security sandbox).

The judge-only scorer of ``code_with_persian_comments`` analyzes the
submitted code without running it (ADR 0002). This module adds the
complementary signal: executing the submitted function against the
item's frozen ``metadata["tests"]`` (``[[args..., expected], ...]``)
inside a resource-limited subprocess; no kernel or network isolation is provided.

Defense in depth, in order:

1. **Best-effort static AST scan** — imports outside a small allowlist,
   dangerous builtins, common reflection helpers and dunder-attribute access
   are rejected. This is a filter, not a complete Python security boundary.
2. **Process/resource limits** — the worker runs in a fresh interpreter
   with a reduced environment, scratch cwd and RLIMIT ceilings for CPU,
   address space, file size and process count. It still shares the host kernel.
3. **Hard timeout** — the parent kills the whole process group when the
   wall-clock budget expires (infinite loops are a scored outcome, not
   a crash).

**Security warning:** kernel-level isolation (network namespaces, seccomp,
containers) is not provided. These checks do not make arbitrary Python safe.
Only use this option with trusted outputs on a disposable, isolated host;
never run it against untrusted model output or where secrets are available.
The public weekly leaderboard intentionally does not enable this option.
"""

from __future__ import annotations

import ast
import contextlib
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

if sys.platform != "win32":  # POSIX-only: rlimits and process groups
    import resource

#: Whether this platform provides the POSIX primitives the executor relies
#: on (``resource`` rlimits, ``start_new_session`` and ``os.killpg``). On
#: other platforms the executor refuses to run instead of silently dropping
#: its resource ceilings.
SANDBOX_SUPPORTED: Final[bool] = sys.platform != "win32"

#: Modules a function-completion solution may legitimately import.
_ALLOWED_IMPORTS: Final[frozenset[str]] = frozenset(
    {
        "math",
        "re",
        "string",
        "itertools",
        "functools",
        "collections",
        "statistics",
        "decimal",
        "fractions",
        "unicodedata",
        "datetime",
        "operator",
        "random",
    }
)

#: Builtins that must never be called inside the sandbox.
_DENIED_NAMES: Final[frozenset[str]] = frozenset(
    {
        "open",
        "eval",
        "exec",
        "compile",
        "__import__",
        "input",
        "breakpoint",
        "globals",
        "locals",
        "vars",
        "getattr",
        "setattr",
        "delattr",
        "hasattr",
        "dir",
        "help",
        "type",
        "object",
        "super",
        "format",
        "format_map",
        "attrgetter",
        "methodcaller",
    }
)

#: Dunder attribute/name access is denied except for these.
_ALLOWED_DUNDERS: Final[frozenset[str]] = frozenset({"__name__"})

_WORKER_TEMPLATE: Final[str] = """\
import json, math, sys

# The spec arrives on stdin (argv is capped at 128 KiB per argument on Linux).
spec = json.loads(sys.stdin.read())

# Result channel: only lines tagged with the parent's per-run nonce count.
# Submission output (debug prints, example calls) goes to a sink, so it can
# neither corrupt nor forge the verdict the parent parses.
_result_stream = sys.stdout

class _Sink:
    def write(self, text):
        return len(text)

    def flush(self):
        pass

sys.stdout = _Sink()

def _emit(payload):
    _result_stream.write(spec["nonce"] + json.dumps(payload) + "\\n")
    _result_stream.flush()

def _canon(value):
    # Canonical form: tuples/lists compare equal; floats with tolerance.
    if isinstance(value, (list, tuple)):
        return [_canon(item) for item in value]
    return value

def _eq(a, b):
    if isinstance(a, float) or isinstance(b, float):
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
        return False
    ca, cb = _canon(a), _canon(b)
    if isinstance(ca, list) and isinstance(cb, list) and len(ca) == len(cb):
        return all(_eq(x, y) for x, y in zip(ca, cb))
    return ca == cb

def _call(fn, args, convention):
    # 'star'   -> fn(*args)   (multi-parameter families: gcd(a, b))
    # 'single' -> fn(args)    (single list-parameter families: sum_list(nums))
    if convention == "single":
        return fn(args)
    return fn(*args)

def _pick_convention(fn, tests, param_count=None, strict=False):
    # Deterministic self-calibration: the frozen generator stored the call
    # arguments family-dependently. Try both conventions on every test and
    # keep the one that passes more; 'star' wins ties.
    # strict=True is the frozen-reference probe: a reference that passes no
    # test under either convention means broken data and must surface as a
    # fatal, never as a guessed convention. strict=False (submission probe)
    # additionally falls back to a pure arity check against the submission's
    # parameter count so per-test errors are still reported instead of
    # giving up.
    best = ("star", -1)
    for convention in ("star", "single"):
        passed = 0
        for args, expected in tests:
            try:
                if _eq(_call(fn, args, convention), expected):
                    passed += 1
            except Exception:  # noqa: BLE001, S110 - probe, results reported below
                pass
        if passed > best[1]:
            best = (convention, passed)
    if best[1] > 0:
        return best[0]
    if strict:
        return None
    if param_count is not None:
        if all(len(args) == param_count for args, _expected in tests):
            return "star"
        if param_count == 1:
            return "single"
    return "star"

tests = spec["tests"]
function_name = spec["function_name"]
param_count = spec.get("param_count")

reference = None
if spec.get("reference"):
    ref_namespace = {"__name__": "reference_solution"}
    exec(compile(spec["reference"], "<reference>", "exec"), ref_namespace)
    reference = ref_namespace.get(function_name)

namespace = {"__name__": "sandboxed_solution"}
exec(compile(spec["solution"], "<solution>", "exec"), namespace)
function = namespace.get(function_name)

if not callable(function):
    _emit({"fatal": f"no callable '{function_name}' found in submission"})
    raise SystemExit(0)

convention = None
if callable(reference):
    convention = _pick_convention(reference, tests, strict=True)
    if convention is None:
        _emit({"fatal": "reference verification failed: the frozen reference "
                        "solution does not reproduce the stored expected outputs"})
        raise SystemExit(0)
else:
    convention = _pick_convention(function, tests, param_count)

if convention is None:
    _emit({"fatal": "could not establish a calling convention that satisfies any test"})
    raise SystemExit(0)

results = []
for args, expected in tests:
    try:
        value = _call(function, args, convention)
        results.append([_eq(value, expected), None])
    except BaseException as exc:  # noqa: BLE001 - the sandbox reports, never crashes
        results.append([False, f"{type(exc).__name__}: {exc}"])
_emit({"results": results, "convention": convention})
"""

_FUNCTION_NAME_RE: Final[re.Pattern[str]] = re.compile(r"def\s+([A-Za-z_]\w*)\s*\(")

_FENCE_RE: Final[re.Pattern[str]] = re.compile(r"```[a-zA-Z]*\s*\n(.*?)```", re.DOTALL)


@dataclass(frozen=True, slots=True)
class SandboxResult:
    """Outcome of sandboxed execution for one item.

    Attributes:
        score: Fraction of hidden tests passed, in ``[0, 1]``.
        passed: Whether *every* hidden test passed (drives accuracy).
        details: Diagnostics recorded in the result file.
    """

    score: float
    passed: bool
    details: dict[str, Any] = field(default_factory=dict)


def extract_code(response_text: str) -> str:
    """Return the Python source of a model response.

    Markdown fences are stripped first (models love `` ```python ``);
    when no fence exists the raw response is returned unchanged — the
    static scan/AST parse will reject it if it is not Python.
    """
    fenced = _FENCE_RE.findall(response_text)
    if fenced:
        return str(fenced[0]).strip()
    return response_text.strip()


def static_scan(code: str) -> str | None:
    """Analyze the submission's AST; return a rejection reason or ``None``.

    Args:
        code: Python source extracted from the model response.

    Returns:
        ``None`` when the submission is safe to run, otherwise a short
        human-readable reason (recorded in the result details).
    """
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return f"syntax error: {exc.msg} (line {exc.lineno})"

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root not in _ALLOWED_IMPORTS:
                    return f"import of '{alias.name}' is not allowed in the sandbox"
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root and root not in _ALLOWED_IMPORTS:
                return f"import of '{node.module}' is not allowed in the sandbox"
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if isinstance(name, str) and name in _DENIED_NAMES:
                return f"call to '{name}()' is not allowed in the sandbox"
        elif isinstance(node, ast.Attribute):
            if node.attr in {"format", "format_map", "attrgetter", "methodcaller"}:
                return f"access to reflection helper '{node.attr}' is not allowed in the sandbox"
            if node.attr.startswith("__") and node.attr not in _ALLOWED_DUNDERS:
                return f"access to attribute '{node.attr}' is not allowed in the sandbox"
        elif isinstance(node, ast.Name):
            if node.id in _DENIED_NAMES:
                return f"reference to helper '{node.id}' is not allowed in the sandbox"
            if node.id.startswith("__") and node.id not in _ALLOWED_DUNDERS:
                return f"reference to '{node.id}' is not allowed in the sandbox"
    return None


def _limit_resources() -> None:  # pragma: no cover - runs inside the child
    """Child-side resource ceilings (preexec_fn; POSIX only)."""
    if sys.platform != "win32":
        cpu_seconds = 5
        memory_bytes = 512 * 1024 * 1024
        file_bytes = 4 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))
        resource.setrlimit(resource.RLIMIT_FSIZE, (file_bytes, file_bytes))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        # macOS commonly refuses RLIMIT_AS and some kernels/containers refuse
        # low nproc ceilings; the CPU, file-size and wall-clock limits still
        # apply, so these two are best effort rather than a hard failure.
        with contextlib.suppress(ValueError, OSError):
            resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
        with contextlib.suppress(ValueError, OSError):
            resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
        signal.signal(signal.SIGINT, signal.SIG_IGN)


def _kill_process_group(process: subprocess.Popen[str]) -> None:
    """Kill the worker *and* anything it spawned.

    The worker runs in its own session (``start_new_session=True``), so its
    process-group id equals its pid. ``Popen.kill`` alone would only reach
    the direct child and leave grandchildren running past the timeout.
    """
    if sys.platform != "win32":
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError):
        process.kill()


def _parse_worker_output(stdout: str, nonce: str) -> dict[str, Any] | None:
    """Return the last nonce-tagged JSON payload written by the worker.

    Only lines that start with the per-run ``nonce`` are trusted; anything
    else on stdout is ignored. Returns ``None`` when no valid payload exists.
    """
    for line in reversed(stdout.splitlines()):
        if not line.startswith(nonce):
            continue
        try:
            payload = json.loads(line[len(nonce) :])
        except json.JSONDecodeError:
            return None
        return payload if isinstance(payload, dict) else None
    return None


def _param_count(code: str, function_name: str) -> int | None:
    """Return the positional parameter count of ``function_name`` in ``code``."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            return len(node.args.posonlyargs) + len(node.args.args)
    return None


def run_code_tests(
    code: str,
    tests: list[list[Any]],
    *,
    function_name: str,
    timeout_s: float = 5.0,
    reference_code: str = "",
) -> SandboxResult:
    """Execute ``code`` against hidden ``tests`` in a resource-limited subprocess.

    Args:
        code: Python source of the submitted function (already extracted).
        tests: ``[[args_list, expected], ...]`` from the frozen item metadata.
        function_name: Name of the function the submission must define.
        timeout_s: Wall-clock budget for the whole subprocess.
        reference_code: Optional frozen reference solution; when given, the
            worker first reproduces the stored expected outputs with it to
            pin down the item family's calling convention, then applies the
            same convention to the submission.

    Returns:
        A :class:`SandboxResult`; score is the fraction of passed tests and
        ``passed`` is true only when every test passed.
    """
    reason = static_scan(code)
    if reason is not None:
        return SandboxResult(0.0, False, {"sandbox": "rejected", "reason": reason})
    if not SANDBOX_SUPPORTED:
        return SandboxResult(
            0.0,
            False,
            {"sandbox": "unsupported", "reason": f"code execution requires POSIX (platform: {sys.platform})"},
        )

    nonce = f"@@persianeval-result-{secrets.token_hex(16)}@@"
    spec = json.dumps(
        {
            "tests": tests,
            "function_name": function_name,
            "solution": code,
            "reference": reference_code,
            "param_count": _param_count(code, function_name),
            "nonce": nonce,
        }
    )
    total = max(1, len(tests))
    try:
        with tempfile.TemporaryDirectory(prefix="persianeval-sandbox-") as tmp:
            worker_path = Path(tmp) / "worker.py"
            worker_path.write_text(_WORKER_TEMPLATE, encoding="utf-8", newline="\n")
            process = subprocess.Popen(
                [sys.executable, "-I", str(worker_path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=tmp,
                env={"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8"},
                start_new_session=True,
                preexec_fn=_limit_resources,
            )
            try:
                stdout, stderr = process.communicate(input=spec, timeout=timeout_s)
            except subprocess.TimeoutExpired:
                _kill_process_group(process)
                process.communicate()
                return SandboxResult(
                    0.0,
                    False,
                    {
                        "sandbox": "timeout",
                        "reason": f"execution exceeded {timeout_s:g}s",
                        "n_tests": len(tests),
                    },
                )
    except (OSError, subprocess.SubprocessError) as exc:
        # SubprocessError covers a failure inside preexec_fn (rlimit setup).
        return SandboxResult(0.0, False, {"sandbox": "error", "reason": f"subprocess failed: {exc}"})

    payload = _parse_worker_output(stdout, nonce)
    if payload is None:
        return SandboxResult(
            0.0,
            False,
            {
                "sandbox": "error",
                "reason": (stderr.strip().splitlines() or ["no parseable worker output"])[-1],
            },
        )
    if "fatal" in payload:
        return SandboxResult(
            0.0, False, {"sandbox": "error", "reason": payload["fatal"], "n_tests": len(tests)}
        )

    results: list[list[Any]] = payload.get("results", [])
    n_passed = sum(1 for ok, _error in results if ok)
    errors = [error for ok, error in results if not ok and error]
    passed_all = n_passed == len(tests) and len(results) == len(tests)
    details: dict[str, Any] = {
        "sandbox": "executed",
        "n_tests": len(tests),
        "n_passed": n_passed,
        "convention": payload.get("convention", ""),
        "return_code": process.returncode,
    }
    if errors:
        details["first_errors"] = errors[:3]
    return SandboxResult(n_passed / total, passed_all, details)


def frozen_code_tests(metadata: dict[str, Any]) -> tuple[str, list[Any]] | None:
    """Identify executable-test metadata without loading or running a submission."""
    signature = metadata.get("signature")
    tests = metadata.get("tests")
    if not isinstance(signature, str) or not isinstance(tests, list) or not tests:
        return None
    match = _FUNCTION_NAME_RE.search(signature)
    if match is None:
        return None
    return match.group(1), tests


def sandbox_score(
    metadata: dict[str, Any], response_text: str, *, expected: str = "", timeout_s: float = 5.0
) -> SandboxResult | None:
    """Score one response by resource-limited execution, when the item supports it.

    Args:
        metadata: Frozen item metadata; sandbox scoring requires
            ``signature`` and ``tests`` keys (the code task ships both).
        response_text: Raw model response.
        expected: Frozen reference solution (the code task stores it in
            ``Sample.expected``); used to calibrate the item family's
            calling convention before the submission is executed.
        timeout_s: Wall-clock budget per item.

    Returns:
        A :class:`SandboxResult`, or ``None`` when the item does not carry
        executable test data or the frozen reference cannot be verified
        (the caller falls back to the task's own scorer).
    """
    spec = frozen_code_tests(metadata)
    if spec is None:
        return None
    function_name, tests = spec
    normalized_tests = [
        [args if isinstance(args, list) else [args], expected_out] for args, expected_out in tests
    ]
    result = run_code_tests(
        extract_code(response_text),
        normalized_tests,
        function_name=function_name,
        timeout_s=timeout_s,
        reference_code=extract_code(expected) if expected else "",
    )
    if result.details.get("sandbox") == "error" and "reference verification" in str(
        result.details.get("reason", "")
    ):
        return None  # data problem, not a model fault - let the judge handle the item
    return result
