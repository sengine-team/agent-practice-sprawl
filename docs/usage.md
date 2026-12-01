---
kind: reference
status: active
last_verified: 2026-11-30
---

# Use Agent Practice Sprawl in a repository

Run `agent-practice-sprawl init` once to capture a baseline, then run `agent-practice-sprawl check` as the code changes. Follow the [installation guide](installation.md).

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

`init` creates `agent-practice-sprawl.toml` in observe mode and measures the first baseline. Review the source globs before committing, especially if you used `--paths`. When you add a new language or top-level folder, use `agent-practice-sprawl measure --json` to see which module gained its lines. [Source coverage and module ownership](configuration.md#init-can-measure-part-of-a-monorepo)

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

Run `agent-practice-sprawl update` when you want to tighten the baseline after improvements. A plain `agent-practice-sprawl check` also tightens it. Review and commit the changes to `.agent-practice-sprawl/baseline.json`.

```bash
agent-practice-sprawl check --full --no-update
agent-practice-sprawl update
```

Read the finding kind before choosing a remedy.

- **Function complexity.** A `functions` finding for `src/a.py::f` identifies one function. Simplify it first. If the team accepts its measured complexity, record the decision with a distinct reason of at least five words. For example, `agent-practice-sprawl accept functions 'src/a.py::f' --reason 'Each input format needs independent validation'` records that function's current value. Review the baseline diff and rerun the check.
- **Module size.** A finding such as `FAIL module-budget app: 51 lines of budget 2` refers to the configured cap for `app`. Review the added lines against the module's charter. Remove duplication or move work to the module that owns it. If the work belongs here and needs more room, ask the owner to review a specific increase to `budget_lines`. Rerun `check --no-update` against the proposed change. [Module budget review](configuration.md#module-budgets-and-ceilings)

Use `agent-practice-sprawl --help` to list commands and `agent-practice-sprawl check --help` to list check options. The [Agent Practice Sprawl skill](../skills/agent-practice-sprawl/SKILL.md) lists the commands and findings.

## Preview Markdown cleanup

Run `agent-practice-sprawl doc-sprawl` to list Markdown files and flag empty files and exact duplicates. Run `agent-practice-sprawl doc-sprawl --agent-practice-docs` to delegate a JSON dry run to Agent Practice Docs. The repository needs `agent-practice-docs.toml` and the `agent-practice-docs` command on PATH. Both previews leave the files in place. If the delegated preview reports a symlink error, run plain `agent-practice-sprawl doc-sprawl` for the local inventory.

## Add an optional `just` recipe

If the repository uses `just`, copy the recipe printed by `init` into its justfile. Each contributor and CI runner needs `agent-practice-sprawl` on `PATH`. If an older recipe contains an absolute checkout path, replace that command with the one below. The pre-commit hook and the [agent plugin](agent-plugin.md) can both call the same recipe.

```just
agent-practice-sprawl *ARGS:
    agent-practice-sprawl check {{ ARGS }}
```

```bash
just agent-practice-sprawl --no-update
```

## Upgrade the installed CLI

Update your Agent Practice Sprawl checkout to the revision you want, then repeat the [installation steps](installation.md). Follow the [migration guide](cut-over.md) to move an existing configuration and baseline.
