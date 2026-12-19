---
kind: plan
status: active
created: 2026-12-18
last_verified: 2026-12-18
---

# Write ownership, write capabilities and check-then-write races

## Agent Index

- **Kind:** plan
- **Status:** active
- **Read when:** building the `owns_writes` charter key, the write-capability and write-ownership checks, or the TOCTOU check-then-write lints.
- **Search terms:** owns_writes, write-capability, write-ownership, fs-write, env-write, sql-write, cross-module mutation, TOCTOU, check-then-write, h-20261218-2249-7e13, b-20261212-1112-ea59

## Goal

Build two more of the eight fitness functions ranked in `b-20261212-1112-ea59`,
which `b-20261218-2246-4e93` found unbuilt:

1. Function 2: every module declares the state it is the authoritative writer
   for, in a new `owns_writes` charter key. Sprawl finds each write site in the
   code, reports a module that writes a kind of state its charter does not
   declare, and reports a module that writes state another module owns.
2. Function 8: static lints for check-then-write races, where code tests a
   file's existence or access and then writes, creates or deletes it as a
   separate step.

Both start as warnings. They become errors only after a repo has run them in
observe mode and accepted or fixed what they found.

## What exists today

The plan reuses what Sprawl already has. It does not rebuild any of it.

- The `capabilities` charter key and `rules/capabilities.toml` give a module a
  capability when it imports a library such as `sqlite3` or `subprocess`.
  `scope_measure.py` reports a capability outside the charter in
  `module-capability`. Capabilities are import-based. A module that writes
  files with the built-in `open` or `Path.write_text` imports nothing, so it
  gains no capability and nothing reports the write.
- No category in `rules/capabilities.toml` covers file writes or environment
  writes. `database` covers the import of a driver, not which tables a module
  writes.
- `rules/internals/internals-private.yml` and the `reuse` module look at uses
  of third-party internals. Nothing looks at one repo module assigning to
  another module's attributes.
- The `owns` charter key is a sentence for people. No key names the state a
  module owns, so the ownership rule in the `design-module-boundaries` skill,
  one writer per piece of authoritative state, is prose only.
- No rule matches an existence or access check followed by a write. The
  `perf` and smell rules in `rules/smells` look at speed and shape, not races.
- The merged plan `2026-12-18-cycle-scc-private-access.md` adds `cycles` and
  `privacy` and edits `config.py`. This plan touches the same file and must
  merge after that plan's U1.

## Architecture

One new module holds the new logic. It reads the shared ast-grep scan that
`check` already builds, so it adds no tool run to the fast tier.

| Part | Owner | Why |
| --- | --- | --- |
| Write-site rules for file, environment and SQL writes, and cross-module attribute assignment | `rules` (new `rules/writes/*.yml`) | Rule files live there and ship in the wheel. |
| Check-then-write rules | `rules` (new `rules/toctou/*.yml`) | Same reason. |
| Turning rule matches into write sites with a kind and a target | `agent_practice_sprawl.writes` (new `writes/sites.py`) | A new concern. `scope` and `reuse` answer other questions, and `reuse` is near its budget. |
| `write-capability` and `write-ownership` findings | `agent_practice_sprawl.writes` (new `writes/check.py`) | Follows the `edgecheck/check.py` source pattern. |
| `toctou` findings | `agent_practice_sprawl.writes` (new `writes/toctou.py`) | Both checks are about writes and share the site matcher, so one module keeps the new module count low. |
| `owns_writes` and the `[writes]` config table | `agent_practice_sprawl.core` (`config.py`) | It owns config parsing. |
| Registering the two sources in `check` | `agent_practice_sprawl.checks` (`sources.py`) | It owns the source list. |
| An `owns_writes` change counted as a weakening | `agent_practice_sprawl.guardrails` (`config_diff.py`) | It owns the no-weakening gate. |

Dependency direction: `checks` imports `writes`. `writes` imports only `core`
and `astgrep`. It imports neither `checks` nor `scope`, so it adds no cycle.

### Function 2: write sites

A write site is one call or statement that changes state outside the running
function. Each has a kind and, when Sprawl can read it statically, a target.

