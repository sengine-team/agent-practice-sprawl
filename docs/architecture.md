---
kind: architecture
status: active
created: 2026-12-01
last_verified: 2026-12-11
---

# How Agent Practice Sprawl is built

Agent Practice Sprawl is one Python command, `agent-practice-sprawl`, plus an agent plugin that runs the same code from a Stop hook. The command measures a repository, compares the numbers with a baseline committed in that repository, and reports every value that got worse. The pictures below are [C4](https://c4model.com/) views, which zoom from the whole system to its parts, followed by three flow diagrams. Their sources and render command are in [docs/diagrams](diagrams/README.md).

## Agent Index

- **Kind:** architecture
- **Status:** active
- **Read when:** learning how the CLI, the plugin and the installer fit together, finding which part of the package owns a check, or tracing what `check` does.
- **Search terms:** architecture, C4, context, container, component, check flow, Stop hook flow, install flow, ratchet, baseline, module groups

## The system and what it talks to

A developer runs the command directly, and a coding agent reaches it through the plugin. Both act on one Git repository at a time. The command never edits source code. In the repository it writes only its own files: `agent-practice-sprawl.toml` during `init`, `.agent-practice-sprawl/baseline.json`, and the rule files that `rules generate` puts under `.agent-practice-sprawl/rules/`.

![System context](diagrams/context.svg)

Most measurements come from separate tools, such as lizard, jscpd, grimp, ast-grep, ruff and complexipy. Sprawl runs each through `uvx` or `npx` at a pinned version, so every machine gets the same numbers. The [checks reference](checks.md) lists the versions.

Network use is narrow. Only `library-search` and the weekly `portfolio` scan contact outside services. `portfolio` reaches osv.dev through the `osv-scanner` tool. `check` makes no registry calls, and needs the network only to download tools and grammars that are not cached yet.

## The three runnable pieces

Sprawl ships three pieces: the installer, the CLI and the agent plugin.

![Containers](diagrams/container.svg)

- **`install.sh`** installs the CLI with `uv tool install`. It then builds the plugin and registers it with each agent it finds on PATH.
- **The CLI** is a Python 3.13 wheel. The library lives in `scripts/lib/agent_practice_sprawl`, and the wheel also carries `rules/` and `tools/`.
- **The agent plugin** holds three skills, a Stop hook and a guard against hand edits to generated rule files. It carries its own copy of the library, so the hook does not depend on a checkout. The installer puts it at `~/.local/share/agent-practices/agent-practice-sprawl/current`.

Two files hold the state that matters, and both are committed in the measured repository. `agent-practice-sprawl.toml` holds the mode, the source globs, and a budget and charter for each module. `baseline.json` holds the last accepted value of every measurement. The Stop hook keeps its own state outside the repository, under `~/.local/state/agent-practice-sprawl/<repo>-<hash>/`.

## Inside the CLI

The library is split into modules by responsibility. The `[[module]]` entries in `agent-practice-sprawl.toml` name each module, list its files, give it a charter and a line budget of at most 2000, so Sprawl measures itself with the same rules it applies to other repositories. Imports that the split left crossing a module line are recorded as dated `[[exception]]` entries. The import-linter contract in `pyproject.toml` lets a module import only from the layers below it. The diagram and the table group related modules together.

![CLI components](diagrams/component-cli.svg)

| Responsibility | `[[module]]` entries | Main files | What it does |
| --- | --- | --- | --- |
| Command line | `agent-practice-sprawl` | `cli.py`, `report.py` | Parses the subcommands, prints text or JSON, and returns the exit code. |
| Test selection | `agent_practice_sprawl.testselect` | `testselect/` | Maps changed paths to module `tests` globs and one hop of `consumers`. A path matching `[growth] untested` that no module claims selects nothing. `test-select` prints `full` when a path is unmapped, a selected module has no tests, or `agent-practice-sprawl.toml` changed. |
| Check runner | `agent_practice_sprawl.checks` | `measure.py`, `sources.py`, `compare.py`, `seeding.py`, `exceptions.py`, `unparsed.py` | Runs the measuring sources in parallel, follows renames, seeds new sections and compares with the baseline. |
| Config and baseline | `agent_practice_sprawl.core`, `.config` | `config.py`, `perf_config.py`, `baseline.py`, `findings.py`, `records.py`, `names.py`, `root.py` | Loads the TOML, reads and writes the baseline, and defines a finding. Everything else builds on this layer. |
| Tool readers | `agent_practice_sprawl.readers` | `tools.py`, `functions.py`, `duplication.py`, `graph.py`, `astgrep.py`, `history.py`, `gitcalls.py` | Runs one measuring tool each and parses its output. |
| Smells | `agent_practice_sprawl.smells` | `smells*.py`, `rules/smells/` | Counts the catalogue smells, such as swallowed exceptions and too many parameters. |
| Architecture inspections | `agent_practice_sprawl.inspect`, `.scope`, `.deadcode` | `architecture.py`, `scope*.py`, `dead*.py`, `apibreaks.py`, `literals.py` | Finds version pairs, shims, pass-throughs, dead code, API breaks and scope signals. |
| Boundaries and generated rules | `agent_practice_sprawl.edgecheck`, `.boundaries`, `.rulegen`, `.rulesguard` | `edgecheck/`, `boundaries/`, `rulegen/`, `rulesguard/` | Judges each import against the module charters and writes native rule files from them. |
| Plans, decision records, moves and init | `agent_practice_sprawl.plans`, `.adrs`, `.moves`, `.init` | `planlint.py`, `adrlint.py`, `moves.py`, `renames.py`, `proposal.py`, `scaffold.py`, `testmodules.py` | Lints plans and ADRs, traces file renames, and proposes the first config for `init`, including one `tests.<module>` per source module. |
| Diff size | `agent_practice_sprawl.diffsize` | `diffsize.py`, `since_pass.py` | Measures the branch diff and the change since the Stop hook's last pass. |
| Budget guard | `agent_practice_sprawl.budget_guard` | `budget_guard/` | Limits how far and how often a module budget may rise. |
| Anti-auto-growth guardrails | `agent_practice_sprawl.guardrails` | `guardrails/` | Enforces the no-weakening gate against `HEAD`, exception and acceptance caps, batch review, mandatory expiry dates, an optional expiring-window and near-ceiling radar, and un-overridable hard fail ceilings. |
| Reuse and licenses | `agent_practice_sprawl.reuse` | `reuse/` | Flags hand-written standard-library work and checks dependency licenses, with no network calls. |
| Library search | `agent_practice_sprawl.library_search` | `library_search/` | Searches package registries. It is the only package whose charter allows network calls. |
| Portfolio | `agent_practice_sprawl.portfolio`, `.portfolio_tools`, `.portfolio_reuse`, `.portfolio_deps` | `portfolio/` | Scans many repositories weekly for copies between them and known vulnerabilities. |
| Performance budgets | `agent_practice_sprawl.perf` | `perf*.py`, except `perf_config.py` | Runs the `[[perf]]` budgets. `check` never runs them, because they can be slow. |
| Shell scanning | `agent_practice_sprawl.shscan` | `shscan.py`, `shtree.py`, `shscan_cli.py` | Reads shell scripts with shfmt: what each one sources, defines and calls. The boundary checks and `sh-scan` use it. |
| Stop hook | `agent_practice_sprawl.hook` | `hook.py`, `install_gate.py` | Runs `check` for the agent plugin, decides whether to block a stop, and writes the Grok hook file. |

Outside the library, `hooks`, `rules`, `install` and `tools` are modules of their own. The tests are split into `tests.*` modules that mirror these, each claiming its test files through a `tests = [globs]` list.

The file names may move between groups as the package is refactored. The responsibilities stay the same. [Development](development.md) describes each file in more detail.

## What `check` does

`check` is a ratchet. A value in the baseline can fall on its own, but it rises only when someone accepts it. Each section of the baseline, such as `functions` or `clones`, maps an identity, such as `src/app/core.py::grade`, to a number.

![check flow](diagrams/check-flow.svg)

1. **Load.** The command refuses a config from an earlier release and asks for the rename in the [migration guide](cut-over.md). It exits 2 when there is no config at all.
2. **Measure.** The fast sources always run in parallel. `--full` adds the slow ones, such as history, ESLint, API breaks and dead code. A source that cannot run is reported as `tool-unavailable`, never as a pass, and its baseline sections stay as they were.
3. **Compare.** A new identity or a higher value is a finding. Its severity, `FAIL` or `WARN`, comes from the section and the config.
4. **Add the change checks.** These are plan-lint, adr-lint, the diff size, the budget guard and `config-change`. A `config-change` warning names every edit to the config or the baseline since `HEAD`.
5. **Save.** Without `--no-update`, lower values replace higher ones and sections seen for the first time are seeded. A regression is never written. Only `accept` writes a higher value.
6. **Exit.** The command exits 1 in enforce mode when any finding is a `FAIL`. With `--strict`, it also exits 1 when a fast source was unavailable. Otherwise it exits 0, so observe mode never blocks.

## What the Stop hook does

The Stop hook turns `check` into a gate at the end of an agent's turn. It runs only in a repository that holds the untracked marker `.claude/agent-practice-sprawl-gate.local`. A Grok Stop event sent while the session shuts down is ignored before any of these steps.

![Stop hook flow](diagrams/stop-hook-flow.svg)

The hook runs the repository's `just agent-practice-sprawl` recipe when the justfile has one. Otherwise it runs the bundled command. In enforce mode it blocks a failing stop once per working-tree state. The next stop with the same state goes through, and the failures are logged as unresolved. The hook always exits 0, so an error or a timeout cannot trap the agent.

Every run is appended to `reports.jsonl` in the hook state folder.

## What the installer does

`sh ./install.sh` installs the CLI, builds the plugin copy and registers it with each agent. Each step can stop the run with a clear message.

![install flow](diagrams/install-flow.svg)

The plugin copy always goes to the same path, so running the installer again from a newer checkout upgrades everything in place. [Installation](installation.md) gives the exact steps.
