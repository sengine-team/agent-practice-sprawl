---
name: agent-practice-sprawl
description: Use when planning or checking changes in a repo with agent-practice-sprawl.toml, interpreting Agent Practice Sprawl findings, or setting up growth limits.
---

# Keep a repo's growth inside its declared limits

`agent-practice-sprawl` compares a repo with the limits in its `agent-practice-sprawl.toml` and the values in
`.agent-practice-sprawl/baseline.json`. A regression is new growth past those limits. Fix it, or accept it
with the accountable overseer's approved reason. Never edit the baseline or `agent-practice-sprawl.toml` by hand to
make a finding go away: the check reports both edits as `config-change` warnings.

## Use the approval authority supplied by the session

In an independent session, the human owner approves Sprawl decisions. In a managed session,
use the overseer the workflow authorizes. An owning division lead needs verified delegation
for the decision and a verified expert opinion. Record the delegation, opinion and approval
with the change. If the evidence is missing, ask the owner. Spending, production releases,
destructive actions and external communications still require separate owner approval.

For plan overages, redesign approvals, weakening approvals and large batch accepts, the calling workflow exports
`AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT` before launching `plan-lint`, `accept`, `check` or the Stop hook.
Use one exact grant per line: `plan-budget:<repo-relative-plan-path>=<overseer-id>`,
`redesign:<module>=<overseer-id>`, `limit-weakening:<digest|key>=<overseer-id>`, or
`batch-accept:<section>=<overseer-id>`. Leave the variable unset
in independent sessions. Sprawl uses the supplied grants and never infers authority from the
checkout, Git author or repository metadata.

Write the applicable approval line outside code fences.

- `Owner approved over-budget items: <YYYY-MM-DD>: "<quote>"`
- `Overseer approved over-budget items: <id>: <YYYY-MM-DD>: "<quote>"`
- `Owner approved redesign of <module>: <YYYY-MM-DD>: "<quote>"`
- `Overseer approved redesign of <module>: <id>: <YYYY-MM-DD>: "<quote>"`

## Run the command

Two forms. Use the first until the console script is installed. Use the second after that.

- Checkout or plugin tree: `<plugin root>/scripts/agent-practice-sprawl`. The plugin root is two folders
  above this skill's folder. The examples below write that path as
  `/abs/plugin/root/scripts/agent-practice-sprawl`.
- Installed command: `agent-practice-sprawl` on `PATH`. `sh ./install.sh`, run from a checkout of a release
  tag or a tested commit, installs it with uv. Never install from a git worktree. The same
  arguments follow the name.

Every command takes `--root PATH` (default: current folder) and `--sidecar DIR` (override sidecar config/state directory).

Use `check --all-warnings` to expand the text warning summary. `--verbose`
also prints source runtimes. JSON output always includes every finding.

