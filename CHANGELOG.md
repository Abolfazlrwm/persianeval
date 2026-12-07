# Changelog

All notable changes to PersianEval are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.13.0] - 2026-12-07

### Fixed

- Leaderboard task and overall confidence intervals now estimate the proportion of
  passed items, the statistic displayed and ranked. Previously they estimated mean
  fractional scores. This corrects 24 of the 60 per-task intervals in the committed
  week-49 matrix without changing any point estimate, rank or archived verdict.
  Pages show both endpoints; model detail pages reuse the table interval.
- Result validation derives the allowed scorer from the frozen task and sample.
  Judge and execution verdicts remain structural checks, not independent verification.

### Added

- `persianeval compare A B --metric accuracy` compares pass rates on matched items.
  The default remains `mean-score`. The selected metric is identified in the output.

## [0.12.0] - 2026-12-06

### Added

- `persianeval doctor`: checks the Python version, verifies the installed
  corpus against `SHA256SUMS` and loads every task, reports which API key
  variables are set (never their values), plugin, sandbox and cache state;
  `--network` also probes the Ollama server. Exits 1 when a check fails.
- Shell completion (`persianeval --install-completion`).
- Leaderboard: a head-to-head panel comparing any two models per task, with
  a diverging delta bar and whether their 95% intervals separate.
- Model pages: the tasks furthest above and below the field average.

### Fixed

- Bilingual notes on the leaderboard pages are split into separate RTL and
  LTR paragraphs; English sentences were reordered by the bidi algorithm.

## [0.11.0] - 2026-12-06

### Added

- `persianeval scores [DIR]`: the leaderboard ranking (overall, stratified
  95% CI, task coverage) for any results directory, as an aligned table,
  Markdown, CSV or JSON; `--tasks` adds per-task columns.
- `persianeval report … --html FILE`: a self-contained, right-to-left HTML
  report (category accuracy, CI, expandable failures) that follows the
  reader's light/dark preference and loads nothing external.
- Reports count failures whose final line states the reference answer —
  likely output-format misses. On the published results: 21 of 100
  reasoning failures. Scoring is unchanged.
- `persianeval.evaluate()` / `aevaluate()`: one call from a task name and a
  provider name (or instance) to a `RunResult`.
- Release files carry signed build provenance
  (`gh attestation verify …`, see SECURITY.md).

### Changed

- CI builds the wheel and exercises it in a clean environment on every PR;
  the release workflow repeats the check before publishing.

## [0.10.0] - 2026-12-06

### Added

- Provider presets for OpenRouter, DeepSeek, Groq and Gemini (OpenAI-compatible
  endpoints), and `--provider compatible --base-url …` for any other
  OpenAI-compatible server.
- `--api-key-env` to read the API key from a different environment variable.
- Token usage per item (`input_tokens`, `output_tokens`) and per run
  (`metrics.input_tokens` / `metrics.output_tokens` when every item reported
  usage); shown in the run summary and checked by `validate-results`.
- A progress bar on stderr for interactive runs (`--no-progress` to disable)
  and `-v/--verbose` for request-level logging.

### Changed

- The judge shares the evaluated model's rate limiter when both use the same
  endpoint, so `--rpm` caps their combined traffic.
- httpx request logs are hidden unless `-v` is given.
- `rich` is now a declared dependency (it was already installed through typer).
- README rewritten: current leaderboard, provider and command reference,
  Python API example.

### Fixed

- vLLM runs were recorded (and cached) under provider `openai`; they are now
  recorded as `vllm`. Existing vLLM cache entries are not reused.
- The `requests` counter in provider stats was never incremented.

## [0.9.0] - 2026-12-06

Engineering-audit release: platform support, scoring integrity, harness
correctness and leaderboard polish. Every published leaderboard score is
unchanged — all 60 committed result files re-score identically under the
new code (now enforced by CI).

### Security

