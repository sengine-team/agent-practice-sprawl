---
kind: reference
status: active
last_verified: 2026-11-28
---

# Use Agent Practice Sprawl in a repository

Run `agent-practice-sprawl init` once to capture a baseline, then run `agent-practice-sprawl check` as the code changes. Follow the [checkout instructions](../README.md).

## Agent Index

- **Kind:** reference
- **Status:** active
- **Read when:** setting up Agent Practice Sprawl in a repository, running checks, or migrating from growth-check.
- **Search terms:** agent-practice-sprawl, init, check, update, accept, baseline, observe, enforce, growth-check, just

## Set up the first baseline

Run these commands from the repository root. You can also pass `--root /path/to/repo` from another directory.

```bash
agent-practice-sprawl init
git add agent-practice-sprawl.toml .agent-practice-sprawl/baseline.json
git diff --cached
git commit -m "Add Agent Practice Sprawl configuration and baseline"
agent-practice-sprawl check --no-update
```

`init` creates `agent-practice-sprawl.toml` in observe mode and measures the first baseline.

If a measurement source is unavailable, `init` still writes both files and reports which sources it skipped. The first `check` that can run a skipped source seeds its sections. Slow sources require `check --full`.

Ruff, pydoclint, and complexipy can skip individual files they cannot parse. An INFO line names each skipped file and its tool. The baseline keeps a file's existing entries for a smell when every Python tool that measures that smell skips the file.

For a repository with an existing configuration, start at `check`. See the [configuration reference](configuration.md) for module charters and limiting a monorepo to selected paths.

## Run checks and maintain the baseline

Use `agent-practice-sprawl check --no-update` to report findings while preserving the baseline. Use `--full` to add slower sources, `--format json` for automation, and `--strict` to fail if a fast measurement source is unavailable or times out. Choose the options appropriate to the check you want to run. See the [checks reference](checks.md).

| `check` exit code | Meaning |
| --- | --- |
| `0` | The check passes, or observe mode reports findings. |
| `1` | Enforce mode finds a regression, or `--strict` detects an unavailable fast source. |
| `2` | A configuration or usage error prevents the check. |

Run `agent-practice-sprawl update` when you want to tighten the baseline after improvements. A plain `agent-practice-sprawl check` also tightens it. Review and commit the changes to `.agent-practice-sprawl/baseline.json`. To raise a baseline value for an accepted regression, use `agent-practice-sprawl accept` with the section and identity of the finding and a distinct reason of at least five words.

```bash
agent-practice-sprawl check --full --no-update
agent-practice-sprawl update
agent-practice-sprawl accept "$section" "$identity" --reason "Describe why this regression is accepted"
```

Use `agent-practice-sprawl --help` to list commands and `agent-practice-sprawl check --help` to list check options. The [Agent Practice Sprawl skill](../skills/agent-practice-sprawl/SKILL.md) lists the commands and findings.

## Preview Markdown cleanup

Run `agent-practice-sprawl doc-sprawl` to list empty or identical Markdown files.
Add `--agent-practice-docs` to run an Agent Practice Docs JSON cleanup preview.
Delegation requires `agent-practice-docs.toml` and the `agent-practice-docs` command
on PATH. The preview leaves the files in place.

## Add an optional `just` recipe

The CLI runs directly. If the repository already uses `just`, put this recipe in its justfile and keep `agent-practice-sprawl` on `PATH`. The [agent plugin](agent-plugin.md) can use this recipe for its Stop hook.

```just
agent-practice-sprawl *ARGS:
    agent-practice-sprawl check {{ ARGS }}
```

```bash
just agent-practice-sprawl --no-update
```

## Upgrade the installed CLI

Follow the [migration guide](cut-over.md) to move an existing configuration and baseline.
