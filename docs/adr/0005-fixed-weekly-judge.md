# ADR 0005: Fixed weekly judge — one judge for every judge-scored cell

- **Status:** Accepted · **Date:** 2026-12-05

<div dir="ltr">

## Context

Three tasks are scored by an LLM judge (`translation_fa_en`, `bias_detection`,
`code_with_persian_comments`). Through week 49 the judge was the model under
evaluation itself — ADR 0002 made this explicit, and every result file records
the judge actually used in `judge_model`. Self-judging has two known failure
modes: a model that answers badly may also grade its own answers leniently, and
cells are not comparable across models because every column uses a different
grader.

The harness has supported a separate judge since v0.6 (`--judge-model`,
provenance recorded per result). What was missing was pinning one judge for the
whole weekly matrix.

## Decision

1. The weekly workflow pins `JUDGE_MODEL: gemma2:2b` — the strongest
   Persian-capable model that fits the 2-core hosted-runner RAM budget — and
   passes `--judge-model` on every run.
2. Judge calls stay serial (concurrency 1, same as eval); Ollama swaps judge and
   eval weights from disk cache between turns, so no extra model RAM is needed.
3. The judge's own row (`gemma2:2b`) remains self-judged by definition
   (`judge == model`); the result file and the site footnote say so rather than
   hiding it.
4. Judge provenance is surfaced on the site: every `data.json` row carries a
   `judges` map (task → judge), model pages show the judge per task, and the
   index page renders a data-driven footnote (self-judge vs fixed judge).
5. Historical cells are not rewritten: week-49 and earlier cells keep the
   self-judged scores they were published with; the fixed judge applies from the
   next weekly run (week 50, seed 202650).

## Consequences

- Judge-scored cells become cross-model comparable: same grader for every
  column except gemma2:2b's own row.
- Judge-scored numbers are not comparable with pre-week-50 self-judged history;
  trend lines for those tasks will show a step at the transition.
- A stronger hosted-API judge (cross-provider, e.g. GLM-4-Plus) remains the
  endgame once repo secrets can carry a key — the harness already needs no
  changes for that.

</div>
