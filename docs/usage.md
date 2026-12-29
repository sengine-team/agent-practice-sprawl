---
kind: reference
status: active
last_verified: 2026-12-12
---

# Use Agent Practice Sprawl in a repository

Run `agent-practice-sprawl init` once per repository, commit what it writes, then run `agent-practice-sprawl check --no-update` after each change. Each section below is one task. The output shown came from running these commands on a small Python repository with version 0.2.0. [Install the command](installation.md) first.

Ask the human owner to approve Sprawl decisions in an independent session. In a managed session,
follow the workflow's [verified delegation for the specific decision](checks.md#approval-authority-comes-from-the-calling-session).

## Agent Index

- **Kind:** reference
- **Status:** active
- **Read when:** setting up Agent Practice Sprawl in a repository, running checks, handling a finding, choosing observe or enforce mode, turning on the Stop hook, linting a plan, or running the portfolio scan.
- **Search terms:** agent-practice-sprawl, init, check, status, update, accept, baseline, observe, enforce, exit codes, Stop hook, opt-in marker, plan-lint, test-select, portfolio, scorecard, doc-sprawl, radar, sidecar, sidecar.toml, AGENT_PRACTICE_SIDECAR, audit, prune-accepted, just

## Adopt Sprawl in a repository

Run these from the repository root. Every command that works on one repository also takes `--root /path/to/repo`.

