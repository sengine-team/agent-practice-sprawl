---
kind: reference
status: active
created: 2026-11-23
last_verified: 2026-11-30
---

# Agent Practice Sprawl

A change can pass every test and still make the next change harder. Agent Practice Sprawl shows when a module outgrows its budget, a function gets more complex, code is duplicated, or an import crosses a boundary your team agreed to keep. Run it during review to see which part of a change deserves a closer look.

You can adopt it in an existing repository. Sprawl records a baseline for the code you already have. Start in **observe** mode to see findings as you work. Once the team agrees on limits, **enforce** mode can fail CI on regressions. For example, if a refactor reduces a function’s complexity, you can commit the improved baseline so the next review catches a reversal.

## Install and run Agent Practice Sprawl

**Install once per user.** On macOS, Linux, or WSL, run `sh ./install.sh` from the Agent Practice Sprawl checkout after installing uv. For native Windows, prerequisites for the measurement tools, or setup with and without mise, follow the [installation guide](docs/installation.md).

**Initialize each repository once.** In the repository you want to measure, run:

```sh
agent-practice-sprawl init
git add agent-practice-sprawl.toml .agent-practice-sprawl/baseline.json
git diff --cached
```

Review and commit both files so collaborators and CI use the same limits and baseline. If they are already committed, go straight to the check.

**Check a change.** From that repository, run `agent-practice-sprawl check --no-update`. This reports findings and preserves the baseline. Run a plain `check` when you want to record improvements, then review and commit the baseline changes. [Daily usage and exit codes](docs/usage.md)

## How Sprawl fits with Agent Practices

Sprawl runs on its own. These companion projects support different parts of the workflow:

| Project | How to use it with Sprawl |
| --- | --- |
| [Agent Practice Architecture](https://github.com/sengine-team/agent-practice-architecture) | During planning, use its `scope-budget` and `design-module-boundaries` skills to decide how large a change should be and which module owns it. Record the agreed limits in Sprawl’s configuration, then check the implementation against them. |
| [Agent Practice Builds](https://github.com/sengine-team/agent-practice-builds) | Give contributors, agents, and CI the same check by wrapping `agent-practice-sprawl check --no-update` in a project recipe. See the [just example](docs/usage.md#add-an-optional-just-recipe). |
| [Agent Practice Docs](https://github.com/sengine-team/agent-practice-docs) | Run `agent-practice-sprawl doc-sprawl` to find empty or identical Markdown files. Add `--agent-practice-docs` to run the configured documentation tool’s cleanup preview. See the [preview requirements](docs/usage.md#preview-markdown-cleanup). |

Two other projects can help you act on a finding. Use [Agent Practice Diagramming](https://github.com/sengine-team/agent-practice-diagramming) to illustrate a boundary you want to change, or [Agent Practice Writing Code](https://github.com/sengine-team/agent-practice-writing-code) for language-specific implementation and review. Both are optional workflows you invoke yourself.

For agent-assisted coding, Sprawl also ships its own skills and an opt-in Stop hook. [Agent plugin setup](docs/agent-plugin.md)

## Manual

- [Installation](docs/installation.md) — install the CLI and measurement tools on your platform.
- [Usage](docs/usage.md) — run checks, interpret exit codes, update the baseline, or accept a regression with a reason.
- [Configuration](docs/configuration.md) — set budgets, describe module responsibilities, and specify import boundaries.
- [Checks](docs/checks.md) — look up a finding, the tool that produced it, and the options that control it.
- [Development](docs/development.md) — navigate the source, run the test suite, and build the plugins.

## Upgrade an existing installation

See the [migration guide](docs/cut-over.md) to move an existing configuration and baseline.

## License

Agent Practice Sprawl is released under the [Apache License, Version 2.0](https://www.apache.org/licenses/LICENSE-2.0)
(SPDX identifier `Apache-2.0`). See the project [LICENSE](LICENSE) and [NOTICE](NOTICE).

## Agent Index

- **Kind:** reference
- **Status:** active
- **Read when:** setting up growth limits, reading an Agent Practice Sprawl finding, turning on the Stop
  hook in a repo, or changing this plugin.
- **Search terms:** agent-practice-sprawl, agent-practice-sprawl.toml, baseline, ratchet, module budget, complexity,
  clones, import edges, code smells, observe, enforce, Stop hook, opt-in marker, licenses,
  library-search, reimplementation, clean room, growth-check (the old name), growth.toml,
  .growth