- Disable model-generated code execution in the public weekly leaderboard until a kernel-isolated runner exists. The optional local executor is now documented as trusted-only, not a security sandbox, and its AST filter rejects common dynamic-reflection helpers.
- Sandboxed execution trusts only result lines tagged with a per-run random
  nonce and discards submission stdout. Previously a module-level `print()`
  in a correct solution made it score 0, and a printed fake payload followed
  by `SystemExit` could forge an all-pass verdict.
- On timeout the executor kills the worker's whole process group, as
  documented; it previously killed only the direct child.
- Output file names are built with `model_slug`, so a model identifier can no
  longer inject a path separator (Windows `\\`) into the results path.
- `validate-results` checks every item against the frozen corpus (known id,
  unmodified reference answer) and re-scores exact/fuzzy items from the
  recorded response; hand-edited verdicts now fail CI.

### Added

- `persianeval run --task` is repeatable, accepts comma-separated names and
  `all`; tasks share one provider, results are written per task as soon as
  it finishes, a summary table follows, and the exit code is 1 if any task
  failed.
- `persianeval report <result.json> [--by KEY] [--failures N] [--json]`:
  per-category error analysis (weakest group first) with failure samples and
  a 95% bootstrap interval.
- LLM-judge verdicts are cached next to model responses, so a retried run no
  longer re-bills the judge for identical requests (`--no-cache` disables both).
- `RunResult.harness_version` records the persianeval version that produced
  a run (optional field; schema 1.0 stays compatible in both directions).
- Leaderboard: a task-coverage column, a warning marker and explanation for
  rows averaged over fewer tasks than others (`n_tasks`, `total_tasks`,
  `partial` in `data.json`).
- `--rpm` alias for `--max-requests-per-minute` (the README quickstart has
  always used it; it previously failed with "No such option").
- CI: Windows and macOS test jobs, a `pip-audit` dependency audit and
  validation of the committed results on every push.

### Changed

- Keep judge-based scoring for `code_with_persian_comments` in the public leaderboard; reserve the resource-limited subprocess option for trusted local experiments.
- **`ItemResult.latency_ms` now records the evaluated model's API latency.**
  It previously timed the scorer (≈0.1 ms for exact tasks). Files from earlier
  versions keep their values; the model pages show latency only for results
  that carry a `harness_version`.
- `JUDGE_SYSTEM_PROMPT` now holds the exact string the runner has always sent
  to judges (the exported constant was previously unused and different).
  Judge behavior is unchanged.
- Numeric CLI options are bounded (concurrency/limit/max-tokens/rpm ≥ 1,
  0 ≤ temperature ≤ 2, timeout ≥ 1 s).
- Provider HTTP handling is unified; `Retry-After` is honored (capped at
  60 s) and 408 / 529 ("overloaded") are retried.
- Line endings are normalized to LF via `.gitattributes`; the Docker dev
  stage installs the pinned `.[dev]` extra.

### Fixed

- **The package could not be imported on Windows** (`import resource` at
  module level in the sandbox), so every CLI command crashed there.
- `--concurrency 0` deadlocked forever.
- OpenAI-compatible `content: null` was scored as the literal answer
  `"None"`; content-part lists are joined.
- A non-JSON response body (gateway error page) raised a raw
  `JSONDecodeError` traceback; it is retried, then reported as `ProviderError`.
- A provider failure in `persianeval run` printed a traceback and discarded
  nothing useful; it now prints one error line and keeps finished tasks.
- Exact-match strip tokens were removed as substrings, so an answer such as
  «فیروز» would lose «روز»; they are now removed only as whole words or
  number suffixes.
- Permutation p-values dropped floating-point ties (biased low for judge
  scores) and turned an exactly-zero mean difference with ~1e-17 float noise
  into a random p-value instead of 1.0.
- Sandboxed scoring no longer blocks the event loop; specs travel on stdin
  (Linux caps a single argv entry at 128 KiB); a refused `RLIMIT_AS` (macOS)
  or other `preexec_fn` failure is a recorded error instead of a crash.
- Leaderboard CSV export emitted the literal text `\\ufeff` instead of a
  byte-order mark; missing cells now sort last; the week axis no longer clips
  its edge labels; `86.0 ± 3.9` no longer renders as `3.9 86.0±` in RTL;
  meta descriptions follow the task count instead of "11 frozen tasks".
