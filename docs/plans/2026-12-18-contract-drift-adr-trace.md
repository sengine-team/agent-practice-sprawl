---
kind: plan
status: active
created: 2026-12-18
last_verified: 2026-12-18
---

# Public-contract drift for TypeScript and C++, and ADR-to-code traceability

## Agent Index

- **Kind:** plan
- **Status:** active
- **Read when:** building the TypeScript declaration diff, the C++ abidiff gate, the non-silent Rust semver gate, or the ADR `applies_to` and `enforced_by` checks.
- **Search terms:** contract drift, d.ts, declaration diff, abidiff, libabigail, cargo-semver-checks, arch-api-break, applies_to, enforced_by, adr-trace, h-20261218-2249-7e13, b-20261212-1112-ea59

## Goal

Build two more of the eight fitness functions ranked in `b-20261212-1112-ea59`,
which `b-20261218-2246-4e93` found unbuilt:

1. Function 4: public-contract drift for TypeScript and C++. Sprawl compares
   each public TypeScript package's emitted `.d.ts` files, and each public C++
   shared library's ABI, against the merge-base. A removed or changed public
   symbol is a finding. The existing Rust gate stops skipping quietly when a
   repo says it needs it.
2. Function 5: ADR-to-code traceability. An accepted decision record names the
   code it governs in `applies_to` and the checks that hold it in
   `enforced_by`. Sprawl reports records that name neither, names that point
   at nothing, and changes to governed code whose record has no check.

Both start as warnings. They become errors only after a repo has run them in
observe mode and accepted or fixed what they found.

## What exists today

The plan reuses what Sprawl already has. It does not rebuild any of it.

- `apibreaks.py` in `agent_practice_sprawl.inspect` fills section
  `arch-api-break`. It runs `griffe check` for Python packages and
  `cargo semver-checks` for Rust crates named in `[architecture]
  public_packages`, against the merge-base from `toolgates.merge_base`. A
  missing `griffe` makes the section `tool-unavailable`. A missing
  `cargo-semver-checks` is skipped quietly, so a Rust break can pass unseen.
- Nothing compares TypeScript declarations or C++ ABIs. `public_packages` is
  read only as Python package or Cargo crate names.
- `toolgates.py` already gives a gate its pinned command, an override
  environment variable, an install check and the `tool-unavailable` result.
  The new gates use it as is.
- `agent_practice_sprawl.adrs` lints `docs/adr/NNNN-*.md`: file names, front
  matter, `status` and `date`, superseded links and rejected `paths`.
  `adrfront.py` parses scalar keys and one list key, `paths:`. No key ties
  an accepted record to code or to a check.
- `inspect` has a budget of 1553 and `adrs` a budget of 255, and `adrs` is
  already near it. Neither can take the new logic without a raise.
- The merged plans `2026-12-18-cycle-scc-private-access.md` and
  `2026-12-18-owns-writes-toctou.md` both edit `config.py`. This plan
  edits it too and must merge after U1 of both.

## Architecture

Two new modules hold the new logic. Each owns one question.

| Part | Owner | Why |
| --- | --- | --- |
| TypeScript declaration emit at HEAD and at the merge-base, and the symbol diff | `agent_practice_sprawl.contracts` (new `contracts/tsdecl.py`) | A new concern. `inspect` is near its budget. |
| C++ ABI diff with `abidiff` | `agent_practice_sprawl.contracts` (new `contracts/cppabi.py`) | Same module: both turn a tool's diff into `<package>::<symbol>` breaks. |
| The `contract-drift` source that runs both gates | `agent_practice_sprawl.contracts` (new `contracts/check.py`) | Follows the `apibreaks.py` gate pattern. |
| Rust gate reports `tool-unavailable` when required | `agent_practice_sprawl.inspect` (`apibreaks.py`) | It owns the Rust gate. Under 20 lines. |
| Reading `applies_to` and `enforced_by` lists | `agent_practice_sprawl.adrs` (`adrfront.py`) | It owns the front matter parser. The parser learns any list key, not just `paths`. |
| `adr-trace` and `adr-unenforced-edit` findings | `agent_practice_sprawl.adrtrace` (new `adrtrace.py` and `adrtrace_ids.py`) | `adrs` checks a record's own shape. Traceability joins records to files, sections and rules, which is a separate question and would break `adrs`'s budget. |
| `[contracts]` and `[adr_trace]` config tables | `agent_practice_sprawl.core` (`config.py`) | It owns config parsing. |
| Registering the three sources in `check` | `agent_practice_sprawl.checks` (`sources.py`) | It owns the source list. |
| A `[contracts]` or `[adr_trace]` change counted as a weakening | `agent_practice_sprawl.guardrails` (`config_diff.py`) | It owns the no-weakening gate. |

