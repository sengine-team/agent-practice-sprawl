---
kind: reference
status: active
last_verified: 2026-12-11
---

# Migrate to Agent Practice Sprawl

Move your configuration and baseline together so Agent Practice Sprawl can continue comparing
against your existing measurements. Start from a clean working tree so you can review the
migration on its own.

The current CLI refuses the old names. When a repository has `agentic-sprawl.toml`, `sprawl.toml`
or `growth.toml` and no `agent-practice-sprawl.toml`, every command that reads the config exits 2
with a message that names the files to rename and points here. The Stop hook shows that message
and lets the stop continue.
`init` refuses to write too, because a new config would replace your tuned limits. Do not run
`init` in such a repository.

## Install the renamed CLI

Follow the [installation guide](installation.md) to install the current CLI with `sh ./install.sh`. The installer stages the agent plugin at `~/.local/share/agent-practices/agent-practice-sprawl/current`, so the plugin no longer depends on a checkout. Run `agent-practice-sprawl --version` to verify the install and `agent-practice-sprawl warm` to cache the parser grammars.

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
`.agent-practice-sprawl/baseline.json`. Keep the `[growth]` table in the configuration. The CLI reads only the new config and baseline paths.

Commit the baseline move as a pure rename, with the file's content unchanged. `check` follows
files moved since the commit that last measured the baseline. It looks past a commit that only
renamed the baseline from an earlier release's folder, so moves made before the rename still keep
their findings. If the baseline's content changes in the same commit, `check` treats that commit as
the measuring one.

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
`sh ./install.sh` registers the new plugin and the Grok hooks, as the
[plugin guide](agent-plugin.md) describes. Remove the old hook registrations, such as a
`sprawl-local` marketplace or a `sprawl-gate.json` Grok hook, so each hook runs once.

## Verify and commit

Run `agent-practice-sprawl check --no-update` before committing. The check loads the
moved baseline and leaves it intact. If the repository uses generated boundary
rules, run `agent-practice-sprawl rules generate` and review the resulting diff.
Commit the config and baseline moves together with the caller updates.

## Agent Index

- **Kind:** reference
- **Status:** active
- **Read when:** upgrading an earlier installation, renaming a baseline, or replacing legacy hooks.
- **Search terms:** migration, Sprawl, growth-check, agent-practice-sprawl, baseline, hooks, compatibility, sprawl.toml, growth.toml, agentic-sprawl.toml, earlier release's config