| Command | What it does |
| --- | --- |
| `agent-practice-sprawl init` | Writes `agent-practice-sprawl.toml` in observe mode with `dup_min_lines = 8` (the smallest copied block counted; the built-in default is 12 when the key is absent) and a first baseline, measured with the slow sources too. A slow source that fails or is skipped does not stop init; the first `check --full` seeds its section. Each module's budget is its current size plus 15%, including `unassigned`. Test files get their own shared `tests` module, which comes first; a module's `tests` key can claim its own tests later. Every other module gets a charter with `owns = ""` and the capabilities and consumers init detected. It prints a justfile recipe and a pre-commit hook to add, then the commands to commit `agent-practice-sprawl.toml` and `.agent-practice-sprawl/`. It refuses to overwrite an existing `agent-practice-sprawl.toml`. When a fast source that owns sections, or a smell producer, cannot run, init still writes the config and the baseline of every other source, names that source as not seeded, and exits 0. The first `check` that can run it seeds its sections. A slow source is unchanged: the first `check --full` seeds its section. `--paths GLOB...` measures only those folders: each glob is a folder, a glob of folders such as `plugins/*`, or ends in `/**`, such as `plugins/x/**`, and the written `source` and `tests` globs stay inside them. A glob another one covers is dropped; nested folders, such as `plugins/**` with `plugins/x/**`, are an error. Modules: one per first-level folder (under `--paths`, named `<folder>-<subfolder>`, such as `x-hooks`), plus one each for a Python package, its subpackages (`pkg.sub`) and `hooks/` folders inside it, when they hold 3 or more source files. Smaller ones stay in the module around them, and a folder left with fewer than 3 files of its own goes to its largest inner module. Module order matters: a file counts in the first module whose paths match. `tests` comes first and overlaps the others on purpose; each other module takes `<folder>/**` and comes before the module around it, so a folder added later counts there, not in `unassigned`. |
| `agent-practice-sprawl check` | Measures the repo and compares it with the baseline without modifying `.agent-practice-sprawl/baseline.json` (read-only by default). Pass `--update` to tighten improved values and seed new sections/modules in place; `--no-update` is kept as a backwards-compatible no-op (passing both `--update` and `--no-update` is an error). `--format json` prints `{"findings": [...], "measurement": {...}}`. `--full` also runs the slow sources: co-change and the architecture history smells (`arch-history`) from git history, ESLint smells, public API breaks (`api-break`), and dead code and unused dependencies (`dead-code`). When the history is too short or shallow, an `INFO` line says co-change and the history smells were skipped and their baseline entries stay. When reading the history times out, `history` is a `tool-unavailable` warning and so are `cochange` and `arch-history`, with the reason `needs history`; their entries stay. `--verbose` also prints each source's runtime (text format; JSON always has `measurement.runtimes`). `--strict` exits 1, in any mode, when a fast source is unavailable or timed out, and prints `strict: sources unavailable: <name> (<reason>)` on stderr; use it in a gate such as `make test`, which would otherwise pass with a tool missing. Without it nothing changes, and the Stop hook never uses it. |
| `agent-practice-sprawl update` | Tightens and seeds `.agent-practice-sprawl/baseline.json` in place. It never raises a value. |
| `agent-practice-sprawl accept SECTION IDENTITY --reason '...'` | Raises one baseline entry to its current value and records the reason and date. |
| `agent-practice-sprawl plan-lint [--all]` | Lints plan files (`[plans] globs`, default `docs/**/plans/*.md`) that differ from `HEAD`, are untracked, or were added or changed in commits on the branch since its merge base with the base branch (the same base `diff-size` uses); `--all` lints every plan. It says which base it used (`plan-lint: linted plans changed since <sha> (<base>)`, on stderr for `plan-lint`, an INFO line in `check`). A stale `origin/HEAD` lints old plans as branch changes, so set `[growth] base`. A plan renamed on the branch is linted under its new name; a deleted one is not. With no base branch found it lints only what differs from `HEAD` and says so; when git takes over 5 s in all it lints nothing, says to run `--all`, and `check` shows a `plan plan-lint` warning so the run never reads as a pass. `--all` looks up no base. `check` finds the merge base once for `diff-size` and plan-lint. Prints one `<plan>: <problem>` line per problem and exits 1 when any exists, in any mode. `check` runs the same lint. See [when terminal plans skip test impact and module budgets](https://github.com/sengine-team/agent-practice-sprawl/blob/master/docs/checks.md#terminal-plans-can-skip-test-impact-and-module-budgets). |
| `agent-practice-sprawl adr-lint` | Lints decision records in `docs/adr/` (`NNNN-kebab-title.md`, unique numbers, `status` and `date` front matter). Prints one `<record>: <problem>` line per problem and exits 1 when any exists, in any mode. `check` runs the same lint whenever `docs/adr/` exists. |
| `agent-practice-sprawl warm` | Downloads the tree-sitter grammars the architecture checks read into the local cache, so later checks work offline. Run it once after installing, with network access. A check that finds a grammar missing gives a `tool-unavailable` warning that names this command. |
| `agent-practice-sprawl library-search --terms '...' --out FILE` | Searches PyPI, npm and crates.io for a library before you build one and writes a candidate report. The only command that sends repo-derived text (the search terms) over the network; see "Check licenses and look for a library before building". |
| `agent-practice-sprawl rules generate [--diff] [--charters FILE]` | Writes the native boundary rule files into `.agent-practice-sprawl/rules/` from the charters: `importlinter.ini`, `dependency-cruiser.cjs` and `deny/<crate>.toml`. `--diff` prints the change and writes nothing. `--charters` reads a proposed charter file instead of `agent-practice-sprawl.toml`. A module without `may_import` gets no rules. |
| `agent-practice-sprawl sh-scan [--json] [PATH...]` | Lists what each shell script sources, the functions it defines with their byte ranges, and the commands it calls, read from `shfmt --to-json` (`-ln posix` for an `sh` or `dash` `#!` line). A `source` or `.` with a literal path, or with a `# shellcheck source=` directive above it, resolves from the repo root; any other prints `<path>:<line>: warning: unresolved source <text>`. A script shfmt cannot parse prints a warning. With no paths it scans every listed `.sh` or `.bash` file and every file with no suffix and a shell `#!` line. A missing `shfmt` prints `tool-unavailable` and exits 2. |
| `agent-practice-sprawl measure --json` | Prints the raw measurement. It reads no baseline, so `module-cluster` and `module-surface` show the measured values, not the held values `check` compares. |
| `agent-practice-sprawl status [--format json]` | Prints the resolved `app_root`, `state_root`, sidecar resolution source, config mode, and baseline summary without writing files. |
| `agent-practice-sprawl split-check [--format json]` | Verifies net-negative or budget-preserving `[[module]]` splits against `HEAD` and reports verified split totals versus blocked raises, path drops, hidden unassigned growth, or limit weakenings. |

### Use a sidecar for an unowned repository

Keep `agent-practice-sprawl.toml`, `.agent-practice-sprawl/`, plans, ADRs, and `.claude/agent-practice-sprawl-gate.local` inside a companion sidecar directory while scanning source files in `app_root`. Sprawl resolves `(app_root, state_root)` with the unified 4-tier contract:

1. Explicit `--sidecar <dir>` flag or `AGENT_PRACTICE_SIDECAR` environment variable.
2. Local-only pointer file `<git-common-dir>/info/agent-practice-sidecar` inside the upstream repo (resolved via `git rev-parse --git-common-dir`, so linked git worktrees inherit it and `git status` stays empty).
3. Sidecar-side `sidecar.toml` with `app_root = "<path>"` when invoked from inside the sidecar directory.
4. Optional fallback to `[sidecars.*]` in `~/.config/agent-ops/config.toml` if present.

Running `status`, `check`, or the Stop hook from either the upstream repo or the sidecar directory produces identical results and leaves `git -C <upstream> status --porcelain` empty.

### Set tool timeouts and scratch storage

Use `[graph] timeout_seconds` to give grimp or dependency-cruiser more time per invocation.
The default is 15 seconds. Use `[reuse] timeout_seconds` to give the reuse check a longer deadline.
The Stop hook still caps the whole check at 30 seconds.

For temporary Git objects, Sprawl tries a writable `TMPDIR` other than `/tmp`, then
the `path` and `fallback_paths` under `[disk_scratch]` in
`${XDG_CONFIG_HOME:-~/.config}/agent-practice/host.toml`, then Python's system temporary directory.
The Stop hook gives its check a private `TMPDIR` and removes it after a timeout.

## Hand budget findings back to the planner

Read the target repo's `agent-practice-sprawl.toml`. Check whether
`.agent-practice-sprawl/baseline.json` exists and is tracked.
Report the configured mode (`observe` by default) and baseline status. A missing baseline
means there is no recorded comparison. Use the repo's existing budgets and charters when
reviewing the plan.

When Agent Practice Architecture is available, use its `scope-budget` skill for design choices and
`design-module-boundaries` skill for ownership changes. With Agent Practice Sprawl alone, use the
repo's charters and the same plan format. Put these sections in the active plan and replace
the example counts with your estimates:

```markdown
## Complexity budget

| Item | Budget | Planned | Over by | Reason |
|---|---|---|---|---|
| New modules or packages | 6 | 0 | 0 | |
| New external services or daemons | 0 | 0 | 0 | |
| New protocols or wire formats (shared contracts only) | 0 | 0 | 0 | Internal report JSON and saved overrides stay within the tool. |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | |
| New lines, estimated | unset | 25 | 0 | |

## Library search

not needed: the plan only edits existing command documentation
```

Use the agreed line limit if there is one. The new-modules limit is `[plans] new_modules`
(default 6), whatever the budget column says. Count only modules or packages the plan creates
in code: regrouping existing files into `[[module]]` entries in `agent-practice-sprawl.toml`,
such as a module split, is not a new module.

Count a new protocol or wire format when an independently maintained consumer must rely on it.
For example, count a JSON export that another tool reads, even if both tools live in one repo.
Leave internal report JSON and saved overrides out of this row when the same tool owns both the
format and its consumers. Versioning an internal file does not change its classification. Describe
the files in the plan and include their implementation in the applicable scope estimates.

Link the search report when a search is needed.
Give a reason of at least five words for each overage. Record approval only when you have
the approver's actual words.

Check that the plan path matches `[plans] globs` (default
`docs/**/plans/*.md`), then run `agent-practice-sprawl plan-lint --root <repo>`. Use `--all` when the plan could
fall outside the changed-plan selection. Confirm the plan is in scope and read any selection
or timeout note before reporting a pass. If you cannot run the lint, record it as pending.
Return the plan path, lint findings, proposed charter and `budget_lines` changes, and any
approval needed to the active planner.

### Should two repositories share their scratch scripts?

Agent Practice Builds and Agent Practice Architecture both provide
`scripts/with-build-scratch` and `scripts/clean-build-scratch`. Their test and
cleanup recipes use those commands as a pair. The Builds guide in
`docs/manual.md` tells adopters to copy both. Could one repository adopt the
other's cleaner while it still has directories created by its own wrapper?

Run this block from the Sprawl checkout with `agent-practice-architecture` and
`agent-practice-builds` checked out beside it. It exercises the scripts in
those working trees. Use Linux with Bash, POSIX sh, util-linux `flock`,
`cmp`, GNU coreutils and `/dev/fd`. The account running the example needs
a writable temporary directory on a filesystem that supports directory locks.

```sh
(
    set -eu
    for project in architecture builds; do
        for script in with-build-scratch clean-build-scratch; do
            path="../agent-practice-$project/scripts/$script"
            test -x "$path" || { echo "Missing executable: $path" >&2; exit 1; }
        done
    done
    BUILD_SCRATCH_ROOT=$(mktemp -d)
    export BUILD_SCRATCH_ROOT
    for project in architecture builds; do
        other=architecture
        if [ "$project" = architecture ]; then other=builds; fi
        prefix="agent-practice-$project"
        run=$("../$prefix/scripts/with-build-scratch" sh -c 'printf "%s\n" "$TMPDIR"')
        test -d "$run"
        "../agent-practice-$other/scripts/clean-build-scratch" "$prefix"
        test -d "$run"
        printf '%s run retained by %s cleaner\n' "$project" "$other"
        "../$prefix/scripts/clean-build-scratch" "$prefix"
        test ! -e "$run"
        printf '%s run removed by %s cleaner\n' "$project" "$project"
    done
    rmdir "$BUILD_SCRATCH_ROOT"
)
```

Each child exits before cleanup, so the run is idle. Both cleaners receive the
producer's prefix. A successful exercise prints four results and removes the
empty scratch root. If a filesystem assertion fails, the block exits nonzero.

| Directory created by | Architecture cleaner | Builds cleaner |
| --- | --- | --- |
| Architecture wrapper | Removed | Retained |
| Builds wrapper | Retained | Removed |

Architecture marks a directory with an empty `.build-scratch-run` file. Builds
writes the project name into `.build-scratch-project` and checks its contents.
All four cleanup calls exit successfully. Check whether the directory survives
to distinguish a cleanup from a skip.

Keep each pair together. That leaves two implementations to maintain, but each
checkout can reclaim its existing runs independently. A plan to share the
scripts needs a decision about who cleans directories created before the switch.
Exercise those directories with the proposed cleaner before accepting the
change. Check the lint warnings for any skipped module-budget checks. The
directory check supplies the evidence for this design choice.

## Verify implementation without updating the baseline

Run the repo's required checks. For a direct Agent Practice Sprawl gate, run
`agent-practice-sprawl check --root <repo> --strict`. Use the checkout or plugin command above
when the console script is unavailable. Read the findings and the exit status together:

- `plan-lint` exits 1 for plan problems in either mode. In `check`, those same findings
  block in enforce mode. Observe mode still reports growth and plan findings.
- `check --strict` exits 1 in either mode if a fast source is unavailable or times out.
  Report the source and reason as an incomplete required check. Exit 2 signals a configuration
  or usage error.
- Report missing optional plugins and unavailable full-only sources separately. An unavailable
  source leaves its sections unjudged. If the project requires that source, report the required
  verification as incomplete even if Agent Practice Sprawl exits 0.

Return the commands and exit statuses, mode and baseline status, findings, and checks still
pending to the planner. With Agent Practice Sprawl alone, report them in the active task.

## Migrate an existing repository

A repository set up by an earlier release has `sprawl.toml`, `growth.toml` or
`agentic-sprawl.toml`, with its baseline in `.sprawl/`, `.growth/` or `.agentic-sprawl/`. Every
command that reads the config exits 2 there until the files are renamed, and `init` refuses to
write. Do not run `init` to get past it: it would replace the tuned limits.

Rename the config to `agent-practice-sprawl.toml` and the folder to `.agent-practice-sprawl/` with
`git mv`, and commit both as a pure rename with the content unchanged. `check` then follows the
baseline's history past that rename, so earlier file moves keep their findings. Follow the
migration guide, `docs/cut-over.md` in the Agent Practice Sprawl repository, for every path and
command. The plugin's [README](../../README.md#upgrade-an-existing-installation) links to it.

## Read each finding kind

Each finding line reads `SEVERITY kind identity: detail`.

| Kind | Severity | Meaning | Usual fix |
| --- | --- | --- | --- |
| `functions` | fail | A function's cyclomatic complexity is above the limit (default 15) and above its baseline. | Split the function or simplify its branches. |
| `clones` | fail | A pair of files shares more copied lines than its baseline. Blocks count from `dup_min_lines` (init proposes 8, built-in default 12) and 50 tokens. | Extract the shared code. |
| `edges` | fail | A new import crosses from one module to another. | Route through an existing edge, or move the code. |
| `exceptions` | fail | An `[[exception]]`, named by its edge, that the baseline does not have yet. A first check never seeds them, and swapping a stale exception for a new edge fails too. | Remove it, or have the accountable overseer accept every new one: `agent-practice-sprawl accept exceptions --reason '...'`. |
| `exception` | warn | An `[[exception]]` names an import that no longer exists. | Remove that entry from `agent-practice-sprawl.toml`. |
| `module-budget` | fail by default over budget, warn at 90% | A module's source lines, plus the test lines it counts, are over, or near, `budget_lines`. | Remove unneeded source code or move it to the right module. For tests, [split along source boundaries](#split-files-and-modules-along-existing-boundaries). Raise a budget only when the accountable overseer approves. |
| `module-ceiling` | fail past 4,000, warn past 2,500 | A module has over 2,500 source lines (tests excluded), which only warns, or over 4,000 with no valid sign-off, which fails. A valid sign-off silences both. | Split the module. With the accountable overseer's approval, add `ceiling_signoff = { date = 2026-11-24, reason = "<5+ words>", expires = 2026-12-24 }` to its `[[module]]` table; the day after `expires` (optional) the sign-off lapses and the module fails again. |
| `redesign-due` | fail by default, warn for `history` | A module's `budget_lines` was raised twice within 30 days (a split whose cuts cover its increases is not a raise, and a raise that a later change, committed or in the working tree, takes back to its old limit or below does not count), only modules in the current config are judged, and no plan holds an authorized redesign approval dated on or after the second raise. A malformed approval line fails on its plan. The `history` warning means git was missing, slow or shallow. | Redesign the module. Record only a verified decision in the approver's words. |
| `redesign-approval` | warn | A plan has an approval line that is not in the branch base. | Review the approval and its scope. |
| `rejected` | fail | A file matches a `[[rejected]]` entry, a rejected feature. | Remove it. The entry's `decision` says why. |
| `boundary` | fail | A `[[boundary]]` command failed, timed out or was not found. | Fix what the command checks. |
| `boundary` | fail by default. An unresolved shell source always warns | An import breaks the importing module's `may_import`, `public`, `external` or `layer`; a native tool in `check --full` reports a break, cycle or orphan; or a shell `source` cannot be resolved. The detail names the module and quotes its `owns`. | Change the import. For an unresolved source, add a `# shellcheck source=` directive above it. If the design needs the import, ask the accountable overseer to change the charter. Never add a charter exception yourself. |
| `boundary-exception` | warn until promoted | A charter `exceptions` entry has expired, or matches no import. | Remove a stale entry. An expired one means the import must go, or the accountable overseer renews it. |
| `charter-mismatch` | warn until promoted; an overlap always fails | A module's `consumers` and the other modules' `may_import` lists disagree. A target with no `consumers` list, an importer with no `may_import`, and the `app` consumer are not compared. Identity `overlap a, b` means two modules' `paths` match the same file. Overlaps are judged only for modules that set an import key, never with `tests` or `unassigned`, and not when the module listed first sits inside the later one, since the first match decides. | Ask the accountable overseer which side is right. |
| `charter-empty` | warn until promoted | A module that sets an import key has `paths` that match no files. | Ask the accountable overseer to fix or remove the module. |
| `rules-stale` | warn until promoted, `check --full` only | A file under `.agent-practice-sprawl/rules/` differs from what `agent-practice-sprawl rules generate` writes. | Run `agent-practice-sprawl rules generate`. Never edit the file. |
| `hygiene` | fail | A `[hygiene]` item failed: a required file is missing, pytest has no timeout, or too many commits are unpushed. | Do what the detail says. |
| `folder-sprawl` | warn | A folder directly holds more than `[hygiene] max_files_per_dir` files of any kind (default 25; 0 disables it), or a top-level folder that does not start with `.` is missing from `[hygiene] allowed_top_dirs` when that list is set. Raising or zeroing `max_files_per_dir` counts as weakening the config. | Group the files into subfolders, or move the top-level folder under an allowed one. |
| `large-file` | warn | A source file is above `warn_lines` (default 800), or a test file is above `test_warn_lines` (default 2000). The detail names the limit, and says `test file` for a test. | Split it when you next change it. Split a test file by the module it tests. |
| `wide-folder` | warn | A folder directly holds more than `folder_warn_files` source files (default 20) or `test_folder_warn_files` test files (default 40). Set either limit to 0 to disable that count. | Group related files into subfolders. |
| `large-module` | warn | A module has more than `module_warn_lines` (default 2000) source lines, or more than that in test lines. The two are counted apart, and `unassigned` is skipped. It is a size signal apart from the budget. | Split the module into smaller modules, as the source was split, and move its tests into matching `tests.<module>` modules. |
| `graph-coverage` | warn | Some Python files are in no package and not listed in `[graph] loose`, so imports between them are not checked. | Add an `__init__.py` to make a package, add a `[graph] python_roots` entry, or list the files in `[graph] loose`. |
| `tool-unavailable` | warn | A measuring tool failed, so its sections were not judged this run. It is never a pass. | Check network access or the tool command. |
| `module-capability` | fail by default | A module imports a new kind of code: subprocess, network, database, ui, llm, crypto, system-bus or browser. The charter's `capabilities` does not list it. | Move the import to the module whose job it is. |
| `module-consumer` | warn | A module that the charter's `consumers` does not list starts importing this one. | Import through a module that already consumes it, or move the code. |
| `module-cluster` | warn | The module's Python and TypeScript files hold more groups of 3 or more files that do not import each other than the baseline records, and more than one. An `__init__.py` that is empty or holds only a docstring, comments, `__all__` or `from __future__` lines is left out of the count and the ratio. | Split the module along those groups. |
| `module-surface` | warn | The module's exports, routes, CLI commands or Rust `pub` items grew more than 30%, or a new kind appeared, such as the first route. | Keep new entry points in the module whose job they serve. |
| `module-prefixes` | warn | One folder in the module holds 2 or more groups of at least 3 files with the same name prefix, such as `load_*` and `save_*`, that do not import each other. | Make each group its own module. |
| `linked-prefix-group` | warn | A file in one prefix group imports a file in another group within the same module. Both groups get a warning, even across folders. This warning adds no scope points. | Review the import links before splitting the groups. |
| `module-cochange` | warn | Two files in different modules changed together in 5 or more commits, with a coupling of 30% or more. Only `check --full` measures this. | Move the code that changes together into one module. |
| `refactor-due` | fail in enforce, warn in observe | The module's new scope findings in this run score 3 or more. Each kind of signal scores once per module, however many items are new: capability 2, clusters 2, consumer 1, public surface 1, prefix groups 1, co-change 1. Clusters also score while 5 or more files form more than 0.2 groups per file. The detail lists what scored. | Stop adding to the module. Use refactor-into-modules, or ask the accountable overseer to widen the charter. |
| `no-charter` | warn | The module's `owns` is empty. `tests` and `unassigned` never get this. | Ask the accountable overseer what the module is for, and write it in `owns`. |
| `baseline` | warn | A section had no baseline yet, such as one added by a plugin update, so `check` or `update` seeded it from the current values. Or, as `baseline graph`, a plugin update changed which Python packages the graph reads, so the graph sections were re-seeded. It appears once. | Nothing; commit `.agent-practice-sprawl/`. |
| `scope` | warn | A module is new in `agent-practice-sprawl.toml`, so its scope values were seeded and it is not judged this run. It appears once. The detail lists the scope signals it shows on this first check (clusters, capabilities and consumers outside its charter, prefix groups), their score, and that `refactor-due` starts at 3. | Nothing fails now; act on any signals listed before the next check judges the module. |
| `moves` | warn | `moves renames`: git skipped inexact rename detection since the baseline's commit because too many files changed, so a moved file with edits may show as new. | Raise git's `diff.renameLimit`. |
| `smell-<id>` | warn until promoted | A code smell from `rules/smells/catalogue.toml` has a new place, or more places than the baseline, under `<path>::<function>` (`<module>` for top-level code). The detail ends with the catalogue's fix. | Do what the fix says. An entry moves to a new identity only when its old function or file is gone, as after a rename or split. If the old function still exists, the new place is new. |
| `smell-<id>-full` | as `smell-<id>` | The same, for places only ESLint finds in TypeScript and JavaScript. Only `check --full` measures these, so a fast check keeps their entries. | As above. |
| `arch-version-pair` | warn | Two live copies whose names match once a version marker is stripped, such as `store.py` and `store_v2.py`, both used outside tests for more than 30 days, or the old copy gained callers. Valued by the old copy's callers. | Move the callers to the newer copy and delete the old one. |
| `arch-dead-shim` | fail when new | A shim or re-export module that nothing imports. | Delete it. |
| `arch-shim` | warn | A shim or re-export module that still has importers, valued by their count. | Point the importers at the real module, then delete the shim. |
| `arch-single-impl` | warn | A Protocol, ABC, interface, trait or pure virtual class with exactly one implementer outside tests. | Inline it, or list a deliberate seam in `[architecture] seams`. |
| `arch-passthrough` | warn | The number of functions in a file that only forward their own parameters to another call. | Call the target directly. |
| `arch-middle-man` | warn | A class with at least two methods where at least half only delegate. | Call the delegate directly. |
| `arch-unstable-interface` | warn | Over 10 files import this file, and over 10 of them changed with it more than 2 times. Only `check --full` measures this. | Narrow or stabilise the interface. |
| `arch-crossing` | warn | More than 4 coupled importers and more than 4 coupled imports. Only `check --full`. | Split the file. |
| `arch-divergent` | warn | The file's commits form 3 or more unrelated groups. Only `check --full`. | Split the file by reason for change. |
| `arch-repeated-literal` | warn | A path, port, socket, localhost URL or env-var name written in 2 or more source files. | Name it once and import it, or list it in `[architecture] literal_allowlist`. |
| `reimplementation` | warn | A function of at most 25 lines does by hand what the standard library covers, such as an atomic write or a file hash: `<path>::<function>#<purpose>`. `[reuse] utilities` names the folders where such helpers belong. | Use the standard library or the utilities module, or `accept` it with the reason. |
| `fork-or-upstream` | warn | Code patches a dependency's attributes or reads its private names in more than 3 places. | Propose a fork to the accountable overseer, or ask upstream for a public way to do it. |
| `vendor-or-clean-room` | warn | A dependency is used for at most 2 names but brings 20 or more packages. Large frameworks such as torch are never proposed; `[reuse] frameworks` adds more. Only `check --full`. | Propose vendoring the part used, or a clean-room rewrite. The detail gives the license verdict. |
| `license` | fail or warn | A dependency's license does not fit `[licenses] ship`. A dependency the repo declares fails on an `avoid` or `clean-room` verdict; one that only arrives with another warns, unless `[licenses] bundles = true`. A `license` warning named for an ecosystem, such as `python`, says fewer packages were read than ship. Only `check --full`, and only with a `[licenses]` table. | Check the upstream license by hand and record it in `[licenses.overrides]` with a reason of 5 or more words, or remove the dependency, or use the clean-room skill. |
| `arch-api-break` | fail when new | A public API break in a `[architecture] public_packages` entry since the merge-base with the base branch. Only `check --full`. | Keep the old name working, or seek approval for a major-version bump. |
| `contract-drift` | warn | A removed, changed or newly required export in a `[contracts] ts_packages` package's emitted declarations since the merge-base, or an incompatible symbol change in a `[contracts] cpp_libraries` library against `.sprawl/abi/<name>.abi`. A missing `tsc`, `abidw` or `abidiff` makes it `tool-unavailable`. Only `check --full`. | Keep the old declaration working, or seek approval for a major-version bump. |
| `schema-coexistence` | warn | One data shape defined in two or more of serde, Pydantic and Zod with no `[contracts] schema_sources` entry, an undeclared copy, or a `hand_kept` copy whose field names differ from the source. | Name the source in `schema_sources`, generate the copies, or make the hand-kept fields match. |
| `arch-dead-code` | fail when new or higher | Unused code from vulture or knip: `<path>::<name>`, `<path>::<file>` for a whole file. Only `check --full`. | Delete it. |
| `arch-unused-dependency` | warn | A dependency deptry, knip or cargo-machete finds unused: `<manifest>::<dependency>`. These tools run outside the project's environment and can miss a package imported under another name, so this only warns. Only `check --full`. | Remove the dependency, or `accept` it with the reason it is used. |
| `diff-size` | `branch` warns only, in any mode. The Stop hook's `since-last-pass` fails in enforce mode above 1,000 lines | `branch`: the whole branch's diff against its merge base, which is `[growth] base`, else `origin/HEAD`, `master`, `main`, is above 400 changed lines or 20 changed files; it never blocks, so a long lane branch is not failed by design. `since-last-pass`: only the Stop hook reports it, for what changed since its last passing check (the last check with no fail), or since `HEAD` when there is none. It warns above 400 lines or 20 files. When it fails, the hook blocks once and counts that chunk as the new base, so a further 1,000 lines block again. Lock files, `generated` and `vendor` globs and `.agent-practice-sprawl/` are not counted. Not ratcheted. With no merge base, an `INFO` line says the check was skipped, and says git was slow when finding the merge base ran out of time. | Split the branch into smaller reviews. |
| `plan` | fail (warn for `plan-lint`) | `plan plan-lint` warns that git was slow and no plan was linted; run `agent-practice-sprawl plan-lint --all`. Otherwise a changed plan lacks a `## Complexity budget` table (items over budget need a reason of 5 or more words and a dated approval from the owner or a matching delegated overseer), lacks a `## Library search` that links an existing report or says `not needed: <reason of 5 or more words>`, still has a `[NEEDS CLARIFICATION]` marker, has a `## Units` section that is not a valid table (`id | title | modules | depends_on | skeleton | check`, a skeleton row when it lists several units, module names from `agent-practice-sprawl.toml`), has a `## Module budgets` row whose units are unknown or do not list the module, whose measured lines plus estimates exceed its cap, or whose cap is above `budget_lines` without a grant brief id, has a unit whose changed modules are imported by test files in a test module it neither lists nor runs by path in its check, has a unit that lists a test module at its cap with no `## Module budgets` row, or has `## Progress` without `## Surprises`, `## Decision log` and `## Outcomes`. | Do what the detail says. Record only a verified decision in the approver's words. |
| `plan-approval` | warn | A changed plan has a budget approval line that is new or differs from the merge base, so one committed on the branch counts too (`HEAD` with `--all` or no base branch). A plan renamed on the branch warns on every approval line, since its new name is not at the merge base. The detail quotes it. | Verify the approver's words and authority. |
| `adr` | fail | A decision record in `docs/adr/` has a bad name or a number another record uses (renumber one, the detail names the next free number), lacks front matter, has a `status` outside `proposed`, `accepted`, `superseded`, `rejected` or a `date` that is not `YYYY-MM-DD`, is `superseded` without a `superseded_by: NNNN` that names an existing record, repeats a front-matter key, or is `rejected` with `paths:` that are not within one `[[rejected]]` entry in `agent-practice-sprawl.toml` (or within the entry named by `rejected: <name>`). | Do what the detail says. |
| `config-change` | warn | `agent-practice-sprawl.toml` or a baseline entry differs from `HEAD`: a key was added, removed or changed, an entry is new or raised, or a v2 pair's `first_seen` record was removed, dated later or valued higher. A file that is not in `HEAD` yet gives no warning. | Have the accountable overseer review it. Commit `agent-practice-sprawl.toml` and `.agent-practice-sprawl/` after `init`. The Stop hook lists the first 10. |
| `limit-weakening` | fail in enforce, on `enforce -> observe` downgrade, or when `max_expiry_days > 90`; warn when approved or in observe | `agent-practice-sprawl.toml` or `.agent-practice-sprawl/baseline.json` weakens a limit, cap, hard limit, charter, exception or baseline entry relative to `HEAD`, or sets `[guardrails] max_expiry_days` above its 90-day hard limit. | Revert the weakening, or have the human/overseer approve the exact 12-hex digest with `--approve-weakening <digest>` or `AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT='limit-weakening:<digest>=<approver>'`. |
| `exception-cap` | fail | Total `[[exception]]` entries exceed `[guardrails] max_exceptions` (default 20). | Remove stale or temporary exceptions; only raise the cap with explicit overseer approval. |
| `accepted-cap` | fail by default | Total accepted baseline regressions (outside `exceptions`) exceed `[guardrails] max_accepted` (default 20). | Fix accepted regressions; only raise the cap with explicit overseer approval. |
| `exception-expiry` | fail in enforce or when expired/over `max_expiry_days`; warn in observe when missing | An `[[exception]]` is missing `expires = YYYY-MM-DD`, is past `expires`, or exceeds `[guardrails] max_expiry_days` (default and hard limit 90 days; raising above 90 requires explicit weakening-digest approval). | Remove the exception, add a valid `expires` date, or renew with explicit overseer approval. |
| `accepted-expiry` | fail in enforce or when expired/over `max_expiry_days`; warn in observe when missing | An accepted baseline regression is missing `expires`, is past `expires`, or exceeds `max_expiry_days` (default and hard limit 90 days). | Fix the regression or re-accept with `--expires YYYY-MM-DD` after overseer approval. |
| `hard-limit` | fail (un-overridable) | A function, module or exception count exceeds `[hard_limits]` or `[hard_limits.languages.<lang>]` (`hard_max_cyclomatic` 30, `hard_max_function_lines` 200, `hard_max_module_lines` 2500, `hard_max_exceptions` 10). Cannot be accepted or bypassed by `budget_lines` or `[[exception]]`. | Refactor the function, split the module, or remove exceptions so the code falls below the hard ceiling. |

A `[sections.<name>] severity` table in `agent-practice-sprawl.toml` can change a section's severity.

`check` follows files moved since the baseline's commit (the last commit that changed
`.agent-practice-sprawl/baseline.json`), committed, staged, unstaged or untracked, so a moved file keeps its
findings. An import edge or consumer follows a file into another module only when that module is
new since then, as after a split, by a move or in `agent-practice-sprawl.toml` alone; a file that joins a module
that already existed brings a new edge and consumer. Only Python imports are traced, so a
TypeScript file moved to another module still shows its edges as new. An `INFO` line says when
git took over 10 s and no moves were followed, or when the baseline commit's `agent-practice-sprawl.toml` could
not be read. The configuration guide's "Moved files keep their findings" section has the details;
the guide is `docs/configuration.md` in the Agent Practice Sprawl repository.