Dependency direction: `checks` imports `contracts` and `adrtrace`.
`contracts` imports `core` and `inspect` for `toolgates`. `adrtrace`
imports `core` and `adrs`, and reads the registered section names from a
list `checks` passes in, so it does not import `checks` and adds no cycle.

### Function 4: TypeScript declaration drift

Each `[contracts] ts_packages` entry is a folder holding a `package.json`
and a `tsconfig.json`. For each, `contracts/tsdecl.py`:

1. Emits declarations at HEAD with `tsc -p <folder> --declaration
   --emitDeclarationOnly --outDir <scratch>/head`.
2. Checks out the merge-base into a scratch worktree with `git worktree add
   --detach`, emits there into `<scratch>/base`, and removes the worktree.
   A package missing at the base is skipped with a note, as `apibreaks` does.
3. Reads the exports reachable from the `package.json` `types` or
   `exports` entry points in both trees with an ast-grep pass over the
   `.d.ts` files, and compares them per symbol.

A symbol is the exported name plus its declaration text with whitespace and
comments normalized. The findings, keyed `<package>::<symbol>: <message>`:

| Change | Message | Result |
| --- | --- | --- |
| Export removed | `removed` | fail when new |
| Declaration text changed | `changed: <old> -> <new>`, cut to 160 characters | fail when new |
| Optional member or parameter made required | `now required` | fail when new |
| Export added | none | not reported |

A text change is a coarse test: widening a parameter type is safe but still
reported. The plan accepts that in observe mode and reviews the false share in
rollout step 2. Using `@microsoft/api-extractor` instead was considered and
left out: it needs a config per package and its report format is not stable
across versions.