- Leaderboard accessibility: keyboard-sortable headers with `aria-sort`, a
  table caption, scoped headers, visible focus rings, and tables that scroll
  inside their own region on narrow screens.
- Concurrent cache writers of the same key no longer share a temp file.
- Generated files (results, history snapshots, `data.json`, the site, review
  sheets) are written with LF on every OS; on Windows they were CRLF, so
  "byte-identical regeneration" did not hold across platforms.
- The development Docker stage no longer masks a failed dependency install
  behind `|| true`; CI now builds both the production and development stages.
- When trusted PyPI publishing is enabled, an OIDC/publish failure now fails
  the release instead of being silently marked successful.

## [0.8.0] - 2026-12-06

### Added

- **Twelfth task `persian_ner`**: 200 frozen, checksummed items — 20
  hand-written Persian sentences (literature, history, geography, media,
  sport; high-confidence textbook facts only) × 10 variants. Each item
  asks for the full list of named entities with their types (شخص / مکان /
  سازمان) in order of appearance, as a four-choice question. Distractors
  are five typed NER failures (wrong_type, swap, missing, extra
  over-extraction, boundary shift) chosen as cyclic 3-subsets so every
  class appears exactly 120 times and never repeats within one item.
  Answer letters الف/ب/ج/د are balanced 50/50/50/50 via per-seed position
  rotation. Exact scoring, no judge.
- **Thirteenth task `persian_dialects`**: 200 frozen, checksummed items —
  20 hand-written standard↔colloquial sentence pairs × 10 variants (five
  per direction). The model maps a sentence between common spoken
  colloquial Persian (محاورهٔ رایج) and standard written Persian (فارسی
  معیار); the gold of each direction is exactly the other side of the
  pair. Distractors are five typed register-mapping failures
  (register_leak, pronoun_swap, verb_morph, lexicon_swap, content_drop),
  directions balanced 100/100, letters balanced 50/50/50/50. Exact
  scoring, no judge.
- Both tasks enter the weekly workflow's task loop from week 50 and are
  registered in the leaderboard site's task labels (NER / محاوره و معیار).
  The corpus now totals 2,600 samples across 13 tasks; docs, roadmap,
  citation metadata and data-provenance notes are updated accordingly.

## [0.7.0] - 2026-12-05

### Added

- **Eleventh task `summarization_faithfulness`**: 200 frozen, checksummed
  items from 20 hand-written Persian passages × 10 variants — five typed
  unfaithful rewrites (entity swap, negation, numeric change, unsupported
  addition, exaggeration) × two balanced positions, so position bias is
  neutralized per passage. Exact A/B scoring, no judge, fully reproducible.
  The weekly workflow runs it on the seeded subsample from week 50; the
  corpus now totals 2,200 samples across 11 tasks.
- **Human-validation instrumentation** (ROADMAP item 3): `persianeval
  validation-sample` writes stratified, blind review material (maintainer
  CSV with provenance, RTL HTML sheet without model names or scores, JSONL
  log template, manifest); `persianeval validation-report` aggregates filled
  logs into per-task verdict counts with acceptance rates, pairwise Cohen's
  kappa, issue counts and the conflicting-item list for adjudication. The
  actual native-speaker round still needs humans, by definition.
- **Per-model trend lines on the leaderboard site** (ROADMAP item 1): the
  weekly archive snapshots now live in `history/` on main, so trend charts
  render from the repo alone; the index page gains a per-task
  small-multiples grid (one polyline per model, colors shared with the
  overall chart via `history_color_map`), and every model detail page gains
  its own filled overall-trend chart plus a dynamic task count (the template
  previously hard-coded "8 tasks"). The radar chart now draws axes only for
  tasks with recorded scores, so a newly shipped task cannot drag every
  polygon to the center before its first weekly run.