| Kind | Python | TypeScript | Rust | C++ | Bash |
| --- | --- | --- | --- | --- | --- |
| `fs` | `open` with a `w`, `a`, `x` or `+` mode; `Path.write_text`, `write_bytes`, `touch`, `mkdir`, `unlink`, `rename`, `replace`; `os.remove`, `rename`, `replace`, `makedirs`; `shutil.copy*`, `move`, `rmtree` | `fs` and `fs/promises` `writeFile*`, `appendFile*`, `mkdir*`, `rm*`, `unlink*`, `rename*`, `createWriteStream` | `std::fs::write`, `create_dir*`, `remove_*`, `rename`, `copy`; `File::create`; `OpenOptions` with `write`, `append` or `create` | `std::ofstream`; `fopen` with a write mode; `std::filesystem::remove*`, `rename`, `create_director*`, `copy*` | `>` and `>>` redirects; `rm`, `mv`, `cp`, `mkdir`, `touch`, `tee` |
| `env` | `os.environ[k] = v`, `os.environ.update`, `pop`, `setdefault`; `os.putenv`, `os.unsetenv` | `process.env.X = v`, `delete process.env.X` | `std::env::set_var`, `remove_var` | `setenv`, `putenv`, `unsetenv` | `export`, `unset` |
| `sql` | A string literal that starts with `INSERT`, `UPDATE`, `DELETE`, `REPLACE`, `CREATE`, `DROP` or `ALTER`, passed to a call named in `[writes] sql_calls` | Same | Same | Same | Same, for `sqlite3` and `psql` command lines |
| `attr` | `m.x = v`, `m.x += v` or `del m.x`, where `m` is an imported repo module | `ns.x = v` on a namespace import from a repo file | A write to a `static mut` defined in another file | A write to an `extern` variable defined in another file | none |

`writes/sites.py` reads the target this way:

- `fs`: the first argument when it is a string literal, a `Path` built only
  from literals, or a module-level constant holding one. Anything else is the
  target `?`.
- `env`: the variable name when it is a literal, else `?`.
- `sql`: the table after `INTO`, `UPDATE`, `FROM`, `TABLE` or `REPLACE INTO`,
  lowercased.
- `attr`: the module that defines the attribute, as a charter module name.

Writes whose target is `?` still count for `write-capability`. They cannot be
checked for `write-ownership`, so each module gets one info note in
`graph-notes` with its count of unresolved targets. A large count tells the
reader the ownership check is seeing little of that module.

### Function 2: the `owns_writes` charter key

`owns_writes` lists the state a module is the one writer for. Each entry is a
kind and a target joined by `:`.

```toml
[[module]]
name = "agent_practice_sprawl.core"
owns_writes = ["fs:.sprawl/baseline.json", "fs:.sprawl/records/**", "env:SPRAWL_*"]
```

- `fs:` takes a glob relative to the repo root, matched with the existing
  `files.matches`.
- `env:` takes a variable name, with `*` as a suffix wildcard.
- `sql:` takes a table name.
- A bare kind such as `fs` says the module writes files but claims none of
  them. It satisfies `write-capability` and claims nothing in
  `write-ownership`. Use it for a module that writes temporary or user-named
  files.
- `attr` entries are never written. A module always owns its own attributes,
  and any write to another module's attributes is a finding.

Two modules listing the same entry is a config error. Overlapping globs are
allowed, and a write that matches claims from two modules is owned by the more
specific one: the glob with more literal path segments.

### Function 2: findings

`writes/check.py` reports two sections. Test modules and the `tests` and
`unassigned` catch-all modules are skipped, since tests write to temporary
folders by design.

- `write-capability`, keyed `<module>::<kind>`, valued by the number of write
  sites of that kind. It fires for a module with write sites of a kind its
  `owns_writes` does not name. It is the call-site counterpart of
  `module-capability`.
- `write-ownership`, keyed `<writer> -> <owner>: <kind>:<target>`, valued by
  the number of sites. It fires when a module writes a target another
  module's `owns_writes` claims, and for every `attr` write across modules.
  The message names the owner's `owns` sentence and says to call the owner's
  public function instead.

Growth rules follow the other ratchets: a new key fails, a larger value fails,
a smaller value or a gone key passes and tightens the baseline. A charter
`exceptions` entry with a reason and an expiry can keep one ownership
finding, as it does for imports today.

### Function 8: check-then-write races

