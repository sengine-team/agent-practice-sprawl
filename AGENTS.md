---
kind: process
status: active
last_verified: 2026-12-11
---

# Agent context for agent-practice-sprawl

Read [AGENT-PRACTICE-DOCS.md](AGENT-PRACTICE-DOCS.md) before agent-practice-docs work. Its rules are authoritative for retrieval, lifecycle, context, and write safety.

## Repo rules

- `just ci` is the gate. It runs `just check`: ruff, the ruff format check, shellcheck and shfmt checks, basedpyright, import-linter, pytest, `bash tests/test_build_plugin.bash`, `bash tests/test_install.bash`, `bash tests/wheel_smoke.bash`, `agent-practice-docs check --strict`, and `scripts/agent-practice-sprawl check --no-update --strict`. `just test -k "<selector>"` forwards pytest options. Tests run under `scripts/with-build-scratch`; `.env.just` may set `BUILD_SCRATCH_ROOT`, and `just clean` removes this project's finished scratch runs.
- Install with `sh ./install.sh` from a checkout of a release tag or the tested integration commit. It installs the CLI with uv and stages the plugin at `~/.local/share/agent-practices/agent-practice-sprawl/current`, so no install depends on a checkout or git worktree. Do not install from worktrees. Tags `v0.1.0` and `v0.2.0` retain their original names.
- Layout: `scripts/lib/agent_practice_sprawl` is the library. `scripts/agent-practice-sprawl` is the checkout command. `rules/` and `tools/` ship inside the wheel. `skills/` and `hooks/` ship in the plugin trees that `scripts/build-plugin` writes to `dist/<version>/`. `VERSION` is the release number.

## Agent Index

- **Kind:** process
- **Status:** active
- **Read when:** starting work in this repo, running the gate, or installing agent-practice-sprawl.
- **Search terms:** agent-practice-sprawl, just ci, install.sh, VERSION, wheel, plugin
