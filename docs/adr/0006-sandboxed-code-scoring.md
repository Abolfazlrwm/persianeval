# ADR 0006: Resource-limited code scoring — trusted local experiments only

- **Status:** Accepted (experimental, trusted-only) · **Date:** 2026-12-05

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

1. `persianeval run --sandboxed-code` is an experimental, trusted-local-use
   option for items that carry executable test data. It runs the submitted
   function in a resource-limited subprocess instead of the LLM judge.
   Items without `signature`+`tests` fall back to the task's own scorer.
   **This is not a security boundary: never use it with untrusted model
   output or on a machine that holds secrets or sensitive files.**
2. Defense in depth (`src/persianeval/harness/sandbox.py`):
   a. **Best-effort static AST scan** runs first — imports outside a small
      allowlist, dangerous builtins, dynamic reflection helpers and dunder
      attribute/name access are rejected. This reduces accidental escapes;
      it is not a complete Python security boundary.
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
5. The public weekly workflow does **not** pass `--sandboxed-code`. It keeps
   LLM-judge scoring for this task until a kernel-isolated executor is
   available. Local trusted experiments may opt in explicitly.

## Consequences

- Opt-in local code scores are reproducible and judge-independent, but are
  not comparable with the public weekly leaderboard's judge-based scores.
- Public leaderboard history remains judge-scored and comparable across weeks.
- **Critical limitation:** no kernel-level isolation (network namespace,
  seccomp, container) is provided. AST checks and process resource limits do
  not make arbitrary Python safe; reflection and interpreter behavior can
  bypass a blacklist. Never execute untrusted model output with this option.
  The public hosted workflow therefore keeps judge scoring until a real
  isolation boundary is implemented.
- The `expected` field now does double duty (reference answer for the judge,
  calibration reference for the sandbox) — both roles are read-only.

</div>
