# PersianEval Roadmap

Kept honest in the open — no fake dates, just order of intent. Anything shipped
lands in [CHANGELOG.md](CHANGELOG.md); anything re-prioritized is edited here
with a note, never silently.

## Shipped

- **v0.1–v0.3** — nine frozen, checksummed tasks; async provider-agnostic
  harness (OpenAI / Anthropic / Z.ai / Ollama / vLLM); exact, fuzzy and
  LLM-as-judge scoring; weekly leaderboard on GitHub Pages; seeded 20-item
  weekly subsample protocol ([ADR 0003](docs/adr/0003-leaderboard-freshness.md)).
- **v0.4–v0.5** — week-49 matrix published for 6 models × 9 tasks; Gemma 3 1B
  added (and beating Gemma 2 2B); corrupted-artifact resilience; citation
  blocks + CSV export + JSON-LD on the leaderboard site.
- **v0.6** — tenth task `persian_idioms` (figurative meaning of native
  اصطلاحات و ضرب‌المثل‌ها with literal readings as distractors); GLM-4-Plus
  completes the ten-task set on the weekly protocol; GLM-4.6 / GLM-4.5-Air
  kept off the board after a verified probe showed the provider serves
  `glm-4-plus` regardless of the requested model name (honest attribution
  over a fuller-looking table); Dockerfile + devcontainer for one-click
  reproduction; week-49 matrix finished in one CI run — 6 models × 10
  tasks, and with the idioms column Gemma 2 2B reclaims second place from
  Gemma 3 1B (67.5 vs 67.0).
- **Shipped in v0.7** — fixed cross-model judge pinned in the weekly
  workflow (`--judge-model gemma2:2b`,
  [ADR 0005](docs/adr/0005-fixed-weekly-judge.md)): judge-scored cells stop
  being self-judged everywhere except the judge's own row, and judge
  provenance is surfaced per row in `data.json` and as a data-driven footnote
  on the site.
- **v0.7** — per-model trend lines: weekly archive snapshots live in
  `history/` on main, the index page renders a per-task small-multiples
  grid and every model page its own filled overall trend; sandboxed code
  scoring ([ADR 0006](docs/adr/0006-sandboxed-code-scoring.md)) executes
  submissions against the frozen hidden tests in a resource-limited
  subprocess with reference-verified convention calibration
  (`--sandboxed-code`, weekly workflow adopts it from week 50); the
  human-validation round ships as instrumentation (`persianeval
  validation-sample` / `validation-report`: stratified blind review
  sheets, verdict aggregation, Cohen's kappa, conflict list); eleventh
  task `summarization_faithfulness` (200 items, 20 hand-written passages
  × five typed unfaithful rewrites × balanced A/B positions, exact
  judge-free scoring).
- **v0.8** — twelfth and thirteenth tasks, both judge-free typed MCQs:
  `persian_ner` (identify every named entity with its type — person /
  location / organization — in order of appearance; distractors are five
  typed NER failures: wrong type, label swap, missing entity,
  over-extraction, boundary shift) and `persian_dialects` (map between
  common spoken colloquial and standard written Persian, both directions;
  distractors are five typed register-mapping failures). Each task: 20
  hand-written seeds × 10 variants = 200 items, letters الف/ب/ج/د balanced
  50/50/50/50, every corruption class exactly 120 times; both enter the
  weekly protocol from week 50. The corpus now totals 2,600 samples.

## Next up (in order of intent)

1. **A human validation round (needs humans).** The instrumentation is
   built (see v0.7); what remains is native-speaker annotators actually
   running the round and the published per-item accept/reject quality
   report.
2. **More tasks.** Ship more through the
   [`docs/adding_a_task.md`](docs/adding_a_task.md)
   pipeline with provenance and checksums (`summarization_faithfulness` in v0.7;
   `persian_ner` and `persian_dialects` in v0.8). Proposals welcome via the
   [task-proposal issue template](https://github.com/Abolfazlrwm/persianeval/issues/new?template=task_proposal.yml).
3. **Full-corpus API models.** Expand the hosted-API lane beyond GLM: run the
   full 200-item × all-tasks protocol for one or two open-weights models per
   release, so the board mixes small local models with frontier ones.
4. **v1.0.** Every leaderboard entry re-scored on the full 2,600-item corpus,
   plus a frozen v1 evaluation report per model.

## Non-goals

- No scraped or copyrighted corpora — every dataset stays expert-curated or
  correctly licensed.
- No leaderboard chasing of closed-only submissions: every published number
  must be reproducible from a public model, a public config and public data.
- No silent dataset edits: frozen v1 files never change; new data ships as v2
  or as a new task.
