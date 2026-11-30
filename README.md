# PersianEval data archive

This branch is maintained automatically by the `Leaderboard` workflow
(`leaderboard.yml`): after every evaluation run it receives

- `history/<ISO-week>.json` — the leaderboard snapshot of that week
  (overall and per-task scores, ranks, protocol seed), and
- `results/<ISO-week>/*.json` — the raw per-item run results.

The public site renders the score-history chart from the `history/`
directory. Do not edit this branch by hand; the audit trail matters.
