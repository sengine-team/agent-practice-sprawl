---
kind: handoff
status: "active"
created: "2026-12-06"
created_at: "2026-12-06T12:48:34Z"
owner: "agent:claude"
branch: master
scope: close-wbe-pg
worktree: /mnt/work/projects/agent-practice-sprawl
base_commit: 50cf6fde
supersedes: ""
handoff_reason: stopping
host: claude-code
---

# Handoff: overnight maintenance, closed at the owner's request

## Goal

Owner-authorized overnight maintenance of this repo: audit docs, architecture docs, diagrams and
build config, fix concrete gaps, clean up only safe branches and worktrees, and push to
`sengine-team/agent-practice-sprawl`.

## Done

- Fixed two Stop hook block-message bugs in `50cf6fde`. A `module-budget` failure now points to
  `budget_lines` instead of `accept`. The warnings log is named only when there are warnings.
  The commit adds two tests and updates the `docs/usage.md` example. One reviewer found nothing.
- Amended the earlier unpushed handoff commit, now `3543f6a3`, before its first push. It replaced
  home paths with `~` and cut a fleet-migration section that named private repos.
- Pushed `master` to `50cf6fde`; the remote tip matched. This handoff is a later commit.
- Recorded the shared fact `omarchy-main-mise-bash-shim-shadows-system-bash`.

## Not yet done

- The open items in `docs/handoff/2026-12-03-130821-sprawl-cutover-module-splits-and-docs.md`
  remain: `owns` charter review, the Stop hook's missing `--no-update` (deliberate per the code
  comment, owner call), slow `accept`, the `smell-too-many-parameters` warning, and a `VERSION`
  bump past 0.2.0.
- zizmor on `.github/workflows/install-smoke.yml` reports 3 unpinned actions and 1 checkout
  that keeps credentials. Left for the owner, who wants hash pinning as a separate step.

## Failed approaches

None.

## Key decisions

- Kept the detached `~/.local/share/sprawl/0.1.0` worktree, which `~/.claude/settings.json`
  still loads, and `stash@{0}`, which predates this work.
- Did not change host mise config; see Setup & warnings.

## Current state

`master` clean after this handoff commit. No other branches. Git cleanup found nothing to reap.
Docs check, docs cleanup dry run and the diagram re-render are clean.

## Pointers

- `scripts/lib/agent_practice_sprawl/hook.py` (`_block_reason`)
- `tests/test_stop_hook.py`
- `docs/handoff/2026-12-03-130821-sprawl-cutover-module-splits-and-docs.md`

## Resume steps

1. `git pull` and run `just ci` (see the warning below).
2. Work the open items above with the owner.

## Setup & warnings

`just ci` passes (1609 tests, 0 fail, 6 warn) only with `~/.local/share/mise/shims` taken off
PATH. With it on PATH, two Grok installer tests in `tests/test_hook_wiring.py` fail. An inactive
mise tool `conda:bash` puts a `bash` shim ahead of `/usr/bin/bash`, and it writes mise files into
the tests' scratch HOME. `mise uninstall conda:bash` should fix it; the owner decides.
