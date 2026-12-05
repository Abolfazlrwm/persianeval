# ADR 0006: Sandboxed code scoring — executing submissions against frozen hidden tests

- **Status:** Accepted · **Date:** 2026-12-05

<div dir="ltr">

## Context

`code_with_persian_comments` was judge-only (ADR 0002): the judge analyzed the
submitted code against the item's stored test cases **without running it** — a
deliberate choice at the time, since untrusted model code ran nowhere. Two
failure modes follow: a judge can misread an algorithm (both false positives
and false negatives), and judge scores are only as good as the judge model
(which, until ADR 0005, was the model under evaluation itself).

The frozen items already carry everything needed for real execution:
`metadata["signature"]`, `metadata["tests"]` (`[[args, expected], ...]`,
computed by `scripts/generate_data/gen_code.py` from a reference solution)
and a reference solution in `Sample.expected`. No frozen file changes.

## Decision

1. `persianeval run --sandboxed-code` (opt-in) scores items that carry
   executable test data by **sandboxed execution** instead of the LLM judge.
   Items without `signature`+`tests` fall back to the task's own scorer, so
   the flag is safe to pass on any task.
2. Defense in depth (`src/persianeval/harness/sandbox.py`):
   a. **Static AST scan** runs first — imports outside a small allowlist,
      dangerous builtin calls (`open`, `eval`, `exec`, `compile`,
      `__import__`), and dunder attribute/name access are rejected without
      execution.
   b. The remaining submission runs in a **fresh subprocess** with a minimal
      environment, scratch cwd, `RLIMIT_CPU`/`RLIMIT_AS`/`RLIMIT_FSIZE`/
      `RLIMIT_NPROC`/`RLIMIT_CORE` ceilings and its own session (process
      group killed on wall-clock timeout).
   c. **Self-calibration**: the frozen reference solution (from
      `Sample.expected`) is executed first and must reproduce the stored
      expected outputs — this pins down the generator's per-family calling
      convention (`fn(*args)` for multi-parameter families, `fn(args)` for
      single-list-argument families) before the submission runs. A reference
      that verifies nothing aborts the item to the judge instead of scoring 0.
3. Scoring: item score = fraction of hidden tests passed; `passed` = *all*
   tests pass. Tuples/lists compare canonically; floats compare with
   `math.isclose` tolerance. The applied convention, per-test counts and the
   first errors are recorded in `details`.
4. Provenance: scored items record `scorer="sandbox"`; when *every* item of a
   run is sandbox-scored, `judge_model` is empty — no LLM judged anything.
5. The weekly workflow (ADR 0005's job) passes `--sandboxed-code` on every
   run from week 50, so the code column moves from judge opinion to measured
   execution. Pre-week-50 judge-scored history is kept as published.

## Consequences

- Code scores become reproducible and judge-independent; the judge's
  algorithm-reading bias is gone from this column.
- Sandboxed scores are not comparable with pre-week-50 judge scores; the
  score-history trend for `code_with_persian_comments` will show a step at
  the transition, same as the ADR 0005 judge transition.
- Honest limitation: no kernel-level isolation (network namespace, seccomp,
  container) is available on hosted runners. The layered mitigations above
  cover the realistic failure modes of *function-completion* submissions;
  the static scan runs first precisely so nothing with side-effect potential
  ever reaches `exec`. Revisit if the task ever grows beyond pure functions.
- The `expected` field now does double duty (reference answer for the judge,
  calibration reference for the sandbox) — both roles are read-only.

</div>