An import that was inside one module and crosses a new module line after a split in
`agent-practice-sprawl.toml` still shows as a new `edges` finding. When the accountable overseer approves it stays for now,
record it as a dated `[[exception]]` with `edge`, a `reason` of 5 or more words and a `since`
date. `agent-practice-sprawl exceptions --propose --reason '...'` prints an entry for every new `edges`
finding, not only split crossings. Run it on a tree where only `agent-practice-sprawl.toml` changed, delete
any entry that is not a split crossing, and show the accountable overseer the rest before you paste it. Each
exception fails as `exceptions <edge>` until the accountable overseer accepts it, a first check included; one
`agent-practice-sprawl accept exceptions --reason '...'` records every new one. The configuration guide's "A crossing
import can be a dated exception" section has the details.

### Split files and modules along existing boundaries

When a test file or test module hits a Sprawl line limit or budget, never drop or weaken
assertions to fit. Move intact test cases into focused files or subpackages that mirror the
source modules. Keep fixtures local to the tests that use them and share common fixtures
through the test framework's fixture mechanism or a shared test support module. If the
module total is over `budget_lines`, split the test module along those source boundaries
and review the `tests` globs that assign files to each budget.

When splitting source files to stay under `max_lines`, group related code in idiomatic
subpackages or feature directories. Avoid creating dozens of sibling files in a flat
directory. Use Python subpackages, Rust's `foo.rs` with `foo/` for its submodules,
TypeScript or JavaScript feature folders, C++ subdirectories wired through CMake,
QML modules, or shell libraries grouped under `lib/<domain>/`.

