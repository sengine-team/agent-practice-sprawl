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

For the previous release:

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

Update scripts, CI jobs, and just recipes to call `agent-practice-sprawl`. Use
`agent_practice_sprawl` for Python imports and `AGENT_PRACTICE_SPRAWL_` for
environment settings. The plugin ID is
`agent-practice-sprawl@agent-practice-sprawl-local`, and the Grok hook file is
`agent-practice-sprawl-gate.json`.

Move any previous opt-in marker to `.claude/agent-practice-sprawl-gate.local`.
Use `agent-practice-sprawl/` under the configured XDG config and state roots.
Move the existing directories and keep their contents.

Move user configuration and state under your configured XDG roots. If a destination
already exists, review both folders before moving any files. The Stop hook derives
each repository's state directory from its checkout name and absolute path. Keep
the old reports and update their directory name when the checkout path changes.
Update any absolute paths in your portfolio configuration.

To delegate a Markdown cleanup preview, use `--agent-practice-docs` with the
`agent-practice-docs` CLI and `agent-practice-docs.toml`.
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
- **Read when:** upgrading an earlier installation, renaming a baseline, or replacing legacy hooks.
- **Search terms:** migration, Sprawl, growth-check, agent-practice-sprawl, baseline, hooks, compatibility