1. Write the config and the first baseline:

   ```console
   $ agent-practice-sprawl init
   wrote agent-practice-sprawl.toml and .agent-practice-sprawl/baseline.json in observe mode
   unavailable sources: none
   each module's charter lists what init detected; write its owns line
   ```

   `init` then prints a `just` recipe and a pre-commit hook you can copy, described [below](#add-an-optional-just-recipe). It sets each module's `budget_lines` to its current size plus 15%. Pass `--paths 'plugins/x/**'` to measure only part of a monorepo, as [Configuration](configuration.md#init-can-measure-part-of-a-monorepo) explains.

2. Review `agent-practice-sprawl.toml`. Check the `source` globs and the `[[module]]` list, and write one sentence in each module's `owns` line saying what that module is for.

3. Commit both files. Config changes are reported as `config-change` warnings until they are committed.

   ```sh
   git add agent-practice-sprawl.toml .agent-practice-sprawl
   git commit -m "Add agent-practice-sprawl limits and baseline"
   ```

4. Run the first check:

   ```console
   $ agent-practice-sprawl check --no-update
   FAIL hygiene missing AGENTS.md: hygiene item failed
   WARN graph-coverage python: 2 Python files not in any package; imports between them are not checked
   WARN no-charter src: owns is empty; record the module's one job in agent-practice-sprawl.toml
   INFO plan-lint: linted plans changed since 99cc411 (main)
   INFO unpushed-commits check skipped: no remote
   1 fail, 2 warn (observe: not blocking)
   ```

   A first check often reports setup gaps like these. Here, adding `AGENTS.md`, adding `src/app/__init__.py` and filling in `owns` cleared all three. Fix or accept them before you turn on enforce mode.

If a measuring tool is not available, `init` still writes both files and names the skipped sources. The first `check` that can run a skipped source seeds its sections. Slow sources need `check --full`.

## Run the daily check

Run `check --no-update` after each change. It reports findings and leaves the baseline alone.

```console
$ agent-practice-sprawl check --no-update
INFO plan-lint: linted plans changed since 52ec75c (main)
INFO unpushed-commits check skipped: no remote
0 fail, 0 warn (observe: not blocking)
```

| Option | Effect |
| --- | --- |
| `--no-update` | Report only. This is the default. |
| `--update` | Also do what `update` does. |
| `--full` | Also run the slow sources: history and co-change, ESLint, Rust and native boundaries, API breaks, dead code, dependency licenses and `vendor-or-clean-room`. |
| `--strict` | Exit 1 when a fast measuring tool is unavailable or times out, in any mode. Use it in CI. |
| `--format json` | Print the findings and the full measurement as JSON. |
| `--all-warnings` | Print every warning in text output. JSON already includes every finding. |
| `--verbose` | Print every warning and each source's runtime in text output. |

| `check` exit code | Meaning |
| --- | --- |
| `0` | The check found no blocking failures. Ordinary findings allow exit 0 in observe mode. |
| `1` | A failure blocked the check, or `--strict` found an unavailable fast source. The [no-weakening gate](configuration.md#no-weakening-gate) describes cases that block even in observe mode. |
| `2` | A config or usage error stopped the check, such as a missing config or an old config name. |

Finding lines use `SEVERITY kind identity: detail`. Text output shows every `FAIL` and up
to five `WARN` lines per kind by default. It gives a count when it omits warnings.
`INFO` lines are notes. The last line counts all findings and names the mode.
The [checks reference](checks.md) explains every kind.

The branch diff check writes temporary Git objects during measurement. To give a large
checkout more scratch space, set `TMPDIR` to an existing writable directory with room for
the snapshot. See [where Sprawl puts scratch files](checks.md#where-sprawl-puts-scratch-files).

## Handle a FAIL

A `FAIL` means a value went above its baseline or its limit. Fix it if you can. Accept it only when the team agrees the new value is right.

```console
$ agent-practice-sprawl check --no-update
FAIL functions src/app/core.py::grade: cyclomatic 16 (baseline none, limit 15)
FAIL module-budget src: 47 lines of budget 17
WARN smell-too-many-returns src/app/core.py::grade: 1 place (baseline none). Fix: Merge exit points or split the function.
INFO plan-lint: linted plans changed since 52ec75c (origin/HEAD)
INFO unpushed-commits check skipped: no upstream for demo
2 fail, 1 warn (observe: not blocking)
```

Work through each finding by its kind:

- **`functions`** names one function, here `grade` with cyclomatic complexity 16 against a limit of 15. Split or simplify it. If the team accepts the complexity, accept that one value with a reason, as in the next section.
- **`module-budget`** compares a module's lines with its `budget_lines`. It warns at 90% of the budget and fails above it. `accept` refuses this kind. Remove duplication, or move the work to the module that owns it. If the work belongs here, ask the accountable overseer to raise `budget_lines` in `agent-practice-sprawl.toml`. [Module budgets and ceilings](configuration.md#module-budgets-and-ceilings) explains the limits on raising it.
- **`smell-*`** counts places where a catalogue smell appears in a function. The `Fix:` text says what to do. Smells start as warnings.
- **`edges`**, **`boundary`** and other import findings mean an import crossed a module boundary. Remove the import, or record a dated exception as [Configuration](configuration.md#a-crossing-import-can-be-a-dated-exception) describes.
- **`hygiene`** means a required file or setting is missing, such as `AGENTS.md`. Add it.
- **`tool-unavailable`** means a measuring tool could not run. It is never a pass. Run `agent-practice-sprawl warm` with network access and check `uvx` and `npx`.
- **`config-change`** warns about every edit to the config or the baseline since `HEAD`, so a reviewer sees a raised limit. Commit the edit with the change it supports.

Rerun `check --no-update` after each fix.

## Accept a regression or record an improvement

Two commands write the baseline on purpose. `accept` lets selected values rise. `update` lowers values and
never raises one, warnings included: a module's public surface or cluster count that grew stays a warning until
someone accepts it. A section or a module the baseline has never held is recorded as it is now, with one line of
output each, because there is no earlier value to compare it with.

| Command | Writes | Use it when |
| --- | --- | --- |
| `accept <section> <identity> [<identity> ...] --reason '<at least 5 words>'` | The current values of the listed identities, with today's date and a shared reason | The team agrees these values can rise for the same reason. |
| `accept exceptions --reason '...'` | Every new `[[exception]]` entry. Only this section can omit the identity. | You are recording a batch of reviewed exceptions. |
| `update` | Lower values where the code improved, and newly seen sections | You fixed something and want to stop it slipping back. |
| `check --update` | The same as `update`, plus a report | You want both in one step. |

Accepting a function's complexity:

```console
$ agent-practice-sprawl accept functions 'src/app/core.py::grade' --reason 'short'
agent-practice-sprawl: error: the reason needs at least 5 words
$ agent-practice-sprawl accept functions 'src/app/core.py::grade' --reason 'Grade bands follow the published school table'
accepted functions src/app/core.py::grade: value 16, 2026-12-01, reason: Grade bands follow the published school table
```

To accept several edges together, pass each quoted edge identity as its own argument:

```console
agent-practice-sprawl accept edges 'app -> core : core/a.py' 'app -> core : core/b.py' --reason 'The app now uses both shared helpers'
```

`accept` runs the full measurement once per call, slow sources included. For `accept perf`, it runs the budgets that own the requested identities. If any requested identity is missing from the measurement, the whole batch fails before the baseline is written. The next check shows a `config-change` warning for each accepted value until you commit:

```console
WARN config-change baseline:functions/src/app/core.py::grade: none -> 16
```

Recording an improvement after `grade` dropped back to complexity 15:

```console
$ agent-practice-sprawl update
baseline tightened
```

`git diff .agent-practice-sprawl` shows the accepted entry for `grade` removed, because it is no longer over the limit. Review the baseline diff and commit it with the code.

## Choose observe or enforce mode

The `mode` key in the `[growth]` table decides whether a `FAIL` blocks.

| Mode | `check` with a `FAIL` | Stop hook with a `FAIL` |
| --- | --- | --- |
| `observe`, which `init` writes | Prints `(observe: not blocking)` and exits 0 | Prints a summary and lets the agent stop |
| `enforce` | Prints `(enforce: blocking)` and exits 1 | Blocks the stop once per working-tree state |

Start in observe mode. Switch when the team agrees on the limits and the check is clean:

```toml
[growth]
mode = "enforce"
```

The switch shows up as `WARN config-change growth.mode: "observe" -> "enforce"` until it is committed. `--strict` is separate from the mode: it makes an unavailable tool exit 1 in either mode.

## Gate an agent's turn with the Stop hook

The plugin's Stop hook runs `check` when an agent finishes a turn. It runs only in repositories that opt in with an untracked marker file:

```sh
mkdir -p .claude
touch .claude/agent-practice-sprawl-gate.local
echo '/.claude/agent-practice-sprawl-gate.local' >> "$(git rev-parse --git-path info/exclude)"
git check-ignore .claude/agent-practice-sprawl-gate.local
```

The last command prints the marker's path when Git ignores it. The hook refuses to run if the marker is tracked.

In enforce mode, a failing check blocks the agent's first stop and tells it what to fix:

```text
FAIL module-budget src: 47 lines of budget 20
1 fail, 0 warn (enforce: blocking).
accept cannot take a module-budget FAIL: simplify the change, or ask the accountable overseer to raise that module's budget_lines in agent-practice-sprawl.toml.
```

The message names the warnings log only when there are warnings. For other failing kinds it suggests `accept <section> <identity> --reason '<at least 5 words>'` instead.

A second stop with the same working tree goes through, and the hook logs the failures as unresolved:

```text
agent-practice-sprawl: 1 fail still unresolved after one block. See ~/.local/state/agent-practice-sprawl/docs-trial-0b8d680b/reports.jsonl
```

The hook skips the check when the tree has not changed since its last run. It runs a read-only check, so it never changes the baseline. The [agent plugin guide](agent-plugin.md) covers the time limit, the state folder and the generated-rules guard. [Architecture](architecture.md#what-the-stop-hook-does) shows the whole flow.

## Lint a plan before you build it

`plan-lint` checks plan files in `docs/**/plans/*.md` that changed on your branch. `check` runs the same lint, so a bad plan is also a `plan` finding. A plan needs a `## Complexity budget` table and a `## Library search` section.

```console
$ agent-practice-sprawl plan-lint
plan-lint: linted plans changed since f6dc491 (main)
docs/plans/2026-12-01-grading-export.md: missing "## Complexity budget"
docs/plans/2026-12-01-grading-export.md: missing "## Library search"
```

Copy these columns and rows. Count formats that independently maintained consumers rely on.

```markdown
## Complexity budget

| Item | Budget | Planned | Over by | Reason |
| --- | --- | --- | --- | --- |
| New modules or packages | 6 | 0 | 0 | |
| New external services or daemons | 0 | 0 | 0 | |
| New protocols or wire formats (shared contracts only) | 0 | 0 | 0 | Internal report JSON and saved overrides stay within the tool. |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | |
| New lines | 40 | 25 | 0 | |

## Library search

not needed: the standard library csv module covers this.
```

With both sections in place, `plan-lint` prints only its note and exits 0. It exits 1 when any problem remains, in either mode. A row over budget needs a reason of at least five words and a dated approval line from the owner or a [delegated overseer](checks.md#approval-authority-comes-from-the-calling-session). `--all` lints every plan, not only changed ones. The [checks reference](checks.md#plans-are-linted-for-a-complexity-budget-and-a-library-search) lists every rule.

For a plan with a `## Units` table, list each affected Python test module in the unit's
`modules` cell or name the individual test files in its `check` cell. Include a
`## Module budgets` row for each listed `tests.*` module already at its line budget.

## Scan many repositories with portfolio

`portfolio` looks across all your repositories for code copied between them, helper functions repeated in three or more, copied third-party files and known vulnerabilities. It writes a report and proposes changes. It changes no repository.

1. List the folders that hold your repositories in `~/.config/agent-practice-sprawl/portfolio.toml`:

   ```toml
   roots = ["~/projects"]
   exclude = []
   vulnerability_lookup = true
   ```

   Every Git repository directly under a root with a commit in the last 60 days is scanned. `exclude` names folders to leave out. `vulnerability_lookup` is optional and `true` by default.

2. Run it, ideally once a week:

   ```console
   $ agent-practice-sprawl portfolio
   # Portfolio report, 2026-12-01

   1 repos scanned. 0 proposals, 0 watching, 0 tool-unavailable items. Nothing here has been acted on.
   ...
   ```

The report also goes to `~/.local/state/agent-practice-sprawl/portfolio/<date>.md`, with a `<date>.json` snapshot beside it. `--format json` prints the snapshot instead, `--config` reads another config file, and `--date YYYY-MM-DD` sets the report date. The vulnerability lookup sends the package names and versions in lockfiles to osv.dev. Set `vulnerability_lookup = false` to turn it off: `osv-scanner` is not started, no lockfile is copied for it, and the report says the lookup is off. That says nothing about whether your packages have known vulnerabilities. The setting covers only this lookup. The scorecard runs `measure` in each repository that has a charter, which runs that repository's `[[boundary]]` commands, and those can send data anywhere. On Windows, run `portfolio` in WSL.

### Read the scorecard

The report ends with a scorecard: one row for each scanned repository that has an `agent-practice-sprawl.toml`. The snapshot holds the same rows under `scorecard`. A dash means the value is unknown.

| Column | What it shows |
| --- | --- |
| Mode | `enforce` or `observe`. An observe repository can have failures and still pass. |
| Outside graph, Graph coverage % | Source files whose imports Sprawl cannot see, and the share it can see. |
| Sources not run | The fast sources that were unavailable when the scan ran `measure` with a 180 s budget. `check` allows 20 s by default, so `check --strict` can also fail on a slower source that is not listed here. |
| Seeded debt, Weekly change | Baseline entries plus dated exceptions, and the difference from the last earlier week. Lines below the table name each repository whose debt did not fall and each whose change is unknown. |
| Largest module, Median module | Source lines, without tests. Modules with no source are left out. |
| Largest test module | The most test lines in one module. A dash means some test lines belong to no module. |
| Max fan-in, Max fan-out | The most charter modules that import one module, and the most that one module imports, tests excluded. |
| Claimed test lines % | Test lines that belong to a named module, not to the catch-all `tests` module. |
| Selective runs % | This week's `just test-changed` runs that ran selected tests instead of the full suite. Runs that needed no tests (`none`) are left out. |
| CI baseline ms | The committed mean of the `[[perf]]` wall budget that runs `just ci`. |
| CI mean ms, CI variance ms², CI samples | This week's timed `just ci` runs, taken by `agent-practice-sprawl perf`. They can come from any branch or worktree. |

The weekly runs and times are kept outside the repository, under `~/.local/state/agent-practice-sprawl/scorecard/`. Worktrees of a repository add to the same record only when `agent-practice-sprawl.toml` is at the repository root.

The table leaves out other `[[perf]]` baselines, because their units differ. The snapshot lists them all under `perf_values` in each row.

## Preview Markdown cleanup

Run `agent-practice-sprawl doc-sprawl` to list Markdown files and flag empty files and exact duplicates. Run `agent-practice-sprawl doc-sprawl --agent-practice-docs` to delegate a JSON dry run to Agent Practice Docs. The repository needs `agent-practice-docs.toml` and the `agent-practice-docs` command on PATH. Both previews leave the files in place. If the delegated preview reports a symlink error, run plain `agent-practice-sprawl doc-sprawl` for the local inventory.

## Add an optional `just` recipe

If the repository uses `just`, copy the recipe printed by `init` into its justfile. Each contributor and CI runner needs `agent-practice-sprawl` on `PATH`. If an older recipe contains an absolute checkout path, replace that command with the one below. The pre-commit hook and the [Stop hook](agent-plugin.md) both call the same recipe.

```just
agent-practice-sprawl *ARGS:
    agent-practice-sprawl check {{ ARGS }}
```

```bash
just agent-practice-sprawl --no-update
```

## Other commands

`agent-practice-sprawl --help` lists every command, and `<command> --help` lists its options.

| Command | What it does |
| --- | --- |
| `audit [--format json] [--top N]` | Read-only. Compares the repository with per-language base standards for function complexity, length and parameters, module lines and decisions, and files per folder. It lists configured limits that are looser than or missing from those standards, and import hotspots. Generated test files count as tests here, as they do in `check`, so their imports add nothing to a hotspot. `--top` caps each list, default 10. It writes no files and always exits 0. |
| `prune-accepted --section SECTION [--section SECTION] [--dry-run]` | Removes accepted rows that the current measurement no longer finds. `SECTION` is `smell-cognitive-complexity` or `smell-suppression`; repeat `--section` for both. It needs a clean app checkout, a complete smell measurement with no unparsed paths, and baseline identity history it can verify, so commit or finish pending renames first. It keeps every other entry in `baseline.json` byte for byte and prints each removed row. `--dry-run` prints the rows without writing. Commit the baseline diff. |
| `status [--format json]` | Prints the resolved `app_root`, `state_root`, sidecar resolution source, config mode, and baseline summary without writing files. |
| `measure --json` | Prints the full measurement, for example to see which module gained lines after you add a folder. |
| `warm` | Downloads the parser grammars once for offline use. |
| `exceptions [--propose --reason '...']` | Lists the `[[exception]]` entries, or prints one for each new crossing import. |
| `rules generate` | Writes the native boundary rule files from the module charters. |
| `adr-lint` | Lints decision records in `docs/adr/`. |
| `perf` | Runs the `[[perf]]` budgets and ratchets them. `check` never runs them. |
| `library-search` | Searches package registries for a library before you write one. See [Checks](checks.md#reuse-a-library-before-writing-one-and-check-its-license-first). |
| `test-select --base REV` | Prints the test globs for `git diff --name-only REV`, using each changed module's `tests` and one hop of `consumers`. A changed test file keeps its module's consumers. In every format, a changed or removed non-source Python file also adds the test files that import it, at any depth, and their modules. That search reads plain `import` statements, so it only adds tests. A path that no module claims and `[growth] untested` matches selects nothing; when that is every changed path, `--format pytest` prints `none`, which is not a pytest path. A recipe that passes the output to pytest must handle `none` before the repository adds `untested`: run no tests, only the docs check and `check --strict`. Prints `full` and a reason when any other path matches no module, a selected module has no `tests`, or `agent-practice-sprawl.toml` changed. This does not replace `just ci`. |
| `sh-scan` | Lists each shell script's sources, functions and calls. |
| `radar [repo...]` | Warns about exceptions and accepted regressions that expire within the window, and about modules above 90% of a hard line ceiling. `--format json` prints a summary another tool can scan. |

## Use a sidecar for an unowned repository

To measure an upstream repository without writing files into its working tree, keep `agent-practice-sprawl.toml`, `.agent-practice-sprawl/`, plans, ADRs, and `.claude/agent-practice-sprawl-gate.local` in a separate sidecar directory. Sprawl resolves the sidecar in four tiers:

1. `--sidecar <dir>` or `AGENT_PRACTICE_SIDECAR`.
2. `<git-common-dir>/info/agent-practice-sidecar` inside the upstream repository, resolved through `git rev-parse --git-common-dir` so linked git worktrees inherit it while `git status` stays empty.
3. `sidecar.toml` containing `app_root = "<path>"` when invoked from inside the sidecar directory.
4. Optional `[sidecars.*]` entries in `~/.config/agent-ops/config.toml` when present.

Commands and the Stop hook produce the same results whether run from the upstream checkout or the sidecar directory, and leave `git -C <upstream> status --porcelain` empty. See [Sidecar Sprawl parity](features/sidecar.md).

## Upgrade the installed CLI

Update your Agent Practice Sprawl checkout and run `sh ./install.sh` again, as [Installation](installation.md#upgrade) describes. Follow the [migration guide](cut-over.md) to move an existing configuration and baseline from an earlier release.