`tsc` comes from the repo's own `node_modules/.bin/tsc`, else `npx --no-install
tsc`. With neither, the section is `tool-unavailable`. The override variable is
`AGENT_PRACTICE_SPRAWL_TSC`.

### Function 4: C++ ABI drift

Each `[contracts] cpp_libraries` entry names a built shared library and its
public header folder:

```toml
[contracts]
cpp_libraries = [
  { name = "engine", lib = "build/libengine.so", headers = "include/engine" },
]
```

`contracts/cppabi.py` runs `abidw --headers-dir <headers> <lib>` on the
library built at HEAD and compares it with the stored ABI dump for the
merge-base, using `abidiff --headers-dir1 --headers-dir2 <base.abi> <head.abi>`.
Sprawl does not build C++ itself. The repo's build writes the library, and
Sprawl keeps the base dump at `.sprawl/abi/<name>.abi`, written when the
baseline tightens on the integration branch. With no stored dump, the first
run writes one and reports a note, not a pass.

`abidiff` exit bits decide the result: bit 3, `ABIDIFF_ABI_INCOMPATIBLE_CHANGE`,
gives one `<name>::<symbol>: incompatible` finding per removed or changed
function or variable in its report. Bit 2, a compatible change, is not
reported. Bits 0 and 1, a tool error, make the section `tool-unavailable`.
A missing `abidw` or `abidiff` also does. Override variables:
`AGENT_PRACTICE_SPRAWL_ABIDW` and `AGENT_PRACTICE_SPRAWL_ABIDIFF`.

The pinned tool is libabigail from the distribution package. It is a system
tool, like `cargo`, not a Python dependency.

### Function 4: Rust gate that does not pass silently

A crate listed in `[contracts] rust_required` makes a missing
`cargo-semver-checks` report `tool-unavailable` in `arch-api-break`. A crate
not listed keeps today's quiet skip, so no repo starts failing on upgrade.
`init` lists every crate it finds in `public_packages` under `rust_required`
as a comment, for the overseer to switch on.

### Function 4: section and growth rules

`contracts/check.py` reports section `contract-drift`. TypeScript and C++
findings share it, so a repo with both reads one list. Growth rules follow
`arch-api-break`: a new key fails, a gone key passes and tightens the
baseline. It is a `full` source, not fast: it runs `tsc` twice per package
and a git worktree checkout.

Generated-artifact drift and serde, Pydantic and Zod schema coexistence, also
listed under function 4 in `b-20261212-1112-ea59`, are out of this plan.
`design-data-evolution` covers them as prose today. A later plan can add them
once these two gates have run in observe mode.

### Function 5: the `applies_to` and `enforced_by` keys

An accepted record names what it governs and what holds it:

```yaml
---
status: accepted
date: 2026-12-02
applies_to: [scripts/lib/agent_practice_sprawl/testmodules.py, tests/**]
enforced_by: [section:size-warnings, test:tests/test_test_modules.py]
---
```

- `applies_to` takes globs relative to the repo root, matched with
  `files.matches`.
- `enforced_by` takes typed ids:
  - `section:<name>`: a section a registered source reports.
  - `rule:<id>`: an ast-grep rule id under `rules/` or the repo's own rule
    folders.
  - `test:<path>` or `test:<path>::<name>`: a test file, and a test
    function in it.
  - `lint:<tool>:<code>`: a ruff, basedpyright, clippy or eslint rule code
    the repo turns on. Sprawl checks only the form here, not the tool's config.
  - `manual:<reason>`: no automatic check. It counts as enforced but is listed
    in the note so a reader can see which records rest on review alone.

`adrfront.py` learns to read any list key in the same two forms it reads
`paths:` today, inline `[a, b]` and a dash list. `adrlint.py` rejects an
`enforced_by` id with an unknown type.

### Function 5: findings

`adrtrace.py` reports two sections. Records with status `proposed`,
`rejected` or `superseded` are skipped.

- `adr-trace`, keyed `<record>::<problem>`, valued 1, warn:
  - `no applies_to`: an accepted record names no code. Records dated before
    `[adr_trace] since` are exempt, so an old repo does not wake to a wall of
    findings.
  - `no enforced_by`: same, for checks.
  - `stale glob <glob>`: an `applies_to` glob matches no tracked file.
  - `unknown <id>`: an `enforced_by` id that does not resolve. Ids are
    checked by `adrtrace_ids.py` against the registered section names, the
    rule ids in the rule folders and the test files and `def test_` names.
- `adr-unenforced-edit`, keyed `<record>::<file>`, valued 1, warn: a file
  changed since the merge-base matches an accepted record's `applies_to`,
  and that record's `enforced_by` is empty or only `manual:`. The message
  names the record and says to add an `enforced_by` id or update the record.
  This is the boundary-edit gate: a change to governed code that no check
  holds gets seen.

`check` also writes one info note per run listing, for each changed file, the
accepted records that govern it. The note costs nothing and lets an agent read
the decision before it edits.

Growth rules: `adr-trace` ratchets like the other sections. `adr-unenforced-edit`
is diff-based, so it is not stored in the baseline. It is reported each run
from the current diff, the same way `diffsize` is.

## Tech Stack

Python 3 in `scripts/lib/agent_practice_sprawl` and ast-grep rule files in
`rules/`. External tools run only through `toolgates`: the repo's own `tsc`,
libabigail's `abidw` and `abidiff`, and the existing `cargo semver-checks`.
No new Python dependency.

## Global Constraints

- Docs-only for this plan. Each unit is built by a separate worker in its own
  worktree.
- Observe before enforce: every new section ships at warn.
- A unit that would break a module budget files a decision brief and stops.
- No new Python dependency. libabigail is a system tool found on `PATH`; a
  missing tool gives `tool-unavailable`, never a pass.
- Merge after U1 of `2026-12-18-cycle-scc-private-access.md` and U1 of
  `2026-12-18-owns-writes-toctou.md`, which also edit `config.py`.

## Config keys

| Key | Where | Default | Meaning |
| --- | --- | --- | --- |
| `ts_packages` | `[contracts]` | `[]` | Folders of public TypeScript packages whose declarations are diffed. |
| `cpp_libraries` | `[contracts]` | `[]` | Built shared libraries with `name`, `lib` and `headers`, whose ABI is diffed. |
| `rust_required` | `[contracts]` | `[]` | Crates whose semver gate reports `tool-unavailable` when `cargo-semver-checks` is missing. |
| `since` | `[adr_trace]` | the date `init` or the upgrade runs | Accepted records dated earlier are exempt from `no applies_to` and `no enforced_by`. |
| `rule_dirs` | `[adr_trace]` | `["rules"]` | Folders searched for `rule:` ids. |

`guardrails/config_diff.py` counts as a weakening: removing a `ts_packages`,
`cpp_libraries` or `rust_required` entry, and moving `[adr_trace] since`
later. Each stops a check from seeing something it saw before. Adding entries
is a tightening and needs no approval.

## Severity and rollout

Every new section ships at `severity = "warn"`. A repo moves each one to
`error` with `[sections.<name>] severity = "error"` after it has seen the
results. The order:

1. **Observe.** Release with `contract-drift`, `adr-trace` and
   `adr-unenforced-edit` at warn, and `rust_required` empty. `init` seeds the
   baseline with what exists, so nothing fails on day one.
2. **Review.** Run `check` on this repo, on one consumer repo with a public
   TypeScript package and on one with a C++ shared library. Record per section
   the counts, the false share of declaration-text changes, the run time of
   the `tsc` and `abidiff` gates, and any `tool-unavailable` results in a
   brief. Fix the matching before going further.
3. **Trace this repo.** Add `applies_to` and `enforced_by` to this repo's
   accepted records in `docs/adr`, then fix or accept what `adr-trace`
   finds.
4. **Enforce in this repo.** Set `adr-trace` to error. `adr-unenforced-edit`
   stays at warn: it is a prompt to read a record, and a fail would block
   honest edits to governed code. Set `contract-drift` to error in a consumer
   repo only after step 2 shows its false share is low there.
5. **Default to error.** Change the shipped default only through a separate
   decision brief, after at least two weeks of observe mode in consumer repos.

`adr-trace` and `adr-unenforced-edit` are in the fast tier. They read files
and one `git diff --name-only`, well under the 16-second per-source share in
the `agent-practice-sprawl-source-budget-series-engine` shared fact.
`contract-drift` is in the full tier. Step 2 measures it; if one TypeScript
package takes over 60 seconds, record that in the brief and add a per-package
timeout before step 4.

## Tests

- `tests/contracts/test_tsdecl.py`: a fixture package at two commits;
  removed export, changed signature and optional-to-required each fire; an
  added export does not; whitespace and comment changes do not; a package
  missing at the base is a note; no `tsc` gives `tool-unavailable`. `tsc`
  is faked through `AGENT_PRACTICE_SPRAWL_TSC` writing fixed `.d.ts` files,
  plus one test marked to run only when a real `tsc` is installed.
- `tests/contracts/test_cppabi.py`: `abidiff` faked through its override
  variable with each exit bit and a recorded report; incompatible gives one
  finding per symbol; compatible gives none; error bits give
  `tool-unavailable`; no stored dump writes one and gives a note.
- `tests/test_toolgates.py` gains: a crate in `rust_required` with no
  `cargo-semver-checks` gives `tool-unavailable`; a crate not in it still
  skips quietly.
- `tests/adrtrace/test_trace.py`: each `adr-trace` problem fires and its
  fixed form does not; non-accepted records are skipped; `since` exempts old
  records; each `enforced_by` type resolves or reports `unknown`.
- `tests/adrtrace/test_unenforced_edit.py`: a changed governed file with no
  check fires; with a `section:` id it does not; with only `manual:` it
  does; the info note lists governing records.
- `tests/test_adrlint.py` gains: list keys parse in both forms; an unknown
  `enforced_by` type is a lint problem.
- `tests/core/config`: `[contracts]` and `[adr_trace]` parsing and defaults,
  and a `cpp_libraries` entry missing a field.
- `tests/guardrails`: removing a contracts entry or moving `since` later is
  a weakening.

## Sprawl budget impact

Two new modules, `agent_practice_sprawl.contracts` and
`agent_practice_sprawl.adrtrace`, and their test modules `tests.contracts`
and `tests.adrtrace`. That is four new modules, under the `[plans]
new_modules` limit of 6. Unit U1 adds their charters. `contracts` gets
`capabilities = ["subprocess"]`, as `inspect` has.

`inspect` takes only the Rust change. `adrs` takes only the list-key parse
and the id type check, about 40 lines; that breaks its budget of 255, so U5
files a decision brief for a raise to 300 before it starts, as the Global
Constraints require.

| Module | Planned new lines |
| --- | --- |
| `agent_practice_sprawl.contracts` | 480 |
| `agent_practice_sprawl.adrtrace` | 300 |
| `agent_practice_sprawl.adrs` | 40 |
| `agent_practice_sprawl.inspect` | 20 |
| `agent_practice_sprawl.core` | 70 |
| `agent_practice_sprawl.checks` | 25 |
| `agent_practice_sprawl.guardrails` | 20 |
| `rules` | 60 |
| Tests and fixtures | 950 |

The baseline gains two stored sections, `contract-drift` and `adr-trace`.
This repo's `max_exceptions` of 246 stays unchanged.

## Complexity budget

| Item | Budget | Planned | Over by | Reason |
| --- | --- | --- | --- | --- |
| New modules or packages | 6 | 4 | 0 | `contracts`, `adrtrace` and their test modules. |
| New external services or daemons | 0 | 0 | 0 | None. |
| New protocols or wire formats | 0 | 0 | 0 | Only new baseline sections, config keys and two front matter keys. The stored ABI dump is libabigail's own format. |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | The gates use `toolgates` as it is. |
| New lines | 2000 | 1965 | 0 | About 1015 in source and rules, 950 in tests, split as in the table above. |

## Library search

not needed: no new library is added. libabigail's `abidiff` is the standard ABI diff for ELF
shared libraries and is adopted as a system tool, not reimplemented.
`@microsoft/api-extractor` was weighed for TypeScript and left out for its
per-package config and unstable report format; the repo's own `tsc` plus an
ast-grep symbol diff needs nothing new. No library covers ADR traceability
against Sprawl's sections and rules.

## Units

Each unit can be built in its own worktree once the units it depends on have
merged. U1 must land first because plan-lint and the module budget check need
the new charters.

| id | title | modules | depends_on | skeleton | check |
| --- | --- | --- | --- | --- | --- |
| U1 | Add charters for `contracts`, `adrtrace` and their test modules, and the `[contracts]` and `[adr_trace]` tables with defaults | agent_practice_sprawl.core | | yes | `just test tests/boundaries/test_charters.py tests/budget_guard/test_ceiling.py tests/budget_guard/test_redesign.py tests/budget_guard/test_wiring.py tests/edgecheck/test_boundary_edges.py tests/edgecheck/test_rust_dot.py tests/guardrails/test_caps_expiry.py tests/guardrails/test_hard_limits.py tests/guardrails/test_radar.py tests/guardrails/test_splits.py tests/guardrails/test_weakening.py tests/portfolio/test_packages.py tests/portfolio/test_placement.py tests/portfolio/test_scan.py tests/portfolio/test_supply.py tests/rulegen/test_generate.py tests/test_adrlint.py tests/test_arch_abstractions.py tests/test_arch_history.py tests/test_arch_leftovers.py tests/test_arch_literals.py tests/test_astgrep.py tests/test_cli.py tests/test_compare.py tests/test_config.py tests/test_diffsize.py tests/test_diffsize_base.py tests/test_duplication.py tests/test_exceptions.py tests/test_fanout_perf_lints.py tests/test_function_smells.py tests/test_generated_globs.py tests/test_generated_hook.py tests/test_graph.py tests/test_graph_upgrade.py tests/test_history.py tests/test_hook_wiring.py tests/test_init_proposal.py tests/test_licenses.py tests/test_lines.py tests/test_moved_consumers.py tests/test_moves.py tests/test_perf.py tests/test_planlint_modules.py tests/test_privacy_access.py tests/test_privacy_deprecations.py tests/test_renamed.py tests/test_repo_checks.py tests/test_reuse_internals.py tests/test_reuse_rules.py tests/test_root.py tests/test_scope_compare.py tests/test_scope_graph.py tests/test_size_warnings.py tests/test_smell_catalogue.py tests/test_smells_astgrep.py tests/test_smells_compare.py tests/test_smells_python.py tests/test_smells_ts.py tests/test_sources.py tests/test_test_modules.py tests/test_toolgates.py` |
| U2 | TypeScript declaration diff and C++ abidiff gates, and the `contract-drift` source registered in `check` | agent_practice_sprawl.checks | U1 | no | `just test tests/budget_guard/test_ceiling.py tests/edgecheck/test_boundary_edges.py tests/guardrails/test_caps_expiry.py tests/test_arch_abstractions.py tests/test_arch_history.py tests/test_arch_leftovers.py tests/test_arch_literals.py tests/test_cli.py tests/test_compare.py tests/test_exceptions.py tests/test_generated_globs.py tests/test_graph_upgrade.py tests/test_licenses.py tests/test_moves.py tests/test_perf.py tests/test_repo_checks.py tests/test_reuse_internals.py tests/test_reuse_rules.py tests/test_scope_compare.py tests/test_scope_first_check.py tests/test_size_warnings.py tests/test_smells_astgrep.py tests/test_smells_compare.py tests/test_smells_python.py tests/test_sources.py tests/test_stop_hook.py tests/test_toolgates.py` |
| U3 | `rust_required` makes a missing `cargo-semver-checks` `tool-unavailable` | agent_practice_sprawl.inspect | U1 | no | `just test tests/test_toolgates.py tests/test_repo_checks.py tests/test_arch_abstractions.py tests/test_arch_history.py tests/test_arch_leftovers.py tests/test_arch_literals.py tests/portfolio/test_helpers.py` |
| U4 | Contracts entries and `[adr_trace] since` counted as weakenings | agent_practice_sprawl.guardrails | U1 | no | `just test tests/guardrails/test_caps_expiry.py tests/guardrails/test_hard_limits.py tests/guardrails/test_radar.py tests/guardrails/test_splits.py tests/guardrails/test_weakening.py` |
| U5 | List keys in ADR front matter and the `enforced_by` type lint | agent_practice_sprawl.adrs | U1 | no | `just test tests/test_adrlint.py` |
| U6 | `adr-trace` and `adr-unenforced-edit` sources, and the governing-records note | agent_practice_sprawl.checks | U5 | no | `just test tests/budget_guard/test_ceiling.py tests/edgecheck/test_boundary_edges.py tests/guardrails/test_caps_expiry.py tests/test_arch_abstractions.py tests/test_arch_history.py tests/test_arch_leftovers.py tests/test_arch_literals.py tests/test_cli.py tests/test_compare.py tests/test_exceptions.py tests/test_generated_globs.py tests/test_graph_upgrade.py tests/test_licenses.py tests/test_moves.py tests/test_perf.py tests/test_repo_checks.py tests/test_reuse_internals.py tests/test_reuse_rules.py tests/test_scope_compare.py tests/test_scope_first_check.py tests/test_size_warnings.py tests/test_smells_astgrep.py tests/test_smells_compare.py tests/test_smells_python.py tests/test_sources.py tests/test_stop_hook.py tests/test_toolgates.py` |

U2 and U6 put most of their code in the new modules U1 creates. Their
`modules` cell names only modules already in `agent-practice-sprawl.toml`,
because plan-lint accepts no others. After U1, three workers can run in
parallel: one on U2 and U3, one on U4, one on U5 then U6.

After U2 and U6 merge, the lead runs the observe-mode review in step 2 of the
rollout and records the counts and timing in a brief. Step 3, tracing this
repo's records, is a docs change any worker can make once U6 lands.

## Decisions

- TypeScript drift diffs emitted `.d.ts` text per export. No type-level
  compatibility analysis: a coarse report in observe mode beats a new
  dependency.
- C++ drift compares built libraries only. Sprawl never runs the repo's C++
  build; the base dump is stored under `.sprawl/abi/`.
- The Rust gate keeps its quiet skip unless a crate is listed in
  `rust_required`, so no repo starts failing on upgrade.
- Traceability lives in two front matter keys on the record, not in
  `agent-practice-sprawl.toml`. The decision and its scope stay in one file.
- `adr-unenforced-edit` stays at warn even in enforce mode. It prompts a read;
  it must not block an edit.
- Everything starts at warn. Moving the shipped default to error needs its own
  decision brief.

## Verification

- Every unit adds its tests before its code.
- `scripts/agent-practice-sprawl check --root . --no-update` stays at 0 fail
  after each unit.
- `just ci` is the gate for every unit. Run
  `scripts/agent-practice-sprawl plan-lint` on this plan when it changes.