- **Sandboxed code scoring** (ADR
  [0006](docs/adr/0006-sandboxed-code-scoring.md)): `persianeval run
  --sandboxed-code` executes submitted code against the frozen hidden tests
  (`metadata["tests"]`) in an isolated subprocess — static AST allowlist
  scan first, then RLIMIT ceilings (CPU/memory/file-size/nproc), its own
  process group and a hard timeout. The frozen reference solution
  self-calibrates the generator's per-family calling convention before the
  submission runs, and a reference that verifies nothing falls back to the
  judge instead of scoring 0. Items record `scorer="sandbox"`; a fully
  sandbox-scored run records an empty `judge_model`. The weekly workflow
  passes `--sandboxed-code` from week 50, moving the code column from judge
  opinion to measured execution.
- **Fixed cross-model judge in the weekly workflow** (ADR
  [0005](docs/adr/0005-fixed-weekly-judge.md)): the weekly matrix pins
  `JUDGE_MODEL: gemma2:2b` and passes `--judge-model` on every run, so the
  three judge-scored tasks (`translation_fa_en`, `bias_detection`,
  `code_with_persian_comments`) stop relying on self-judging from week 50
  onward — everywhere except the judge's own row, which stays self-judged and
  says so. Judge provenance is surfaced on the site too: `data.json` rows now
  carry a `judges` map (task → judge), and the index page renders a
  data-driven footnote that states whether cells were self-judged or which
  fixed judge was used.

### Changed

- **Week-49 matrix completed in a single CI run** (workflow dispatch, 5
  Ollama models × 10 tasks × 20 items, seed 202649): the `persian_idioms`
  column is filled for every Ollama model — gemma2:2b 0.65, llama3.2:1b
  0.50, qwen2.5:0.5b 0.40, qwen2.5:1.5b 0.35, gemma3:1b 0.35 — the hardest
  task for small models against a 35–67 overall band. 34/45 re-run task
  files reproduced their committed score vectors exactly; the 11 others
  show ±1-item CPU-inference noise at temperature 0. GLM-4-Plus re-run on
  the weekly seed brings 9/10 of its tasks to seed 202649 (overall 83.5 →
  86.0) and, with idioms, Gemma 2 2B reclaims second place from
  Gemma 3 1B (67.5 vs 67.0). The GLM-4-Plus `code_with_persian_comments`
  cell remains from the earlier week-48 sample — upstream quota exhausted
  before the re-run could complete.

## [0.6.0] - 2026-12-03

### Added

- **Tenth task: `persian_idioms`.** 200 hand-curated four-choice MCQs over
  native اصطلاحات و ضرب‌المثل‌های فارسی across six categories (animals, body
  parts, character & behaviour, everyday situations, classic proverbs,
  emotions & relationships). Every distractor is a *plausible but wrong*
  reading — the literal meaning of the idiom itself or the meaning of a
  similar idiom — so surface pattern matching cannot solve the task.
  Exact scoring after Persian normalization; deterministic generator
  (`gen_idioms.py`) wired into `run_all.py` with a fixed-seed option shuffle
  that keeps answer letters near-uniform (49/44/51/56). SHA256SUMS extended;
  every other v1 file is byte-identical.
- **GLM-4-Plus completes the ten-task set** on the weekly protocol (seed
  202649, 20 items per task): the new `persian_idioms` column scores 0.80.
  Hosted-API siblings GLM-4.6 and GLM-4.5-Air stay off the board for now —
  the local evaluation gateway was found to drop the requested model name
  (all traffic was served by the default model), so those early runs were
  withdrawn rather than mislabeled; the gateway now forwards and logs the
  served model for every request. A live probe (2026-12-03) settled the
  question upstream-side too: the provider serves `glm-4-plus` for *every*
  request and silently ignores the requested model name, so those variants
  cannot be evaluated from this environment until a real model selector
  exists.
- **Docker + devcontainer.** Multi-stage `Dockerfile` (runtime image
  verifies all ten dataset checksums at build time and ships the
  `persianeval` CLI as entrypoint) and a Codespaces-ready
  `.devcontainer/devcontainer.json` — one click from fork to first run.
- **Community files.** `FUNDING.yml` and `ROADMAP.md` (shipped / next-up /
  non-goals, mirroring the README roadmap).
- **Docker instructions** in README (pull-free local reproduction without
  touching the host Python).

