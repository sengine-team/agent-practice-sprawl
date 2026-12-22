---
kind: reference
status: active
created: 2026-11-23
last_verified: 2026-12-16
---

# Agent Practice Sprawl

Agent Practice Sprawl tells you when a change makes a codebase harder to change next time. It flags a module that outgrows its budget, a function that gets more complex, copied code, and an import that crosses a boundary your team agreed on. It records today's numbers in a committed baseline, reports anything that gets worse, and lets a number rise only when someone accepts it with a reason.

## Quick start

You need Git, [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js 24 with npm. On Windows, or to set up those tools first, follow the [installation guide](docs/installation.md).

1. **Install once.** From a checkout of this repository on macOS, Linux or WSL, run:

   ```sh
   sh ./install.sh
   agent-practice-sprawl --version
   ```

   The installer adds the `agent-practice-sprawl` command and registers the agent plugin with Claude Code, Codex, Grok, and Antigravity (`agy`) if they are installed.

2. **Set up a repository.** In the repository you want to measure, write the config and the first baseline, then commit both:

   ```sh
   agent-practice-sprawl init
   git add agent-practice-sprawl.toml .agent-practice-sprawl
   git commit -m "Add Agent Practice Sprawl limits and baseline"
   ```

3. **Check your work.** Run this after each change:

   ```sh
   agent-practice-sprawl check --no-update
   ```

4. **Read a finding.** Each line names a kind, the thing measured and what changed:

   ```text
   FAIL functions src/app/core.py::grade: cyclomatic 16 (baseline none, limit 15)
   FAIL module-budget src: 47 lines of budget 17
   WARN smell-too-many-returns src/app/core.py::grade: 1 place (baseline none). Fix: Merge exit points or split the function.
   INFO plan-lint: linted plans changed since 52ec75c (origin/HEAD)
   2 fail, 1 warn (observe: not blocking)
   ```

   `INFO` lines are notes, not findings.

   Text output summarizes warnings. Run `agent-practice-sprawl check --no-update --all-warnings` to see every warning.

   A new repository starts in **observe** mode, which normally reports findings without failing the command. Switch to **enforce** mode when the team is ready for a `FAIL` to exit 1.

5. **Fix, accept or record.** Fix a finding first. If the team agrees the code should stay as it is, accept that one value with a reason of at least five words:

   ```sh
   agent-practice-sprawl accept functions 'src/app/core.py::grade' --reason 'Grade bands follow the published table'
   ```

   Raise a module budget in `agent-practice-sprawl.toml` instead. Accepted regressions and import exceptions carry an expiry date capped at 90 days by default (`[guardrails] max_expiry_days`); raising `max_expiry_days` above 90 is blocked unless explicitly approved through the weakening-approval digest flow. When you improve something, run `agent-practice-sprawl update` to lower the baseline so the gain cannot slip back. Commit the baseline change with your code.

[Usage](docs/usage.md) walks through each of these steps and what to do with each kind of finding.

## Read the manual

[Verify the core workflows in a scratch repository](docs/features/README.md).

- [Installation](docs/installation.md): install, upgrade, verify, register the agent plugin, uninstall, and fix common problems.
- [Usage](docs/usage.md): adopt Sprawl in a repository, run the daily check, handle a `FAIL`, choose a mode, use a [sidecar directory](docs/features/sidecar.md) for unowned repos, and turn on the Stop hook.
- [Configuration](docs/configuration.md): set budgets, tune the import graph timeout, and declare which modules may use each public interface.
- [Checks](docs/checks.md): look up a finding, the tool that produced it, and the options that control it.
- [Agent plugin](docs/agent-plugin.md): the skills, the Stop hook and where the hook keeps its reports.
- [Architecture](docs/architecture.md): diagrams of the system, the package and the `check`, hook and install flows.
- [Development](docs/development.md): the source layout, the test gate and the plugin build.

## How Sprawl fits with Agent Practices

Sprawl runs on its own. These companion projects support other parts of the workflow:

| Project | How to use it with Sprawl |
| --- | --- |
| [Agent Practice Architecture](https://github.com/sengine-team/agent-practice-architecture) | During planning, use its `scope-budget` and `design-module-boundaries` skills to decide how large a change should be and which module owns it. Record the agreed limits in Sprawl's configuration, then check the implementation against them. |
| [Agent Practice Builds](https://github.com/sengine-team/agent-practice-builds) | Give contributors, agents and CI the same check by wrapping `agent-practice-sprawl check --no-update` in a project recipe. See the [just example](docs/usage.md#add-an-optional-just-recipe). |
| [Agent Practice Docs](https://github.com/sengine-team/agent-practice-docs) | Run `agent-practice-sprawl doc-sprawl` to find empty or identical Markdown files. Add `--agent-practice-docs` to run the documentation tool's cleanup preview. See the [preview requirements](docs/usage.md#preview-markdown-cleanup). |

Two other projects can help you act on a finding. Use [Agent Practice Diagramming](https://github.com/sengine-team/agent-practice-diagramming) to illustrate a boundary you want to change, or [Agent Practice Writing Code](https://github.com/sengine-team/agent-practice-writing-code) for language-specific implementation and review. Both are optional.

## Upgrade an existing installation

Update your checkout and run `sh ./install.sh` again. A repository still using `sprawl.toml`, `growth.toml` or `agentic-sprawl.toml` needs the rename in the [migration guide](docs/cut-over.md). `check` stops with exit 2 and points there until you make the rename.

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
  library-search, reimplementation, clean room, sidecar, sidecar.toml, AGENT_PRACTICE_SIDECAR,
  status, growth-check (the old name), growth.toml, .growth
