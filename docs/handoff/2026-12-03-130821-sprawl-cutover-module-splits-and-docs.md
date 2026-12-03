---
kind: handoff
status: "active"
created: "2026-12-03"
created_at: "2026-12-03T13:08:21Z"
owner: "agent:claude"
branch: master
scope: sprawl-cutover-and-modules
worktree: /mnt/work/projects/agent-practice-sprawl
base_commit: 66e6060e
supersedes: ""
handoff_reason: user_requested
host: claude-code
---

# Handoff: Agent Practice Sprawl cutover, module splits and docs

## State

All work in this repo is committed and pushed. `master` is at `66e6060e`, the same as
`origin/master`, and the tree is clean. `just ci` passes. The self-check
(`scripts/agent-practice-sprawl check --root . --no-update`) shows 0 fail and 6 to 7 warn.
The installed CLI and plugin were rebuilt from `66e6060e` with `sh ./install.sh` on
2026-12-02, still at version 0.2.0 because `VERSION` was not bumped.

## Done in this session

- `install.sh` is the only install route. It installs the CLI with uv, copies the plugin to
  `~/.local/share/agent-practice-sprawl/plugin`, and registers it with Claude Code, Codex and Grok.
- Earlier config names (`sprawl.toml`, `growth.toml`, `agentic-sprawl.toml`) are refused with a
  rename message. The baseline lookup follows a pure rename of the baseline file.
- Every source module and every test module is under 2000 lines. The splits are config-only
  `[[module]]` groups in `agent-practice-sprawl.toml`. Cross-module imports from the splits are
  dated `[[exception]]` entries. Three existing module cycles are labeled: core and perf, core
  and reuse, checks and reuse.
- New features: `[growth] test_warn_lines` and `module_warn_lines` (both default 2000, giving
  `large-file` and `large-module` warnings). `init` now seeds a `tests.<module>` per source module.
  The plan-lint new-modules limit defaults to 6 and is set by `[plans] new_modules`. See
  `docs/adr/0001-size-warnings-and-test-modules.md`,
  `docs/adr/0002-configurable-new-modules-limit-for-plans.md` and
  `docs/plans/2026-12-02-modular-tests.md`.
- Docs rewritten and checked against the code: `README.md`, `docs/installation.md`,
  `docs/usage.md`, the new `docs/architecture.md` with PlantUML and SVG in `docs/diagrams/`, and
  the skills under `skills/`.
- The Agent Practice Builds just conventions are applied (`66e6060e`). Plugin and install tests now
  run under the `plugin-tests` recipe.

## Open items, not started

- The owner should review the `owns` charters on every `[[module]]` in
  `agent-practice-sprawl.toml`. They are agent drafts.
- Stop hook bugs found while writing docs, not fixed:
  - The block message suggests `accept` for a `module-budget` failure, but `accept` refuses that
    and exits 2.
  - It says "The warnings are in ...reports.jsonl" even with 0 warnings.
  - The hook runs `check` without `--no-update` in other repos, so it can lower their baseline
    during a turn.
  - `accept` measures with full sources and is slow.
- The `smell-too-many-parameters` warning on `smells_python.py::python_smells`: fixing it touches
  about 17 test call sites.
- `VERSION` is still 0.2.0. A release is needed before other machines get these features.

## Fleet migration status (outside this repo)

The migration off the old `sprawl` and `docgraph` tools is tracked on the owner's machine, in the
local state folder `~/.local/state/agent-practice-sprawl/migration/`, not in this repo. Until the
old host plugins and hooks are removed there, the old and new Stop hooks may both run. The old
install still uses the `~/.local/share/sprawl/0.1.0` worktree of this repo.

## Preserved local state

- `stash@{0}` "Pre-migration local Apache packaging edits" in this repo is from before this
  session. Not touched; the owner decides.
- `~/.local/share/sprawl/0.1.0` is a detached worktree of tag v0.1.0 used by the old
  install. Remove it only with the final host removal above.

## Resume

Start with `git log --oneline bc809912..66e6060e` for this session's commits, then the open items
above. `just ci` is the gate. Never install from a worktree.
