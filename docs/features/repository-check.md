---
kind: feature
status: active
last_verified: 2026-12-11
actors: [human, llm]
surfaces: [cli]
---

# Initialize a repository and check a regression

## Sub-features

- `feat.initialize` (human, llm / cli) writes the initial configuration and baseline.
- `feat.check-regression` (human, llm / cli) reports a newly configured import exception.

## How to get to it

Use the CLI in the disposable repository from the [verification skill](../../.agents/skills/verify-app/SKILL.md).

## Driving it

1. Initialize the fixture. Expect exit 0, both files in Git and a clean check with zero failures.

```bash
"$cli" init > "$proof/init.log"
git add agent-practice-sprawl.toml .agent-practice-sprawl
git commit -qm baseline
"$cli" check --no-update > "$proof/clean.log"
```

2. Add the sample entry from [Import exceptions](import-exceptions.md). Check again and inspect the report.

```bash
"$cli" check --no-update > "$proof/regression.log"
grep 'FAIL exceptions client -> core : core/value.py' "$proof/regression.log"
```

## Gotchas

The initial mode is `observe`. A check can print FAIL and still exit 0. Use `--no-update` to preserve the baseline while inspecting a regression. Commit the initial baseline before making the change.

Use `--all-warnings` if the summary groups warnings you need to inspect.
For large branches, see [where Sprawl puts scratch files](../checks.md#where-sprawl-puts-scratch-files).