### Changed

- Task counts updated everywhere: README (10 tasks / 2,000 items), data
  provenance table, CITATION.cff, ADR 0003, package docstring, pyproject
  description, and the leaderboard template meta tags.
- The weekly Ollama workflow now evaluates all ten tasks (`persian_idioms`
  added to the task loop); the next scheduled run fills the idiom column for
  the four Ollama models.
- New invariant tests for `persian_idioms`: category coverage, four distinct
  options, expected-letter/answer-text alignment, and a ≤35% cap on any one
  answer letter (no majority-bias shortcut).

## [0.5.0] - 2026-12-01

### Added

- **Ninth task: `sentiment_analysis`.** Three-class classification
  (مثبت / منفی / خنثی) over 200 hand-written, natural Persian sentences
  from nine everyday domains (restaurants, shopping, apps, travel,
  entertainment, transport, banking, support, general). 77 / 75 / 48
  class balance; the neutral class contains only factual,
  evaluation-free statements, so surface keyword matching is not enough.
  Exact scoring after Persian normalization; deterministic generator
  wired into `run_all.py`; checksums extended, every other v1 file
  byte-identical.
- **Gemma 3 1B joins the weekly Ollama matrix** — sub-2B (815 MB q4),
  fits the documented runner budget, and immediately proves the point:
  it beats Gemma 2 2B (70.6 vs 70.0) at half the parameters.
- **"How to cite" on the leaderboard site**: BibTeX + APA blocks next to
  `CITATION.cff`, plus a one-click **CSV export** of the board and
  schema.org `Dataset` JSON-LD metadata for researcher indexing.

### Changed

- Week-49 full matrix published: 6 models × 9 tasks (seed 202649).
  Sentiment gradient mirrors overall ability: 95 → 75 → 70 → 55 → 45 →
  45 (glm-4-plus → llama3.2:1b / qwen2.5:0.5b).
- Pipeline robustness: a result file corrupted to invalid UTF-8 (a lone
  `0xb1` byte in the 2026-11-30 publish artifacts) is now skipped with a
  loud warning instead of killing the leaderboard publish; the validator
  reports it as a normal error. Two regression tests added.

## [0.4.0] - 2026-12-01

### Added

- **Statistical rigor on every published score.** New
  `persianeval.harness.bootstrap` module (pure `random.Random`, no NumPy):
  percentile-bootstrap confidence intervals for single runs, stratified
  intervals for the overall score (items resampled *within* each task, so
  the mean of per-task means is what varies), and two-sided paired
  sign-flip permutation tests. Every interval is seeded from a `crc32` of
  the model/task label — regenerating the site reproduces the published
  intervals byte-for-byte. The leaderboard table and `data.json` now carry
  `overall_ci`/`overall_pm` and per-task `task_cis`; task cells show the
  ± half-width.
- **`persianeval compare MODEL_A MODEL_B`.** Head-to-head CLI: items
  paired by id across shared tasks, per-task and overall deltas with 95%
  bootstrap CIs of the difference and permutation p-values with the
  conventional `*`/`**`/`***` markers. On the current board it confirms
  GLM-4-Plus > qwen2.5:1.5b-instruct overall (+11.9, CI [+6.1, +17.8],
  p = 0.001) while honestly showing qwen wins code (+14) and translation
  (+34.5).
- **Weekly score history.** `persianeval history` writes a
  seed-keyed leaderboard snapshot (`history/2026-W48.json`, byte-stable:
  `captured_at` comes from run timestamps, not wall clock). The weekly
  workflow now archives every run — snapshot plus raw per-item results —
  to a dedicated `data` branch (`scripts/archive_weekly_data.sh`; main is
  push-protected) and renders the accumulated snapshots as a pure-SVG
  score-history line chart next to the radar. Week 48 is the first
  recorded week.
- **Model detail pages.** The site writes `models/<slug>.html` for every
  model: per-task scores with full CIs, item counts, cache hits, mean
  latency, scorer type, the actual judge model, run configuration
  (provider, seed, temperature, token budget, concurrency, timestamps),
  and a radar against the closest rival. The board's model names link to
  their pages.