A check-then-write race tests a path and then acts on it in a separate call.
Another process can change the path between the two. Each rule matches a check
and a write on the same variable, with the write inside the branch the check
guards or after an early return on it. The fix in the message is the atomic
form of the same operation.

| Rule | Check | Then | Fix in the message |
| --- | --- | --- | --- |
| `toctou-create` | the path does not exist | create or open it for writing | open with `x` mode, `O_CREAT \| O_EXCL`, `OpenOptions::create_new`, or `{ flag: "wx" }` |
| `toctou-mkdir` | the folder does not exist | make it | `mkdir(exist_ok=True)`, `mkdirSync(p, { recursive: true })`, `create_dir_all`, `mkdir -p` |
| `toctou-delete` | the path exists | remove it | `unlink(missing_ok=True)`, catch `FileNotFoundError` or `ENOENT`, `rm -f` |
| `toctou-access` | `os.access`, `fs.access*` or `access()` | open, write or run it | open it and handle the error |
| `toctou-replace` | the path exists | write over it in place | write a temporary file in the same folder and rename it over the path |

Each rule has one ast-grep file per language in `rules/toctou/`: Python,
TypeScript, Rust, C++ and Bash. The check side covers `os.path.exists`,
`isfile`, `isdir`, `Path.exists`, `is_file`, `is_dir`, `fs.existsSync`,
`Path::exists`, `std::filesystem::exists`, `stat` and `access`, and the shell
tests `-e`, `-f`, `-d` and `! -e`. The write side reuses the `fs` patterns from
`rules/writes`, so a new write call needs adding only once.

`writes/toctou.py` reports section `toctou`, keyed `<file>::<rule>::<line of
the check>`, valued 1. A key built on a line number would move with every edit
above it, so the key uses the enclosing function's name in place of the line
when there is one. The ratchet then lets the count only fall.

Two matches are left out on purpose. A check used only to choose a message,
with no write in the guarded branch, is not a race. A check on a path inside a
folder that `tempfile` or `mkdtemp` made in the same function is not shared
with other processes, so the rule skips it.

## Tech Stack

Python 3 in `scripts/lib/agent_practice_sprawl` and ast-grep rule files in
`rules/`. No new tool.

## Global Constraints

- Docs-only for this plan. Each unit is built by a separate worker in its own
  worktree.
- Observe before enforce: every new section ships at warn.
- A unit that would break a module budget files a decision brief and stops.
- No new dependency and no new external tool.
- Merge after U1 of `2026-12-18-cycle-scc-private-access.md`, which also edits
  `config.py`.

## Config keys

| Key | Where | Default | Meaning |
| --- | --- | --- | --- |
| `owns_writes` | `[[module]]` | `[]` | The state this module is the one writer for, as `kind:target` or a bare kind. The overseer sets it, as with `owns`. |
| `sql_calls` | `[writes]` | `["execute", "executemany", "executescript", "exec", "query", "run"]` | Call names whose first string argument is read as SQL. |
| `ignore_targets` | `[writes]` | `[]` | `fs:` globs no module owns, such as a cache folder, that `write-ownership` never reports. |

`owns_writes` is a charter key. `guardrails/config_diff.py` must count any
change to it as a weakening. Adding an entry lets a module write more without a
finding. Removing one stops other modules' writes there from being reported.
Both need the overseer.

`init` writes `owns_writes = []` and, as a comment, the kinds it detected, the
same way it proposes `capabilities` today.

## Severity and rollout

Every new section ships at `severity = "warn"`. A repo moves each one to
`error` with `[sections.<name>] severity = "error"` after it has seen the
results. The order:

1. **Observe.** Release with `write-capability`, `write-ownership` and
   `toctou` at warn. `init` seeds the baseline with what exists, so nothing
   fails on day one.
2. **Review.** Run `check` on this repo and on two consumer repos, one with
   Rust and one with TypeScript. Record per section the counts, the share of
   unresolved targets and any false matches in a brief. Fix the rules before
   going further. If more than half of a repo's `fs` targets are unresolved,
   record that `write-ownership` is not useful there yet.
3. **Charter this repo.** Write `owns_writes` for each module in
   `agent-practice-sprawl.toml`, through the overseer, then fix or accept what
   the check finds.