## Check licenses and look for a library before building

Turn the license check on with a `[licenses]` table in `agent-practice-sprawl.toml`. `ship` says how the repo
ships: `private` (the default), `permissive` or `proprietary`. An empty `[licenses]` table means
`private`. The check runs in `check --full` and reads the installed `.venv` and `node_modules`, so
run `uv sync` or `npm ci` first. Without them, the license source reports `tool-unavailable`; it
never passes with nothing read. Two limits: Python license checks read `pyproject.toml` projects
only, so a repo with just `requirements*.txt`, `setup.py` or `setup.cfg` reports `no pyproject.toml
dependency list to read` and `uv sync` does not fix it (add a `[project]` dependency list, or accept
the check as unavailable). npm reads only the repo-root `package.json` and `node_modules`, so
packages in subfolders are not checked.

To clear a failing `license` finding, read the dependency's license yourself, then add an override.
The key is the finding identity: `python:<name>`, `npm:<name>` or `rust:<name>`, with Python and
Rust names lower case and each run of `-`, `_` and `.` as one `-`. The `license` must be an SPDX id
that `rules/licenses.toml` knows, or it is `avoid` again. The `reason` needs at least 5 words:

```toml
[licenses.overrides."python:some-package"]
license = "MIT"
reason = "upstream LICENSE file says MIT"
```