### Changed

- The weekly publish job merges freshly produced artifacts through a
  separate `results-fresh/` directory so the archive step never re-files
  an older week's data under the current week; snapshots are keyed by
  their protocol seed (ADR 0003), never by wall-clock date.

## [0.3.0] - 2026-11-29

### Added

- **Five-model leaderboard.** The weekly matrix was rebuilt around sub-2B models
  (qwen2.5:0.5b/1.5b-instruct, llama3.2:1b, gemma2:2b) that genuinely fit the GitHub
  CPU runner budget; the first complete run published a real five-model board
  (GLM-4-Plus 82.5, qwen2.5:1.5b 71.2, gemma2:2b 65.0, qwen2.5:0.5b 45.0,
  llama3.2:1b 26.2 — seed 202648). The 7-9B matrix never finished a weekly run;
  the postmortems are documented in the workflow file.
- **`--judge-model` flag and judge provenance.** `persianeval run` can score judge
  tasks with a separate model (same provider class), and every result file records
  the judge actually used in a new `judge_model` field — empty for exact/fuzzy
  scoring, so a result states plainly whether an LLM was involved in its scoring.
- **Leaderboard page 2.0.** Per-task score bars in every table cell, medal badges
  for the top three, a "Submit your model" CTA, raw-results link, model×task
  counters, OpenGraph/Twitter cards for shareable links, an inline SVG favicon,
  and a footer naming the sampling protocol. Eight new generator tests.

### Fixed

- **Task-cell rendering bug (long-standing).** Table columns looked per-task scores
  up by short labels (`"reading"`, `"culture"`) instead of `AbstractTask.name`, so
  six of eight columns rendered dashes while the radar chart showed correct values.
  `TASK_LABELS` now carries the task name as its key and a regression test fails if
  the table and the radar ever disagree again.

### Changed

- README shows the corpus up front (one verbatim excerpt per task, both language
  sections) and carries an honest, dated roadmap: score history via weekly archives,
  an independent judge in the weekly workflow, sandboxed code scoring, a human
  validation round, more tasks, and the v1.0 full-corpus rescore.

## [0.2.1] - 2026-11-25

### Added

- `persianeval validate-results`: offline structural checks for submitted
  run-result JSON files — schema conformance and version, registered task
  names, `n_items` vs listed items, duplicate ids, scores within [0, 1],
  `accuracy`/`mean_score` recomputed from the per-item data (4-decimal
  rounding tolerance), ISO-8601 timestamps and their ordering, empty
  model/provider. Errors fail CI; warnings (nonzero temperature, cache
  hits, subset runs, empty org/license metadata) never do. 33 new tests,
  including one that validates every committed result file on each CI run.
- Results-PR gate: PRs touching `results/` run the validator through a
  dedicated workflow that also rejects committed parquet files.
- `docs/submissions.md`: both entry paths to the leaderboard — the weekly
  model-matrix edit and validated results PRs — documented in English and
  Persian, with the ADR 0003 protocol spelled out.
- Dependabot (pip + GitHub Actions, weekly, dev deps grouped) and
  pre-commit hooks mirroring the ruff gates.
- Coverage uploads to Codecov from the Python 3.13 job; badge in README.

### Changed

- The week-48 leaderboard run is now complete: `code_with_persian_comments`
  landed at accuracy 80 (20 items, seed 202648) and GLM-4-Plus's overall
  moved 82.9 -> 82.5 across all eight tasks. The 0.2.0 note about that
  task staying pending no longer applies.
- README and CONTRIBUTING route leaderboard-model submissions through
  `docs/submissions.md`.

## [0.2.0] - 2026-11-25

### Added

- `zai` provider: evaluate GLM models through Z.ai's OpenAI-compatible Chat
  Completions endpoint (`ZAI_API_KEY` / `ZAI_BASE_URL`, plus the usual
  `--base-url` override). It inherits the OpenAI request/response handling
  and the shared rate-limiter/retry plumbing, and is tested offline like the
  other providers.
