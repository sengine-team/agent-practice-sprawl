---
kind: plan
status: active
created: 2026-12-22
last_verified: 2026-12-22
---

# What the scorecard and surface-charter pilot still needs

The code for the weekly scorecard, test selection and the CLI surface charter is in this repository. Five steps remain. Each one needs another repository, a quiet machine or real use.

## Agent Index

- **Kind:** plan
- **Status:** active
- **Read when:** scheduling the weekly portfolio scan, recording CI times, or deciding whether Sprawl should check surface charters.
- **Search terms:** scorecard, portfolio timer, CI wall budget, nightly full suite, surface charter pilot, files read before the first edit

## Goal

Show each week whether every repository is getting easier to change in small pieces, and learn whether a surface charter cuts what an agent must read first.

## Architecture

Sprawl keeps its present parts. `portfolio` builds the [scorecard](../usage.md#read-the-scorecard), `perf` records CI times, `test-select` picks tests, and [the CLI charter](../charters/cli.md) is the first pilot charter. The remaining steps add no code here.

| Step | Who acts | Done when |
| --- | --- | --- |
| Run `portfolio` every week. The installed weekly timer runs `check --full` on one repository and builds no scorecard. | The owner of the machine's timers, with a `portfolio.toml` that lists the repositories | Two weekly snapshots exist and the second shows a weekly change in seeded debt. |
| Record a `just ci` wall budget in each repository that has a charter. | Each repository's maintainer, on a quiet machine | Every scorecard row shows a CI baseline. |
| Watch the nightly full suite. | A maintainer of this repository | The workflow has passed on its schedule and its summary shows that selected and full results agree. |
| Write one surface charter for a web app, with `parent` links and `[layers]`. | The web app's maintainers | The app's charter file exists and its user-interface modules name it as `parent`. |
| Count the files an agent reads before its first edit, in two build tasks: one on the CLI and one on the web app. | Whoever assigns those tasks | Both counts are recorded beside a similar task done without a charter. |

After the last step, decide whether Sprawl should check that charters exist and stay current. Until then it only reads them.

The reader is `charter_reader/`. Only its tests call it today. If the decision is to add the check, the check calls it. If not, delete the folder and its tests.

## Tech Stack

The existing Python command, `hyperfine` for CI times, a systemd user timer and GitHub Actions.

## Global Constraints

- Full `just ci` stays the merge gate. Test selection never replaces it.
- No limit is raised to fit a measurement.
- The vulnerability lookup in `portfolio` sends lockfile data to osv.dev. Decide whether private repositories may be in the weekly list before scheduling it.

## Complexity budget

| Item | Budget | Planned | Over by | Reason |
| --- | --- | --- | --- | --- |
| New modules or packages | 0 | 0 | 0 | |
| New external services or daemons | 0 | 0 | 0 | |
| New protocols or wire formats | 0 | 0 | 0 | |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | |
| New lines | 0 | 0 | 0 | |

## Library search

not needed: the remaining steps add no code to this repository.