4. **Enforce in this repo.** Set `toctou` and `write-capability` to error.
   `write-ownership` stays at warn until step 2 shows its unresolved share is
   low.
5. **Default to error.** Change the shipped default only through a separate
   decision brief, after at least two weeks of observe mode in consumer repos.

The new sections are in the fast tier: they read the shared ast-grep scan. The
`agent-practice-sprawl-source-budget-series-engine` shared fact puts each fast
source at about 16 seconds. Neither new source should need more than one second
on this repo. The rule files add to the shared scan, and step 2 measures that
cost too.

## Tests

- `tests/writes/test_sites.py`: one fixture per cell of the write-site table,
  the target read from a literal, a literal `Path`, and a module constant, and
  `?` for a computed path.
- `tests/writes/test_check.py`: a write kind not in `owns_writes` fires
  `write-capability`; a bare kind satisfies it; a write to a target another
  module claims fires `write-ownership`; the more specific glob wins; an
  `attr` write across modules fires; test modules are skipped; an `exceptions`
  entry is honored until it expires; `ignore_targets` is honored; the baseline
  ratchet holds.
- `tests/writes/test_toctou.py`: each rule in each language matches its race
  and not its fixed form; a check with no write in the branch is not matched;
  a path under a fresh temporary folder is not matched; the key survives a
  line added above the function.
- `tests/core/config`: `owns_writes` parsing, a bad kind, a duplicate claim
  across modules, the `[writes]` defaults.
- `tests/fixtures/rules/`: ast-grep rule tests for every new rule file, run by
  the existing rule test.
- `tests/guardrails`: adding or removing an `owns_writes` entry is a weakening.

## Sprawl budget impact

One new module, `agent_practice_sprawl.writes`, and its test module
`tests.writes`. That is two new modules, under the `[plans] new_modules` limit
of 6. Unit U1 adds their charters.

`agent_practice_sprawl.reuse` is near its budget of 1640, and `scope` would mix
import-based and call-based signals, so neither takes the new logic. `core`,
`checks` and `guardrails` each gain under 70 lines. If one of them breaks its
budget, the worker asks the overseer for a raise in a decision brief rather
than moving code.

| Module | Planned new lines |
| --- | --- |
| `agent_practice_sprawl.writes` | 500 |
| `agent_practice_sprawl.core` | 70 |
| `agent_practice_sprawl.checks` | 20 |
| `agent_practice_sprawl.guardrails` | 15 |
| `rules` | 350 |
| Tests and fixtures | 950 |

The baseline gains three sections. This repo's `max_exceptions` of 246 stays
unchanged: what the first run finds is fixed or accepted with expiry, not
added as an exception.

## Complexity budget

| Item | Budget | Planned | Over by | Reason |
| --- | --- | --- | --- | --- |
| New modules or packages | 6 | 2 | 0 | `writes` and its test module. |
| New external services or daemons | 0 | 0 | 0 | None. |
| New protocols or wire formats | 0 | 0 | 0 | Only new baseline sections and config keys. |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | None. |
| New lines | 2000 | 1905 | 0 | About 955 in source and rules, 950 in tests, split as in the table above. |

## Library search

not needed: ast-grep already matches every write site and check pattern, and
the rest is joining matches to the module map. Bandit and Semgrep have a few
TOCTOU and file-permission rules, but only for Python or behind a separate
tool run, and neither knows charter modules.

## Units

Each unit can be built in its own worktree once the units it depends on have
merged. U1 must land first because plan-lint and the module budget check need
the new charters.

