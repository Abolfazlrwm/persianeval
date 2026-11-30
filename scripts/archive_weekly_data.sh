#!/usr/bin/env bash
# Archive the weekly leaderboard data onto the `data` branch.
#
# The weekly results and the history snapshot live only as run artifacts
# otherwise; main is push-protected, so the archive accumulates on the
# `data` branch, which the site generator reads back on every publish to
# render the score-history chart. Safe to re-run: identical data produces
# no commit at all.
#
# Required env:
#   GITHUB_TOKEN        the workflow's token (contents: write)
#   GITHUB_REPOSITORY   owner/name
#   FRESH_DIR           optional directory of freshly produced result JSONs
#                       (run artifacts); when empty, only the history
#                       snapshot is archived — `site_only` publishes fall
#                       back to committed results, which are already stored
#                       under their own week.
# Expected working directory: the checked-out main worktree containing
# `results/*.json` and `history/` (snapshot written by
# `persianeval history`).
set -euo pipefail

REPO_URL="https://x-access-token:${GITHUB_TOKEN}@github.com/${GITHUB_REPOSITORY}.git"
WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT

echo "archiving weekly data to the data branch"

if git ls-remote --exit-code --heads origin data >/dev/null 2>&1; then
  git clone --depth 1 --branch data "$REPO_URL" "$WORK_DIR/repo"
else
  echo "data branch does not exist yet — creating it (orphan)"
  git clone --depth 1 "$REPO_URL" "$WORK_DIR/repo"
  git -C "$WORK_DIR/repo" checkout --orphan data
  git -C "$WORK_DIR/repo" rm -rf . >/dev/null 2>&1 || true
fi

mkdir -p "$WORK_DIR/repo/history"

if [ -d history ] && compgen -G "history/*.json" >/dev/null; then
  cp history/*.json "$WORK_DIR/repo/history/"
fi

# The week label comes from the snapshot's own protocol seed, never from
# wall-clock time — a site_only re-publish of week-48 data must not file
# it under the current week. `persianeval history` just wrote the newest
# snapshot, so the last-modified file is the live week.
WEEK="$(basename "$(ls -t history/*.json | head -1)" .json)"
echo "snapshot week: $WEEK"

if [ -n "${FRESH_DIR:-}" ] && compgen -G "${FRESH_DIR}/*.json" >/dev/null; then
  mkdir -p "$WORK_DIR/repo/results/$WEEK"
  cp "$FRESH_DIR"/*.json "$WORK_DIR/repo/results/$WEEK/"
  echo "archived $(ls "$FRESH_DIR"/*.json | wc -l) fresh result file(s) under results/$WEEK"
fi

if [ ! -f "$WORK_DIR/repo/README.md" ]; then
  cat > "$WORK_DIR/repo/README.md" <<'EOF'
# PersianEval data archive

This branch is maintained automatically by the `Leaderboard` workflow
(`leaderboard.yml`): after every evaluation run it receives

- `history/<ISO-week>.json` — the leaderboard snapshot of that week
  (overall and per-task scores, ranks, protocol seed), and
- `results/<ISO-week>/*.json` — the raw per-item run results.

The public site renders the score-history chart from the `history/`
directory. Do not edit this branch by hand; the audit trail matters.
EOF
fi

git -C "$WORK_DIR/repo" add -A
if git -C "$WORK_DIR/repo" diff --cached --quiet; then
  echo "no changes since the last archive — nothing to commit"
  exit 0
fi

git -C "$WORK_DIR/repo" -c user.name="persianeval-archive" \
  -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit -m "archive: weekly leaderboard data (${WEEK})"
git -C "$WORK_DIR/repo" push origin data
echo "data branch updated"
