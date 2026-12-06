"""Environment and data-integrity checks behind ``persianeval doctor``.

Every check is local and read-only unless ``network=True`` (which only sends
one GET to the configured Ollama server). API keys are reported as set or
unset; their values are never read beyond a presence test, let alone printed.
"""

from __future__ import annotations

import hashlib
import os
import platform
import sys
from dataclasses import asdict, dataclass
from importlib import metadata
from pathlib import Path
from typing import Final, Literal

import httpx

from persianeval.harness.providers import OPENAI_COMPATIBLE_PRESETS
from persianeval.harness.results import harness_version
from persianeval.harness.sandbox import SANDBOX_SUPPORTED
from persianeval.tasks import ENTRY_POINT_GROUP, SampleValidationError, all_task_classes, builtin_task_classes
from persianeval.tasks.base import DATA_ROOT

Status = Literal["ok", "warn", "fail"]

#: Key variables of the built-in providers, in help-text order.
_KEY_VARIABLES: Final[tuple[tuple[str, str], ...]] = (
    ("openai", "OPENAI_API_KEY"),
    ("anthropic", "ANTHROPIC_API_KEY"),
    *((name, preset.api_key_env) for name, preset in OPENAI_COMPATIBLE_PRESETS.items()),
    ("zai", "ZAI_API_KEY"),
)


@dataclass(frozen=True, slots=True)
class Check:
    """One diagnostic line: a short name, a status and a human-readable detail."""

    name: str
    status: Status
    detail: str


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def check_runtime() -> list[Check]:
    """Python, platform and package versions."""
    supported = sys.version_info >= (3, 11)
    return [
        Check("persianeval", "ok", harness_version()),
        Check(
            "python",
            "ok" if supported else "fail",
            f"{platform.python_version()} ({platform.python_implementation()})"
            + ("" if supported else " - PersianEval requires Python 3.11+"),
        ),
        Check("platform", "ok", f"{platform.system()} {platform.release()} ({platform.machine()})"),
    ]


def check_datasets(data_root: Path = DATA_ROOT) -> list[Check]:
    """Verify every frozen data file against ``SHA256SUMS`` and load each task.

    A mismatch means the local corpus differs from the published one, so
    scores computed here are not comparable with the leaderboard.
    """
    sums_path = data_root / "SHA256SUMS"
    if not sums_path.is_file():
        return [Check("datasets", "fail", f"checksum manifest missing: {sums_path}")]
    expected: dict[str, str] = {}
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            digest, name = line.split(maxsplit=1)
            expected[name.strip()] = digest
    mismatched = [
        name
        for name, digest in expected.items()
        if not (data_root / name).is_file() or _sha256(data_root / name) != digest
    ]
    checks = [
        Check(
            "dataset checksums",
            "fail" if mismatched else "ok",
            f"{len(expected) - len(mismatched)}/{len(expected)} files match SHA256SUMS"
            + (f"; differing: {', '.join(sorted(mismatched))}" if mismatched else ""),
        )
    ]
    total = 0
    broken: list[str] = []
    for task_class in builtin_task_classes():
        task = task_class()
        try:
            total += len(task.load_samples())
        except (OSError, SampleValidationError) as exc:
            broken.append(f"{task.name} ({type(exc).__name__})")
    checks.append(
        Check(
            "tasks",
            "fail" if broken else "ok",
            f"{len(builtin_task_classes())} built-in tasks, {total:,} items load"
            + (f"; failing: {', '.join(broken)}" if broken else ""),
        )
    )
    return checks


def check_plugins() -> list[Check]:
    """Third-party tasks registered through the entry-point group."""
    entry_points = list(metadata.entry_points(group=ENTRY_POINT_GROUP))
    if not entry_points:
        return [Check("plugins", "ok", "no third-party tasks installed")]
    loaded = set(all_task_classes()) - {cls.name for cls in builtin_task_classes()}
    failed = [ep.name for ep in entry_points if ep.name not in loaded]
    return [
        Check(
            "plugins",
            "warn" if failed else "ok",
            f"{len(loaded)} plugin task(s) loaded" + (f"; skipped: {', '.join(failed)}" if failed else ""),
        )
    ]


def check_providers() -> list[Check]:
    """Which API key variables are set (values are never shown)."""
    configured = [f"{name} ({var})" for name, var in _KEY_VARIABLES if os.environ.get(var)]
    missing = [var for _name, var in _KEY_VARIABLES if not os.environ.get(var)]
    if configured:
        return [Check("api keys", "ok", f"set: {', '.join(configured)}")]
    return [
        Check(
            "api keys",
            "warn",
            "none set; hosted providers need one of "
            + ", ".join(missing)
            + " (ollama, vllm and dummy need none)",
        )
    ]


def check_ollama(base_url: str | None = None, *, timeout_s: float = 3.0) -> Check:
    """Reachability of the Ollama server and the number of pulled models."""
    url = (base_url or os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")).rstrip("/")
    try:
        response = httpx.get(f"{url}/api/tags", timeout=timeout_s)
        response.raise_for_status()
        models = response.json().get("models", [])
    except (httpx.HTTPError, ValueError) as exc:
        return Check("ollama", "warn", f"not reachable at {url} ({type(exc).__name__})")
    return Check("ollama", "ok", f"reachable at {url}, {len(models)} model(s) pulled")


def check_sandbox() -> Check:
    """Availability of the optional code-execution scorer."""
    if SANDBOX_SUPPORTED:
        return Check("sandboxed code", "ok", "available (POSIX); trusted output only, not a security sandbox")
    return Check("sandboxed code", "ok", "unavailable on this platform (POSIX only); judge scoring is used")


def check_cache(cache_dir: Path) -> Check:
    """Size of the response/verdict cache."""
    if not cache_dir.is_dir():
        return Check("cache", "ok", f"{cache_dir} (empty)")
    files = [path for path in cache_dir.rglob("*.json") if path.is_file()]
    size = sum(path.stat().st_size for path in files)
    return Check("cache", "ok", f"{cache_dir}: {len(files):,} entries, {size / 1_048_576:.1f} MiB")


def run_checks(*, cache_dir: Path, network: bool = False) -> list[Check]:
    """Run every check in display order."""
    checks = [*check_runtime(), *check_datasets(), *check_plugins(), *check_providers()]
    if network:
        checks.append(check_ollama())
    checks += [check_sandbox(), check_cache(cache_dir)]
    return checks


def as_dicts(checks: list[Check]) -> list[dict[str, str]]:
    """JSON-friendly form of :func:`run_checks` output."""
    return [asdict(check) for check in checks]