Never write an override you have not checked. If the real license is proprietary and no id fits,
remove the dependency or rebuild the feature with the clean-room skill. An installed-but-not-shipped
dependency with no declared license already only warns unless `[licenses] bundles = true`.

Before writing a module of more than about 150 lines, or anything that parses, talks to another
process, authenticates, retries, handles files or handles time, run:

```bash
/abs/plugin/root/scripts/agent-practice-sprawl library-search --terms "retry backoff" --need "<one sentence>" --out <report.md> --roots <repo folders>
```

`--terms` is 1 to 5 generic words and is the only repo-derived text sent over the network. Never
put a repo, product or person's name in it. `uvx` and `npx` may also download pinned tools on first
use (pip-licenses, license-checker-rseidelsohn, ScanCode, ast-grep, jscpd). Add GitHub with
`--ecosystems pypi,npm,crates,github`; the default is `pypi,npm,crates`. `--roots` lists the folders
that hold your repos, so a term that names one is refused. Without `--roots`, the command reads
`$XDG_CONFIG_HOME/agent-practice-sprawl/portfolio.toml`; `--roots` takes precedence, and with neither the
command exits 2. The report lists candidates with their license verdict; fill in
its verdict section and link it from the plan's `## Library search`.

When a needed library's license rules out copying or vendoring, use the clean-room skill. The
weekly `agent-practice-sprawl portfolio` report also proposes `copied-library-file` (a file with a
third-party copyright line) and `vulnerability` (a known advisory, looked up at osv.dev).

