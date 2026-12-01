---
kind: reference
status: active
last_verified: 2026-11-30
---

# Migrate to Agent Practice Sprawl

Move your configuration and baseline together so Agent Practice Sprawl can continue comparing
against your existing measurements. Start from a clean working tree so you can review the
migration on its own.

## Install the renamed CLI

Follow the [installation guide](installation.md) to install the current CLI. Run `agent-practice-sprawl --version` to verify it and `agent-practice-sprawl warm` to cache the parser grammars. Keep the checkout in a stable location if it also supplies your agent plugin.

## Move configuration and state

Run the applicable commands from the repository you measure. If both old and new files
exist, compare them before moving anything so you keep the baseline you intend to use.

For Agentic Sprawl:

```bash
git mv agentic-sprawl.toml agent-practice-sprawl.toml
git mv .agentic-sprawl .agent-practice-sprawl
```

For Sprawl:

```bash
git mv sprawl.toml agent-practice-sprawl.toml
git mv .sprawl .agent-practice-sprawl
```

For growth-check:

```bash
git mv growth.toml agent-practice-sprawl.toml
git mv .growth .agent-practice-sprawl
```

Use a regular filesystem move for untracked files. The baseline now lives at
`.agent-practice-sprawl/baseline.json`. Keep the `[growth]` table in the configuration. The CLI reads the canonical config and baseline paths.

## Update callers and hooks

The marker row names the local files that opt a repository into the Stop hook.

| Previous name | Current name |
| --- | --- |
| `agentic-sprawl`, `sprawl` or `growth-check` in shell or CI commands | `agent-practice-sprawl` |
| Python imports from `agentic_sprawl` or `sprawl` | `agent_practice_sprawl` |
| `agentic-sprawl`, `sprawl` or `growth` just recipe | `agent-practice-sprawl` just recipe |
| `AGENTIC_SPRAWL_*`, `SPRAWL_*`, `GROWTH_CHECK_<TOOL>`, or `GROWTH_CHECKS_HOOK_<NAME>` environment variables | Corresponding `AGENT_PRACTICE_SPRAWL_*` variables |
| `.claude/agentic-sprawl-gate.local`, `.claude/sprawl-gate.local` or `.claude/growth-checks-gate.local` | `.claude/agent-practice-sprawl-gate.local` |
| `~/.config/agentic-sprawl/`, `~/.config/sprawl/` or `~/.config/growth-checks/` | `~/.config/agent-practice-sprawl/` |
| `~/.local/state/agentic-sprawl/`, `~/.local/state/sprawl/` or `~/.local/state/growth-checks/` | `~/.local/state/agent-practice-sprawl/` |
| `agentic-sprawl@agentic-sprawl-local` or `sprawl@sprawl-local` | `agent-practice-sprawl@agent-practice-sprawl-local` |
| Grok `agentic-sprawl-gate.json` or `sprawl-gate.json` | Grok `agent-practice-sprawl-gate.json` |

Move user configuration and state under your configured XDG roots. If a destination
already exists, review both folders before moving any files. The Stop hook derives
each repository's state directory from its checkout name and absolute path. Keep
the old reports and update their directory name when the checkout path changes.
Update any absolute paths in your portfolio configuration.

If you use the delegated Markdown cleanup preview, change the
`--agentic-docs` flag to `--agent-practice-docs` and update the Docs CLI and repo configuration.
For an opted-in repository, update the local Git exclude entry when renaming the marker.
Use the [plugin guide](agent-plugin.md) to install the new hooks. Remove the old hook
registrations so each hook runs once.

## Verify and commit

Run `agent-practice-sprawl check --no-update` before committing. The check loads the
moved baseline and leaves it intact. If the repository uses generated boundary
rules, run `agent-practice-sprawl rules generate` and review the resulting diff.
Commit the config and baseline moves together with the caller updates.

## Agent Index

- **Kind:** reference
- **Status:** active
- **Read when:** upgrading from Agentic Sprawl, Sprawl or growth-check, renaming a baseline, or replacing legacy hooks.
- **Search terms:** migration, Sprawl, growth-check, agent-practice-sprawl, baseline, hooks, compatibility
