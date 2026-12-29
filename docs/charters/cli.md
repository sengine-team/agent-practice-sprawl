---
kind: architecture
status: active
last_verified: 2026-12-20
surface: "cli: agent-practice-sprawl"
parent: ""
applies_to:
  - agent-practice-sprawl
reference: "agent-practice-sprawl check --root . --format json"
enforced_by:
  - tests/test_cli.py
  - tests/test_cli_init.py
  - tests/cli/test_cli_prune.py
---

# CLI surface charter

Conventions for the `agent-practice-sprawl` command. Copy `reference` when adding a machine-readable check.

## Agent Index

- **Kind:** architecture
- **Status:** active
- **Read when:** changing the agent-practice-sprawl command line, its flags, output, exit codes, or error wording.
- **Search terms:** CLI surface charter, agent-practice-sprawl, --json, --format json, exit codes

## Verbs and flags

- Subcommands use lowercase verbs and hyphenated names: `check`, `plan-lint`, `sh-scan`, `library-search`.
- Shared flags are `--root` and `--sidecar`. Command flags use `--kebab-case`.
- `measure` uses `--json`. `check` and `status` use `--format json`. Do not add a second machine-output flag to a command that already has one.

## Output and errors

- Human output goes to stdout. Diagnostics and errors go to stderr.
- Errors are one line: `agent-practice-sprawl: error: <message>`.
- `status --format json` emits one object with `app_root`, `state_root`, `mode`, and `baseline`.
- `measure --json` emits one object with `module_lines` and `counts`.

## Exit codes

- `0` on success, including observe-mode findings that do not enforce.
- `1` on an enforced regression, a failed plan lint, or `check --strict` with an unavailable fast source.
- `2` on a usage or configuration error.
