---
kind: process
status: active
last_verified: 2026-11-27
---

# Agent context for agentic-sprawl

Read [AGENTIC-DOCS.md](AGENTIC-DOCS.md) before agentic-docs work. Its rules are authoritative for retrieval, lifecycle, context, and write safety.

## Repo rules

- `just ci` is the gate. It runs ruff, the format check, basedpyright, import-linter, pytest, `scripts/agentic-sprawl check --root . --no-update --strict`, `bash tests/test_build_plugin.bash`, and `bash tests/wheel_smoke.bash`.
- Install from a release checkout of a tag, at `~/.local/share/agentic-sprawl/<version>` on that machine. Do not install from this working tree. The legacy tag `v0.1.0` predates the rename.
- Layout: `scripts/lib/agentic_sprawl` is the library. `scripts/agentic-sprawl` is the checkout command. `rules/` and `tools/` ship inside the wheel. `skills/` and `hooks/` ship in the plugin trees that `scripts/build-plugin` writes to `dist/<version>/`. `VERSION` is the release number.

## Agent Index

- **Kind:** process
- **Status:** active
- **Read when:** starting work in this repo, running the gate, or installing agentic-sprawl.
- **Search terms:** agentic-sprawl, just ci, release checkout, VERSION, wheel, plugin
