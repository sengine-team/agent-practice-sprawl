---
kind: reference
status: active
last_verified: 2026-11-30
---

# Migrate from Sprawl or growth-check

Move your configuration and baseline together so Agentic Sprawl can continue comparing
against your existing measurements. Start from a clean working tree so you can review the
migration on its own.

## Install the renamed CLI

Clone a tag that includes the `agentic-sprawl` command. The example uses `v0.2.0`.
Keep the tagged checkout in a stable location if you also use it to build the agent plugin.

```bash
git clone --branch v0.2.0 https://github.com/sengine-team/agentic-sprawl.git agentic-sprawl-v0.2.0
uv tool install --python 3.13 ./agentic-sprawl-v0.2.0
agentic-sprawl --version
agentic-sprawl warm
```

## Move configuration and state

Run the applicable commands from the repository you measure. If both old and new files
exist, compare them before moving anything so you keep the baseline you intend to use.

For Sprawl:

```bash
git mv sprawl.toml agentic-sprawl.toml
git mv .sprawl .agentic-sprawl
```

For growth-check:

```bash
git mv growth.toml agentic-sprawl.toml
git mv .growth .agentic-sprawl
```

Use a regular filesystem move for untracked files. The baseline now lives at
`.agentic-sprawl/baseline.json`. Keep the `[growth]` table in the configuration. The CLI
prefers new names when both exist and reports when it uses a legacy name.

## Update callers and hooks

The marker row names the local files that opt a repository into the Stop hook.

| Previous name | Current name |
| --- | --- |
| `sprawl` or `growth-check` in shell or CI commands | `agentic-sprawl` |
| Python package `sprawl` | `agentic_sprawl` |
| `sprawl` or `growth` just recipe | `agentic-sprawl` just recipe |
| `SPRAWL_*`, `GROWTH_CHECK_<TOOL>`, or `GROWTH_CHECKS_HOOK_<NAME>` environment variables | Corresponding `AGENTIC_SPRAWL_*` variables |
| `.claude/sprawl-gate.local` or `.claude/growth-checks-gate.local` | `.claude/agentic-sprawl-gate.local` |
| `~/.config/sprawl/` or `~/.config/growth-checks/` | `~/.config/agentic-sprawl/` |
| `~/.local/state/sprawl/` or `~/.local/state/growth-checks/` | `~/.local/state/agentic-sprawl/` |
| `sprawl@sprawl-local` | `agentic-sprawl@agentic-sprawl-local` |
| Grok `sprawl-gate.json` | Grok `agentic-sprawl-gate.json` |

If you use XDG overrides, move user configuration and state under their configured roots.
For an opted-in repository, update the local Git exclude entry when renaming the marker.
Use the [plugin guide](agent-plugin.md) to install the new hooks. Remove the old hook
registrations so each hook runs once.

## Verify and commit

Run `agentic-sprawl check --no-update` before committing. The check can compare the renamed
files with their legacy names at `HEAD`, and `--no-update` preserves the baseline. If the
repository uses generated boundary rules, run `agentic-sprawl rules generate` and review the
resulting diff. Commit the config and baseline moves together with the caller updates.

## Agent Index

- **Kind:** reference
- **Status:** active
- **Read when:** upgrading from Sprawl or growth-check, renaming a baseline, or replacing legacy hooks.
- **Search terms:** migration, Sprawl, growth-check, agentic-sprawl, baseline, hooks, compatibility
