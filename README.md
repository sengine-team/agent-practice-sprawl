---
kind: reference
status: active
created: 2026-11-23
last_verified: 2026-11-28
---

# Agent Practice Sprawl

Agent Practice Sprawl checks a repository against the limits in `agent-practice-sprawl.toml` and its committed
`.agent-practice-sprawl/baseline.json`. It reports growth in module size, function complexity, code
duplication and imports across module boundaries. Start in observe mode to see findings
before using enforce mode to block regressions.

## Install and run Agent Practice Sprawl

On macOS, WSL, and Linux, run `sh ./install.sh` from the checkout after installing uv.


Follow the [installation guide](docs/installation.md) to install the wheel on
Windows PowerShell, macOS, or Linux, with or without mise.

## First check

In the repository you want to measure, run these commands.

```bash
agent-practice-sprawl init
agent-practice-sprawl check --no-update
```

`init` creates `agent-practice-sprawl.toml` and `.agent-practice-sprawl/baseline.json`. Commit both files. If they
already exist, start with `check`. Use `--no-update` to leave the baseline alone.
A plain `check` tightens it when measurements improve.

Run `agent-practice-sprawl` directly in a shell or CI job. `just` is optional.

## Documentation

- [Usage](docs/usage.md) covers daily checks,
  the baseline and command options.
- [Configuration](docs/configuration.md) covers
  scope, budgets, charters and import rules.
- [Checks](docs/checks.md) explains findings,
  measuring tools and available checks.
- [Agent plugin](docs/agent-plugin.md) covers the
  optional skills and hooks for Claude, Codex and Grok.
- [Development](docs/development.md) covers
  the source layout, tests and plugin builds.

## Upgrade an existing installation

See the [migration guide](docs/cut-over.md) to move an existing configuration and baseline.

## License

Agent Practice Sprawl is released under the [Apache License, Version 2.0](https://www.apache.org/licenses/LICENSE-2.0)
(SPDX identifier `Apache-2.0`).

## Agent Index

- **Kind:** reference
- **Status:** active
- **Read when:** setting up growth limits, reading an Agent Practice Sprawl finding, turning on the Stop
  hook in a repo, or changing this plugin.
- **Search terms:** agent-practice-sprawl, agent-practice-sprawl.toml, baseline, ratchet, module budget, complexity,
  clones, import edges, code smells, observe, enforce, Stop hook, opt-in marker, licenses,
  library-search, reimplementation, clean room, growth-check (the old name), growth.toml,
  .growth
