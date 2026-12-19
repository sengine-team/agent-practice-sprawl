---
kind: plan
status: active
created: 2026-12-18
last_verified: 2026-12-18
---

# Module cycles, C++ include edges and cross-module private access

## Agent Index

- **Kind:** plan
- **Status:** active
- **Read when:** building the module-cycle check, the C++ include graph, the private-symbol access check or the deprecation-attribute check.
- **Search terms:** module-cycles, SCC, Tarjan, C++ include graph, private-symbol access, deprecation attribute, h-20261218-2249-7e13, b-20261212-1112-ea59

## Goal

Build two of the eight fitness functions ranked in `b-20261212-1112-ea59`, which
`b-20261218-2246-4e93` found unbuilt:

1. Function 1: a module-cycle check that works the same way in every language
   Sprawl reads, and a C++ include graph that feeds both that check and the
   existing charter boundary check.
2. Function 7: a check for one module using another module's private symbols,
   and a check that code marked for removal carries its language's deprecation
   attribute and gains no new callers.

Both start as warnings. They become errors only after a repo has run them in
observe mode and accepted or fixed what they found.

## What exists today

The plan reuses what Sprawl already has. It does not rebuild any of it.

- `graph.py` reads file-to-file import edges from grimp for Python and from
  dependency-cruiser for TypeScript. `edgecheck/edges.py` adds shell edges from
  `shscan`, and `edgecheck/rust.py` reads Rust edges from cargo-modules.
- Only Rust has a cycle check: the cargo-modules rule in `rulegen/native.py`.
  No check finds a cycle between charter modules.
- `rules/imports/cpp.yml` captures only `#include <x>`. Quoted includes, which
  name the project's own headers, are skipped, so C++ has no internal edges.
- The `public` charter key already lists the files other modules may import.
  `edgecheck` reports an import of any other file as a boundary finding. That
  covers file-level privacy in Python, TypeScript, Rust and shell.
- `rules/internals/internals-private.yml` matches `obj._name` in Python, but
  `reuse/internals.py` keeps only objects imported from third-party packages.
  Access to the repo's own private names is never reported.
- `shim_modules.py` finds compat markers and module-level `DeprecationWarning`
  calls. Nothing checks for a deprecation attribute or counts callers of
  deprecated code.

## Architecture

Two new modules hold the new logic. Each reads the graph or the shared ast-grep
scan that `check` already builds, so neither adds a tool run to the fast tier.

| Part | Owner | Why |
| --- | --- | --- |
| Quoted-include rule `import-cpp-local` | `rules` (`rules/imports/cpp.yml`) | Rule files live there and ship in the wheel. |
| Resolving a quoted include to a repo file | `agent_practice_sprawl.cycles` (new `cycles/cpp_includes.py`) | It is the first consumer of C++ edges. `edgecheck` imports it to judge them. |
| C++ edges in the boundary check | `agent_practice_sprawl.edgecheck` (`edges.py`) | It already judges every other language's edges against charters. |
| Collapsing file edges to module edges, Tarjan SCC | `agent_practice_sprawl.cycles` (new `cycles/scc.py`) | One graph algorithm, separate from charter rules. |
| `module-cycles` measurement and findings | `agent_practice_sprawl.cycles` (new `cycles/check.py`) | Follows the `edgecheck/check.py` source pattern. |
| Own-repo private-symbol rules | `rules` (new `rules/privacy/*.yml`) | Rule files live there. |
| `private-access` and `deprecated-callers` findings | `agent_practice_sprawl.privacy` (new package) | A new concern; `reuse` and `inspect` are about other questions and near their budgets. |
| New config keys | `agent_practice_sprawl.core` (`config.py`) | It owns config parsing. |
| Registering the two sources in `check` | `agent_practice_sprawl.checks` (`sources.py`) | It owns the source list. |

Dependency direction: `checks` imports `cycles` and `privacy`. `edgecheck`
imports `cycles.cpp_includes`. `cycles` and `privacy` import only `core`,
`astgrep` and `graph`. Neither imports `checks` or `edgecheck`, so the new code
adds no cycle of its own.

### Function 1: module cycles

`cycles/scc.py` takes the file edges of every language, maps each file to its
charter module with `module_of`, drops edges inside one module, and runs an
iterative Tarjan SCC over the module graph. It is iterative so that a deep graph
cannot hit Python's recursion limit. An SCC of two or more modules is a cycle. A
self-loop cannot occur because same-module edges are dropped.

The check is cross-language because every edge lands in one module graph. A
Python module and a shell module that import each other form a cycle, the same
as two Python modules.