| id | title | modules | depends_on | skeleton | check |
| --- | --- | --- | --- | --- | --- |
| U1 | Add charters for `writes` and `tests.writes`, the `owns_writes` key and the `[writes]` table with defaults | agent_practice_sprawl.core | | yes | `just test tests/boundaries/test_charters.py tests/budget_guard/test_ceiling.py tests/budget_guard/test_redesign.py tests/budget_guard/test_wiring.py tests/edgecheck/test_boundary_edges.py tests/edgecheck/test_rust_dot.py tests/guardrails/test_caps_expiry.py tests/guardrails/test_hard_limits.py tests/guardrails/test_radar.py tests/guardrails/test_splits.py tests/guardrails/test_weakening.py tests/portfolio/test_packages.py tests/portfolio/test_placement.py tests/portfolio/test_scan.py tests/portfolio/test_supply.py tests/rulegen/test_generate.py tests/test_adrlint.py tests/test_arch_abstractions.py tests/test_arch_history.py tests/test_arch_leftovers.py tests/test_arch_literals.py tests/test_astgrep.py tests/test_cli.py tests/test_compare.py tests/test_config.py tests/test_diffsize.py tests/test_diffsize_base.py tests/test_duplication.py tests/test_exceptions.py tests/test_fanout_perf_lints.py tests/test_function_smells.py tests/test_generated_globs.py tests/test_generated_hook.py tests/test_graph.py tests/test_graph_upgrade.py tests/test_history.py tests/test_hook_wiring.py tests/test_init_proposal.py tests/test_licenses.py tests/test_lines.py tests/test_moved_consumers.py tests/test_moves.py tests/test_perf.py tests/test_planlint_modules.py tests/test_privacy_access.py tests/test_privacy_deprecations.py tests/test_renamed.py tests/test_repo_checks.py tests/test_reuse_internals.py tests/test_reuse_rules.py tests/test_root.py tests/test_scope_compare.py tests/test_scope_graph.py tests/test_size_warnings.py tests/test_smell_catalogue.py tests/test_smells_astgrep.py tests/test_smells_compare.py tests/test_smells_python.py tests/test_smells_ts.py tests/test_sources.py tests/test_test_modules.py tests/test_toolgates.py` |
| U2 | Write-site rules and reading kinds and targets from their matches | rules | U1 | no | `just test` |
| U3 | `write-capability` and `write-ownership` sources, registered in `check` | agent_practice_sprawl.checks | U2 | no | `just test tests/budget_guard/test_ceiling.py tests/edgecheck/test_boundary_edges.py tests/guardrails/test_caps_expiry.py tests/test_arch_abstractions.py tests/test_arch_history.py tests/test_arch_leftovers.py tests/test_arch_literals.py tests/test_cli.py tests/test_compare.py tests/test_exceptions.py tests/test_generated_globs.py tests/test_graph_upgrade.py tests/test_licenses.py tests/test_moves.py tests/test_perf.py tests/test_repo_checks.py tests/test_reuse_internals.py tests/test_reuse_rules.py tests/test_scope_compare.py tests/test_scope_first_check.py tests/test_size_warnings.py tests/test_smells_astgrep.py tests/test_smells_compare.py tests/test_smells_python.py tests/test_sources.py tests/test_stop_hook.py tests/test_toolgates.py` |
| U4 | An `owns_writes` change counted as a weakening | agent_practice_sprawl.guardrails | U1 | no | `just test tests/guardrails/test_caps_expiry.py tests/guardrails/test_hard_limits.py tests/guardrails/test_radar.py tests/guardrails/test_splits.py tests/guardrails/test_weakening.py` |
| U5 | Check-then-write rules and the `toctou` source | rules | U2 | no | `just test` |

U2, U3 and U5 put most of their code in the new `writes` module that U1
creates. Their `modules` cell names only modules already in
`agent-practice-sprawl.toml`, because plan-lint accepts no others. Two workers
can run in parallel after U2: one on U3 and U4, one on U5.

After U3 and U5 merge, the lead runs the observe-mode review in step 2 of the
rollout and records the counts and timing in a brief. Step 3, writing this
repo's `owns_writes` entries, is a charter change for the overseer, not a code
unit.

## Decisions

- One new charter key, `owns_writes`, carries both the write kinds a module
  may use and the state it owns. A separate write-capability key would repeat
  the kinds.
- Write capabilities are not added to `rules/capabilities.toml`. That file is
  keyed by imported module, and most file writes import nothing.
- Targets are read only from literals. No data-flow analysis. Unresolved
  writes are counted and shown, not guessed.
- The TOCTOU lints cover the file system only. A database select-then-insert
  race needs to know the transaction, which a static match cannot see.
- Everything starts at warn. Moving the shipped default to error needs its own
  decision brief.

## Verification

- Every unit adds its tests before its code.
- `scripts/agent-practice-sprawl check --root . --no-update` stays at 0 fail
  after each unit.
- `just ci` is the gate for every unit. Run
  `scripts/agent-practice-sprawl plan-lint` on this plan when it changes.