## Promote a smell to fail only when the accountable overseer approves

Every smell starts as `warn`. The catalogue's `suggested = "fail"` marks the ones meant to
block later: swallowed exceptions, placeholders, tests without assertions and the six function
smells. Either table promotes a smell, and both cover `smell-<id>` and `smell-<id>-full`:

```toml
[smells.placeholder]
severity = "fail"          # or "warn", or "off" to stop measuring it
[smells.too-many-parameters]
threshold = 6              # function smells only
[sections.smell-swallowed-exception]
severity = "fail"
```

If both tables set a severity for one smell, they must agree, or the config is an error. An
unknown smell id is an error too, and so is `[sections.smell-<id>-full]`: the `-full` section
takes its severity from the two tables above. An `off` smell has no section, and its baseline entries stay.

Four sources feed the smell sections: `smells-python` (ruff, pydoclint and complexipy),
`smells-astgrep`, `smells-functions` (lizard) and, with `--full`, `smells-ts` (ESLint). A smell
is judged only when every fast source that feeds it ran; otherwise a `tool-unavailable` warning
names the source and the smell's entries stay. A file ruff, pydoclint or complexipy cannot parse is left out of that tool's counts. An INFO line names the file. The source still runs. A smell keeps that file's baseline entries when every Python tool that feeds it skipped the file, including after a rename. Generated and vendored files have no smells,
test files have no comment or naming smells and no placeholders (`in_tests = false`), and only
test files have the test smells.

