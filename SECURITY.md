# Security Policy

## Supported Versions

PersianEval is currently at **0.8.x**. Security fixes are made against
the current release line; older release lines are unsupported.

| Version | Supported |
| ------- | --------- |
| 0.8.x   | yes |
| 0.7.x and earlier | no (upgrade to 0.8.x) |

## Reporting a vulnerability

Please do **not** open a public issue for a security vulnerability.

Use GitHub's **private vulnerability reporting**: open this repository's
**Security** tab and choose **Report a vulnerability**. Reports stay
private until you decide to disclose, and no email setup is required on
either side.

## What to include

- A short description of the issue and its impact
- Steps to reproduce (or a minimal proof of concept)
- The version or commit you tested against

## Response expectations

This is a small, single-maintainer project: triage usually happens within
a few days, fixes for confirmed vulnerabilities ship as soon as they are
ready, and coordinated disclosure is welcome.

## Code execution boundary

The optional `--sandboxed-code` scorer runs generated Python in a subprocess
with resource limits and a best-effort AST filter. It does **not** provide
kernel isolation, a network namespace, seccomp, or a container boundary; it
must not be treated as a security sandbox. Do not use it with untrusted model
outputs or on hosts containing secrets or sensitive files. The public weekly
leaderboard deliberately leaves this option disabled and uses judge-based
scoring for the code-completion task.