- First published leaderboard run: GLM-4-Plus (Z.ai hosted API) over the
  weekly seeded subsample (20 items per task, seed 202648, ISO week 48).
  Seven of the eight tasks completed; `code_with_persian_comments` was cut
  short by the API's rate limit and stays pending, so its table cell shows
  a dash until a re-run lands.

### Changed

- Result JSONs from published runs are now committed under `results/` as the
  audit trail behind `leaderboard/data.json` (parquet files and caches stay
  git-ignored). The `site_only=true` dispatch of the leaderboard workflow
  builds the published page from these committed files.
- README leaderboard status section now describes the actual run instead of
  the empty-pipeline state.

## [0.1.2] - 2026-11-23

### Fixed

- `CITATION.cff` was still pinned to 0.1.0 with the original release date;
  the v0.1.1 fix (7ceae52) only touched the bibtex block in the README.
  Version and `date-released` now follow the tag.
- `docs/methodology.md` said the weekly action evaluates a 50-item subsample
  and that the full corpus is 980 samples. Both numbers predate the 2026-11-17
  amendment of ADR 0003 (subsample is 20 items) and the v1 corpus (1,600
  samples); corrected in both the English and Persian sections.
- Persian README typo: «خط لولهبورد» → «خط لیدربورد».

## [0.1.1] - 2026-11-15

### Fixed

- `cultural_knowledge-0014`: the prompt spelled زیگورات with the Arabic yeh
  (ي); it now uses the Persian ی consistently with the rest of the corpus.
  SHA-256 checksums regenerated.

### Changed

- Release workflow: the PyPI publish step is `continue-on-error` until the
  "trusted publisher" is registered on PyPI, keeping release runs green.

## [0.1.0] - 2026-11-12

Initial public release.

### Added

- **8 evaluation tasks** with frozen, checksummed datasets (1,600 samples total):
  `reasoning` (200), `spelling` (200), `cultural_knowledge` (200),
  `translation_fa_en` (200), `rag_faithfulness` (200), `bias_detection` (200),
  `code_with_persian_comments` (200), `reading_comprehension` (200).
- **Async harness** (`persianeval.harness`): concurrency with per-provider rate
  limiting, exponential-backoff retries, response caching keyed by
  `provider+model+task+seed+prompt`, JSON + Parquet output with an explicit
  pydantic schema.
- **Providers**: OpenAI, Anthropic, Ollama, vLLM (OpenAI-compatible) plus
  offline `dummy`/`scripted` providers for pipeline validation.
- **Scoring**: Persian-aware normalization (homoglyphs, digits, ZWNJ, diacritics),
  exact / fuzzy / LLM-as-judge scorers with public judge prompts.
- **CLI** (`persianeval`): `tasks`, `run`, `leaderboard` commands with budget
  controls (`--max-tokens`, `--max-requests-per-minute`, `--max-requests`).
- **Static leaderboard site**: dependency-free sortable table, pure-SVG radar
  chart, `data.json` artifact, empty-state page, generated via Jinja2.
- **CI**: ruff + `mypy --strict` + pytest (coverage ≥ 80%) on Python 3.11–3.13,
  dataset checksum verification; weekly leaderboard workflow with seeded 50-item
  subsamples (ADR 0003); release workflow with PyPI trusted publishing.
- **Docs**: bilingual README/methodology/CONTRIBUTING, task-authoring guide,
  three ADRs, CITATION.cff, Code of Conduct.

[Unreleased]: https://github.com/Abolfazlrwm/persianeval/compare/v0.13.0...HEAD
[0.13.0]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.13.0
[0.12.0]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.12.0
[0.11.0]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.11.0
[0.10.0]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.10.0
[0.9.0]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.9.0
[0.8.0]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.8.0
[0.7.0]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.7.0
[0.6.0]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.6.0
[0.5.0]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.5.0
[0.4.0]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.4.0
[0.3.0]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.3.0
[0.2.1]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.2.1
[0.2.0]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.2.0
[0.1.2]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.1.2
[0.1.1]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.1.1
[0.1.0]: https://github.com/Abolfazlrwm/persianeval/releases/tag/v0.1.0