## Keep each module to the job its charter names

A `[[module]]` table can carry a charter:

```toml
[[module]]
name = "proofs"
paths = ["src/proofs/**"]
budget_lines = 9000
reason = "Owner set 2026-11-23"
owns = "Building and keeping proof PDFs for a title"
capabilities = ["subprocess"]
consumers = ["production", "app"]
risk = "normal"            # or "security"
```

The accountable overseer sets `owns`. A capability or consumer the charter lists never becomes a finding.
Widening a charter is how a module openly takes on more, and every such edit shows as a
`config-change` warning naming the key. Do not widen a charter yourself to clear a finding.
`tests` and `unassigned` take no charter.

A `[[module]]` may also list `tests = ["<glob>", ...]`: the test files whose lines count toward
its `budget_lines`. A test file (one the `[growth] tests` globs match) counts toward the first
module whose `tests` globs match it. A test file no module claims counts toward the shared
`tests` module when there is one, and otherwise toward no module. It never counts toward two
modules or toward `unassigned`. The key changes only line counts; tests stay out of the
complexity and architecture checks and the module's imports, surface and consumers. They are
still scanned for test smells.

`[growth] base = "<branch>"` names the branch the `diff-size` check measures from. Leave it unset
to use `origin/HEAD`, then `master`, then `main`.

`[growth] generated = [...]` and `[growth] vendor = [...]` list globs for generated and
vendored files. Every scope signal, the line counts, the large-file check and the smells leave
those files out. `init` proposes these lists for what it finds: any `generated` folder,
`*_pb2.py` and `*_pb2_grpc.py`, `dist/` and `build/`, `docs/**/templates/**` and design mock-up
folders under `docs/` (generated), and `node_modules/`, `vendor/` and `third_party/` (vendor). It
lists them in its output so the accountable overseer can review them. Files under a top-level `docs/` folder are
not source unless a `source` glob starts with `docs/`; `**/*.py` alone does not count
`docs/conf.py`.

The import graph finds Python packages anywhere under the `source` globs. A package is a folder
with `__init__.py` whose parent has none, and that parent is its import root, such as
`<plugin>/scripts`. `[graph] python_roots = ["<folder>", ...]` adds import roots that this rule
misses, such as a folder put on `sys.path` that has an `__init__.py` of its own. Some packages
are left out of the graph, and the report gives an `INFO` line for each: a name found under two
import roots, and a name the standard library uses, such as `types` or `json`. A `python_roots`
entry that holds no package also gets an `INFO` line. Generated and vendored files are never read.