Each cycle is one baseline entry in section `module-cycles`. The key is the
sorted module names joined with `+`. The value is the number of module edges
inside the SCC. The finding text names one shortest edge per hop, with the file
pair, so the reader can see where to cut. Growth rules follow the other
ratchets: a new key fails, a larger value fails, a smaller value or a gone key
passes and tightens the baseline.

The `unassigned` and `tests` catch-all modules are left out of the graph, since
they hold no design boundary.

### Function 1: C++ include edges

A new rule `import-cpp-local` captures quoted includes. `cycles/cpp_includes.py`
resolves each one in this order and stops at the first file that exists:

1. The including file's own folder.
2. Each folder in the new `[graph] cpp_include_dirs` key, in order.
3. Each `-I` folder from `compile_commands.json` when
   `[graph] cpp_compile_commands` names one.

An include that resolves nowhere becomes an info note in `graph-notes`, not an
edge. It is never a failure, since generated headers often do not exist before
a build.

These edges then reach both checks: `module-cycles` through the shared graph,
and the boundary check through `edgecheck/edges.py`. The existing `may_import`,
`public` and `layer` keys then cover C++ with no new charter key. A header not
in the target module's `public` list is private.

### Function 7: private-symbol access

A private symbol is one the language or a naming rule marks as internal, used
from a different charter module. File-level privacy is already the `public`
key's job, so these rules look only at symbols inside files that are public.

| Language | Private symbol | Rule |
| --- | --- | --- |
| Python | A name starting with one `_`, imported with `from m import _x` or read as `m._x` where `m` is a repo module | `privacy-python-import`, `privacy-python-attr` |
| TypeScript | An export whose JSDoc carries `@internal` | `privacy-ts-internal-export`, matched against imported names |
| Rust | A `pub` item marked `#[doc(hidden)]` | `privacy-rust-hidden` |
| C++ | A name in a `detail` or `internal` namespace | `privacy-cpp-detail` |

`privacy/access.py` joins the rule matches with the module map. A use counts
only when the defining file and the using file are in different modules. Test
files that test their own module are exempt, matched with the existing
`module_of_test`.

Findings go to section `private-access`, keyed by `user-module -> owner-module:
symbol`, valued by the number of use sites. A charter `exceptions` entry with a
reason and an expiry can keep one, as it does for imports today.

### Function 7: deprecation attributes

`privacy/deprecations.py` reads two things:

- The deprecation attribute in each language: `@deprecated` or
  `@warnings.deprecated` in Python, `/** @deprecated */` in TypeScript,
  `#[deprecated]` in Rust and `[[deprecated]]` in C++. New rules in
  `rules/privacy/deprecated.yml` match each one.
- The shim modules `shim_modules.py` already finds.

It reports two sections:

- `deprecated-callers`, keyed by the deprecated symbol, valued by the number of
  call or import sites in other modules. The ratchet only lets the count fall,
  so no new code starts depending on something on its way out.
- `shim-without-deprecation`, keyed by the shim file. It lists each shim
  that has a compat marker but no deprecation attribute on its exports. Without the attribute,
  callers' compilers and type checkers never warn them.

## Tech Stack

Python 3 in `scripts/lib/agent_practice_sprawl`, ast-grep rule files in `rules/`,
and the graph tools Sprawl already runs: grimp, dependency-cruiser,
cargo-modules and shfmt. No new tool.

## Global Constraints

- Docs-only for this plan. Each unit is built by a separate worker in its own
  worktree.
- Observe before enforce: every new section ships at warn.
- A unit that would break a module budget files a decision brief and stops.
- No new dependency and no new external tool.

## Config keys

| Key | Where | Default | Meaning |
| --- | --- | --- | --- |
| `cpp_include_dirs` | `[graph]` | `[]` | Folders to resolve quoted includes against, after the including file's folder. |
| `cpp_compile_commands` | `[graph]` | unset | Path to `compile_commands.json` for extra `-I` folders. |
| `cycles_allowed` | `[[module]]` | `[]` | Modules this one may share a cycle with, each with a `reason`. The overseer sets it, as with `owns`. A cycle whose every member lists the others is reported as info. |
| `private_prefixes` | `[privacy]` | `["_"]` | Python name prefixes that mark a private symbol. |
| `private_namespaces` | `[privacy]` | `["detail", "internal"]` | C++ namespaces that mark a private symbol. |

`cycles_allowed` is the only new charter key. It needs the overseer, so
`guardrails/weakening.py` must count adding an entry as a weakening, the same
as widening `may_import`.

## Severity and rollout

Every new section ships at `severity = "warn"`. A repo moves each one to
`error` with `[sections.<name>] severity = "error"` after it has seen the
results. The order:

1. **Observe.** Release with all four sections at warn. `init` seeds the
   baseline with what exists, so nothing fails on day one.
2. **Review.** Run `check` on this repo and on two consumer repos, one with C++
   and one with TypeScript. Record the counts and any false matches in a brief.
   Fix the rules before going further.
3. **Enforce in this repo.** Set `module-cycles` and `private-access` to error
   in `agent-practice-sprawl.toml`. The deprecation sections stay at warn
   until a removal is planned.
4. **Default to error.** Change the shipped default only through a separate
   decision brief, after at least two weeks of observe mode in consumer repos.

The new sections are in the fast tier: they read the graph and the shared
ast-grep scan. Resolving through `compile_commands.json` reads one file. The
`agent-practice-sprawl-source-budget-series-engine` shared fact puts each fast
source at about 16 seconds. Neither new source should need more than one second
on this repo. The observe-mode review in step 2 measures it.

## Tests

- `tests/cycles/test_scc.py`: Tarjan on hand-built graphs. An acyclic graph, one
  two-module cycle, two separate cycles, a cycle through three languages, a
  10 000-node chain to prove no recursion limit, and same-module edges dropped.
- `tests/cycles/test_cpp_includes.py`: the three resolution steps in order,
  an unresolved include becoming a note, and a header outside `public` becoming
  a boundary finding.
- `tests/cycles/test_check.py`: baseline growth. A new cycle fails, a larger
  one fails, a smaller one passes, `cycles_allowed` turns it to info.
- `tests/privacy/test_access.py`: one fixture per language row, a same-module
  use ignored, a test file in its own module ignored, an `exceptions` entry
  honored until it expires.
- `tests/privacy/test_deprecations.py`: each language's attribute recognized,
  callers counted only across modules, a shim with a marker but no attribute
  reported.
- `tests/fixtures/rules/`: ast-grep rule tests for every new rule file, run by
  the existing rule test.
- `tests/guardrails`: adding a `cycles_allowed` entry is a weakening.

## Sprawl budget impact

Two new modules, `agent_practice_sprawl.cycles` and `agent_practice_sprawl.privacy`,
each with a test module. That is four new modules, under the `[plans]
new_modules` limit of 6. Unit U1 adds their charters.

`agent_practice_sprawl.edgecheck` measures 859 raw lines against a budget of 800,
and `agent_practice_sprawl.inspect` 1682 raw against 1553, so neither can take
the new logic. `edgecheck` gains only the call that adds C++ edges, under 30
lines. If that breaks its budget, the U4 worker asks the overseer for a raise
in a decision brief rather than moving code.

| Module | Planned new lines |
| --- | --- |
| `agent_practice_sprawl.cycles` | 350 |
| `agent_practice_sprawl.privacy` | 400 |
| `agent_practice_sprawl.core` | 60 |
| `agent_practice_sprawl.edgecheck` | 30 |
| `agent_practice_sprawl.checks` | 20 |
| `agent_practice_sprawl.guardrails` | 15 |
| `rules` | 150 |
| Tests and fixtures | 900 |

The baseline gains four sections. This repo's `max_exceptions` of 246 stays
unchanged: any cycle the first run finds is fixed or accepted with expiry, not
added as an exception.

## Complexity budget

| Item | Budget | Planned | Over by | Reason |
| --- | --- | --- | --- | --- |
| New modules or packages | 6 | 4 | 0 | `cycles`, `privacy` and a test module for each. |
| New external services or daemons | 0 | 0 | 0 | None. |
| New protocols or wire formats | 0 | 0 | 0 | Only new baseline sections and config keys. |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | None. |
| New lines | 2000 | 1925 | 0 | About 1025 in source and rules, 900 in tests, split as in the table above. |

## Library search

not needed: Tarjan's SCC algorithm is about 40 lines and grimp, dependency-cruiser,
cargo-modules and ast-grep already supply every edge and symbol match. networkx
would add a dependency for one function, and import-linter's own cycle contract
covers only Python.

## Units

Each unit can be built in its own worktree once the units it depends on have
merged. U1 must land first because plan-lint and the module budget check need
the new charters.

