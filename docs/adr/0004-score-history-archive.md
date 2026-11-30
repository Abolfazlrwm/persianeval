# ADR 0004: Score history and the weekly data archive

- **Status:** Accepted · **Date:** 2026-12-01

<div dir="ltr">

## Context

Until v0.3.0 the weekly leaderboard was a snapshot with no memory: fresh
results existed only as run artifacts, the site was rebuilt from whatever
was committed on `main` at publish time, and nothing recorded what the
board looked like in previous weeks. A benchmark that advertises weekly
refreshes needs a visible, auditable trend — the roadmap promised "score
history via weekly archives".

Two constraints shape the solution:

- `main` is push-protected (required status checks, no force pushes), so a
  workflow cannot append data commits directly to `main`.
- The weekly seed equals the ISO week (ADR 0003), which makes the seed —
  not wall-clock time — the natural key for a week's snapshot.

## Decision

- **Archive branch.** After every evaluation run, the publish job pushes a
  commit to a dedicated **`data` branch** (`scripts/archive_weekly_data.sh`):
  `history/<ISO-week>.json` leaderboard snapshots and `results/<ISO-week>/`
  raw per-item result files. The branch is append-mostly and workflow-owned;
  a human-written README on the branch warns against hand edits.
- **Deterministic snapshots.** `persianeval history` derives the snapshot's
  week label from the results' protocol seed (`202648` → `2026-W48`), and
  `captured_at` comes from the newest run timestamp — regenerating a
  snapshot from the same results is byte-identical, so re-publishing never
  creates no-op archive commits and a `site_only` run cannot misfile old
  data under the current week.
- **Fresh/committed separation.** Run artifacts are downloaded into
  `results-fresh/` and merged into `results/`; the archive step copies only
  the fresh files, keyed by the snapshot's week.
- **Rendering.** The site generator loads the archive's `history/` directory
  (merged into the job before rendering) and draws a pure-SVG line chart of
  overall scores per model per week next to the radar; when the current week
  is not archived yet it appends a live snapshot, so the chart is never
  missing the newest data.

## Consequences

- The board's drift is visible and auditable week over week; every point on
  the history chart links back to raw per-item files on the `data` branch.
- The `data` branch grows linearly with weeks (~40 result files + one
  snapshot per week) — acceptable for years; a squash/cutoff policy can be
  decided later without changing the site contract.
- Pushes to `main` are untouched: branch protection stays intact, and
  archive failures do not fail the Pages deployment (the archive step runs
  after deploy).

</div>