Python files meant to stay outside any package, such as hook scripts, still raise
`graph-coverage` on every check, and that warning cannot be accepted. List them in
`[graph] loose = ["<glob>", ...]` to leave them out of its count.

## Decide whether two folders need separate repositories

Read the change history alongside the module charters. In the placement test, both
`crypto` and `web` import `requests`, but only `crypto` is marked security-sensitive.
With 25 commits touching each folder separately and none touching both, the scanner
reports one split candidate. Review who needs to approve changes to each folder.
Separate repositories could support independent review, at the cost of coordinating
any change that crosses the boundary.

Keep the same charters and add 20 commits touching both folders. Now 20 of 70 commits
touch both, and the scanner returns no candidate. Keep the boundary inside the repo
when those joint edits need to land together. Inspect a few joint diffs before deciding:
a mechanical rename and a change to a shared interface both count as one joint commit.

## Import rules come from the charter

The accountable overseer sets charter import rules. See "A charter can say what a
module may import" in the configuration guide for syntax.

- `may_import` names the modules this one may import; every other module is denied. `public`
  lists the files others may import. `external` lists the third-party packages it may use.
  Leaving one of these keys out leaves that rule open. An empty list closes it.
- A charter `exceptions` entry excuses one `boundary` finding until its `expires` date. The
  top-level `[[exception]]` table still excuses `edges` findings. They are separate.
- A resolved crossing is exempt from import ratchets when explicit `may_import`, `consumers`
  and `public` entries and the layer rule allow it. For a charter edit that adds exemptions,
  obtain a `limit-weakening` grant for the reported `charter-import` identity.
- The files under `.agent-practice-sprawl/rules/` are generated. Never edit them by hand. In a repo with the
  Stop hook's opt-in marker, a hook denies edit tools, `apply_patch`, redirects and `tee` into
  that folder. In every repo, `rules-stale` in `check --full` catches any other write. Change the charter, then run `agent-practice-sprawl rules generate`.
- Do not add `may_import` entries or exceptions yourself to clear a finding. Propose the charter
  change to the accountable overseer.

## Choose observe or enforce

`[growth] mode` defaults to `observe`, which reports ordinary findings without blocking.
In `enforce`, any failure blocks. Switch modes after the overseer reviews and approves.

## Get approval before accepting a regression

`accept` needs a reason of at least 5 words. The reason must differ from every reason already in
the baseline. Write the real cause, such as "parser grows one branch per new token kind". Do not
write "needed for the feature" or reuse an old reason. Use the reason the accountable
overseer approved.

```bash
/abs/plugin/root/scripts/agent-practice-sprawl accept functions 'src/parse.py::read_token' \
  --reason 'parser grows one branch per new token kind'
```

## Ratchet performance with `[[perf]]` budgets

`agent-practice-sprawl perf [--name NAME] [--no-update]` runs each `[[perf]]` budget, seeds new ones,
fails on a rise above the baseline plus `tolerance_pct`, and writes drops back. `check` and the
Stop hook never run it, because budget commands are slow. Kinds:

- `instructions`: runs the command under valgrind and reads callgrind's `summary:` line. Default
  tolerance 2%.
- `count`: the command's last stdout line is a JSON object of names to integers. Identities are
  `<name>.<key>`. Tolerance 0%.
- `bytes`: total size of the `paths` globs, with symlinks skipped and each file counted once.
  Tolerance 0%.
- `wall`: hyperfine's mean, stored in microseconds. A rise only warns. `runs` and `warmup` set
  the run counts.

A missing valgrind or hyperfine, a nonzero exit or unparseable output is reported per budget as
unavailable and makes `perf` exit 1. It is never a pass. Raise a baseline with
`agent-practice-sprawl accept perf <identity> --reason '...'`, which reruns that budget.

```toml
[[perf]]
name = "preview-work"
kind = "count"
command = ["uv", "run", "python", "tests/perf/preview_work.py"]
reason = "Preview must hash each source tree once per cache key"
# The script prints one JSON object of names to integers as its last line.
# See the performance-budgets skill for the pattern.

[[perf]]
name = "book-data"
kind = "bytes"
paths = ["data/books/**"]
reason = "Title folders hold text, notes, art and fonts; old proofs go elsewhere"
```

### Running perf

`check` and the Stop hook never run `[[perf]]` budgets. Give them their own just recipe and run it
when a change could move a count:

```just
sprawl-perf *args:
    agent-practice-sprawl perf "$@"
```

For the script pattern behind a `count` budget, see the performance-budgets skill.

## Turn on the Stop hook in one repo

Opt in to the Stop hook with a local marker:

```bash
mkdir -p .claude && touch .claude/agent-practice-sprawl-gate.local
echo .claude/agent-practice-sprawl-gate.local >> .git/info/exclude
```

The marker must stay untracked. On tree changes, the hook runs the repo's `agent-practice-sprawl`
just recipe or the bundled check. Its 30-second limit covers the whole check. It measures the
diff from its last passing snapshot in the state folder. Observe mode shows a summary and
up to 10 warnings each for `config-change` and `plan-approval`. Enforce mode blocks once
per tree state with failures, plan-approval warnings and a warning count. A second stop
on the same tree proceeds and logs the failures as unresolved. Read reports at
`~/.local/state/agent-practice-sprawl/<repo>-<hash>/reports.jsonl`.

## Call agent-practice-sprawl from a just recipe

A repo's `agent-practice-sprawl` recipe is the source of truth, and the Stop hook only triggers it. Forward
arguments so the hook can ask for JSON. Put the installed command or the checkout’s
`scripts` directory on each contributor’s and CI runner’s `PATH`.

```just
agent-practice-sprawl *ARGS:
    agent-practice-sprawl check {{ARGS}}
```

A repo that uses agent-verify names a recipe in `agent-verify.toml` under `[inner]`. `check`
is read-only by default, so it never rewrites `.agent-practice-sprawl/baseline.json` unless
`--update` is passed (`--no-update` remains accepted as a compatibility no-op):

```just
agent-practice-sprawl-verify:
    agent-practice-sprawl check
```

```toml
[inner]
python = "agent-practice-sprawl-verify"
```

Set the other `[inner]` keys as the authoring-agent-verify-profile skill describes.