| id | title | modules | depends_on | skeleton | check |
| --- | --- | --- | --- | --- | --- |
| U1 | Add charters for the two new modules and their test modules, and the new config keys with defaults | agent_practice_sprawl.core | | yes | `just test tests/boundaries/test_charters.py tests/budget_guard/test_ceiling.py tests/budget_guard/test_redesign.py tests/budget_guard/test_wiring.py tests/edgecheck/test_boundary_edges.py tests/edgecheck/test_rust_dot.py tests/guardrails/test_caps_expiry.py tests/guardrails/test_hard_limits.py tests/guardrails/test_radar.py tests/guardrails/test_splits.py tests/guardrails/test_weakening.py tests/portfolio/test_packages.py tests/portfolio/test_placement.py tests/portfolio/test_scan.py tests/portfolio/test_supply.py tests/rulegen/test_generate.py tests/test_adrlint.py tests/test_arch_abstractions.py tests/test_arch_history.py tests/test_arch_leftovers.py tests/test_arch_literals.py tests/test_astgrep.py tests/test_cli.py tests/test_compare.py tests/test_config.py tests/test_diffsize.py tests/test_diffsize_base.py tests/test_duplication.py tests/test_exceptions.py tests/test_fanout_perf_lints.py tests/test_function_smells.py tests/test_generated_globs.py tests/test_generated_hook.py tests/test_graph.py tests/test_graph_upgrade.py tests/test_history.py tests/test_hook_wiring.py tests/test_init_proposal.py tests/test_licenses.py tests/test_lines.py tests/test_moved_consumers.py tests/test_moves.py tests/test_perf.py tests/test_planlint_modules.py tests/test_privacy_access.py tests/test_privacy_deprecations.py tests/test_renamed.py tests/test_repo_checks.py tests/test_reuse_internals.py tests/test_reuse_rules.py tests/test_root.py tests/test_scope_compare.py tests/test_scope_graph.py tests/test_size_warnings.py tests/test_smell_catalogue.py tests/test_smells_astgrep.py tests/test_smells_compare.py tests/test_smells_python.py tests/test_smells_ts.py tests/test_sources.py tests/test_test_modules.py tests/test_toolgates.py` |
| U3 | `import-cpp-local` rule and include resolution | rules | U1 | no | `just test` |
| U4 | C++ edges in the boundary check | agent_practice_sprawl.edgecheck | U3 | no | `just test tests/edgecheck/test_boundary_edges.py tests/edgecheck/test_rust_dot.py tests/rulegen/test_generate.py` |
| U5 | Iterative Tarjan SCC over module edges, and the `module-cycles` source, findings and `cycles_allowed` | agent_practice_sprawl.checks | U1, U3 | no | `just test tests/budget_guard/test_ceiling.py tests/edgecheck/test_boundary_edges.py tests/guardrails/test_caps_expiry.py tests/test_arch_abstractions.py tests/test_arch_history.py tests/test_arch_leftovers.py tests/test_arch_literals.py tests/test_cli.py tests/test_compare.py tests/test_exceptions.py tests/test_generated_globs.py tests/test_graph_upgrade.py tests/test_licenses.py tests/test_moves.py tests/test_perf.py tests/test_repo_checks.py tests/test_reuse_internals.py tests/test_reuse_rules.py tests/test_scope_compare.py tests/test_scope_first_check.py tests/test_size_warnings.py tests/test_smells_astgrep.py tests/test_smells_compare.py tests/test_smells_python.py tests/test_sources.py tests/test_stop_hook.py tests/test_toolgates.py` |
| U6 | Private-symbol rules and `private-access` source | rules | U1 | no | `just test` |
| U7 | Deprecation rules, `deprecated-callers` and `shim-without-deprecation` | rules | U6 | no | `just test` |
| U8 | `cycles_allowed` counted as a weakening | agent_practice_sprawl.guardrails | U5 | no | `just test tests/guardrails/test_caps_expiry.py tests/guardrails/test_hard_limits.py tests/guardrails/test_radar.py tests/guardrails/test_splits.py tests/guardrails/test_weakening.py` |

U5, U6 and U7 put most of their code in the new `cycles` and `privacy`
modules that U1 creates. Their `modules` cell names only modules already in
`agent-practice-sprawl.toml`, because plan-lint accepts no others, plus the
test modules whose tests import what the unit changes. Two workers can run in
parallel after U1: one on U3, U4, U5 and U8, one on U6 and U7.

After U4, U5 and U7 merge, the lead runs the observe-mode review in step 2 of
the rollout and records the counts and timing in a brief. That is a run, not a
code unit.

## Decisions

- One cycle check over the module graph, not one per language tool. Rust keeps
  its cargo-modules rule because it also catches cycles inside a crate.
- C++ privacy rides on the existing `public` key. No new header-visibility key.
- Symbol privacy uses each language's own marker. No new annotation format.
- Everything starts at warn. Moving the shipped default to error needs its own
  decision brief.

## Verification

- Every unit adds its tests before its code.
- `scripts/agent-practice-sprawl check --root . --no-update` stays at 0 fail
  after each unit.
- `just ci` is the gate for every unit. Run
  `scripts/agent-practice-sprawl plan-lint` on this plan when it changes.
