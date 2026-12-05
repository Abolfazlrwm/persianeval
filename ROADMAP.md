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
- **Unreleased (post-0.6)** — fixed cross-model judge pinned in the weekly
  workflow (`--judge-model gemma2:2b`,
  [ADR 0005](docs/adr/0005-fixed-weekly-judge.md)): judge-scored cells stop
  being self-judged everywhere except the judge's own row, and judge
  provenance is surfaced per row in `data.json` and as a data-driven footnote
  on the site.

## Next up (in order of intent)

1. **Score history in-repo.** Weekly snapshots already accumulate on the
   `data` branch via `scripts/archive_weekly_data.sh`; next step is surfacing
   per-model trend lines directly from that archive instead of single points.
2. **Sandboxed code scoring.** `code_with_persian_comments` moves from
   judge-only to executing the submitted code against the task's hidden tests
   in an isolated subprocess with resource limits.
3. **A human validation round.** Native-speaker review of a stratified sample
   per task, published as an ambiguity/quality report with a per-item
   accept/reject log.
4. **More tasks.** Persian NER, summarization faithfulness, dialectal
   variation — each through the [`docs/adding_a_task.md`](docs/adding_a_task.md)
   pipeline with provenance and checksums. Proposals welcome via the
   [task-proposal issue template](https://github.com/Abolfazlrwm/persianeval/issues/new?template=task_proposal.yml).
5. **Full-corpus API models.** Expand the hosted-API lane beyond GLM: run the
   full 200-item × all-tasks protocol for one or two open-weights models per
   release, so the board mixes small local models with frontier ones.
6. **v1.0.** Every leaderboard entry re-scored on the full 2,000-item corpus,
   plus a frozen v1 evaluation report per model.

## Non-goals

- No scraped or copyrighted corpora — every dataset stays expert-curated or
  correctly licensed.
- No leaderboard chasing of closed-only submissions: every published number
  must be reproducible from a public model, a public config and public data.
- No silent dataset edits: frozen v1 files never change; new data ships as v2
  or as a new task.
