---
kind: plan
status: active
created: 2026-12-18
last_verified: 2026-12-18
---

# C++ structural parity, shallow modules, fan-in and fan-out limits, and cohesion

## Agent Index

- **Kind:** plan
- **Status:** active
- **Read when:** building C++ pass-through, re-export or public-surface rules, the shallow-module check, static fan-in and fan-out limits, or the module cohesion metric.
- **Search terms:** C++ parity, shallow module, deletion test, deep module, fan-in, fan-out, max_fan_in, max_fan_out, cohesion, module-split, h-20261218-2249-7e13, b-20261212-1112-ea59, b-20261218-2246-4e93

## Goal

Build function 6 of the eight fitness functions ranked in
`b-20261212-1112-ea59`, and the two metrics that `b-20261218-2246-4e93` found
missing:

1. Function 6, part one: C++ gets the structural rules that Python,
   TypeScript and Rust already have, so a C++ repo is judged on the same
   sections.
2. Function 6, part two: a shallow-module check. It applies the deletion
   test: a module whose public surface is nearly as large as its code, or
   whose code is mostly pass-throughs, would cost little to delete and inline
   into its callers.
3. Static fan-in and fan-out limits per module, read from the import graph,
   not from git history.
4. A cohesion metric per module: whether the module's own files depend on
   each other or fall into unrelated groups.

All four start as warnings. They become errors only after a repo has run them
in observe mode and accepted or fixed what they found.

## What exists today

The plan reuses what Sprawl already has. It does not rebuild any of it.

- `rules/architecture/passthrough.yml` matches pass-through functions in
  Python, TypeScript, TSX, JavaScript and Rust. It has no C++ rule, so
  `arch-passthrough` and `arch-middle-man` never fire on C++.
- `rules/architecture/reexport.yml` and `rules/architecture/statement.yml`
  have no C++ rules either.
- `rules/surface/` reads public exports for Python, TypeScript and Rust. C++
  has none, so Sprawl cannot count a C++ module's public surface.
- `rules/architecture/abstractions/cpp.yml` and `abstractions._cpp_bases`
  already cover `arch-single-impl` for C++. The smell catalogue covers C++ for
  every smell except `cognitive-complexity`, `skipped-test` and the
  Python-only ones.
- `graph.module_edges` already turns file edges into module crossings.
  `arch_history.py` reports a change-coupling hub from git co-change fan-in
  and fan-out, but it is history-based. No check limits the number of modules
  that import a module or that a module imports.
- No check measures cohesion.
- `rules/imports/cpp.yml` captures only `#include <x>`, so C++ has no internal
  edges today. The merged plan `2026-12-18-cycle-scc-private-access.md` adds
  quoted includes in its U3 and C++ edges in its U4. This plan's fan and
  cohesion checks get C++ edges from that work and must merge after it.

## Architecture

One new module, `agent_practice_sprawl.modshape`, holds the shallow-module,
fan and cohesion logic. It reads the shared ast-grep scan, the lizard function
metrics and the file import graph that `check` already builds, so it adds no
tool run to the fast tier.

| Part | Owner | Why |
| --- | --- | --- |
| C++ pass-through and method rules | `rules` (`rules/architecture/passthrough.yml`) | Rule files live there and ship in the wheel. |
| C++ re-export and statement rules | `rules` (`reexport.yml`, `statement.yml`) | Same reason. |
| C++ public-surface rule `export-cpp` | `rules` (new `rules/surface/export-cpp.yml`) | Same reason. |
| C++ parameter text in pass-through matching | `agent_practice_sprawl.inspect` (`passthroughs.py`) | It already compares parameter and argument text for the other languages. |
| Public surface size and the shallow-module findings | `agent_practice_sprawl.modshape` (new `modshape/shallow.py`) | A new concern. `inspect` is near its budget of 1553. |
| Fan-in and fan-out counts and findings | `agent_practice_sprawl.modshape` (new `modshape/fan.py`) | It reads module crossings, as cohesion does. |
| Cohesion metric and findings | `agent_practice_sprawl.modshape` (new `modshape/cohesion.py`) | Same graph, same module. |
| Registering the sources in `check` | `agent_practice_sprawl.checks` (`sources.py`) | It owns the source list. |
| New config keys | `agent_practice_sprawl.core` (`config.py`) | It owns config parsing. |
| Raising a fan limit or lowering the cohesion floor counted as a weakening | `agent_practice_sprawl.guardrails` (`config_diff.py`) | It owns the no-weakening gate. |

Dependency direction: `checks` imports `modshape`. `modshape` imports only
`core`, `astgrep`, `graph` and the `functions` metrics. It imports neither
`checks` nor `inspect`, so it adds no cycle.

### C++ structural parity

Each new rule follows the shape of its siblings in the same file, so the
Python code that reads the matches needs no new branch except where noted.

| Section | New C++ rule | Matches |
| --- | --- | --- |
| `arch-passthrough` | `arch-passthrough-cpp` | A function or method definition whose body is one `return f(args);` or `f(args);` |
| `arch-middle-man` | `arch-method-cpp` | Each method definition inside a `class` or `struct` body, and each out-of-line `C::m` definition |
| `arch-reexport` | `arch-reexport-cpp` | A header whose only top-level items are `#include` lines, `#pragma once` and include guards: a forwarding header |
| statement rules | `arch-statement-cpp` | The same statement kinds as `statement.yml` matches for Rust |
| public surface | `export-cpp` | In a header: a function declaration, a `class` or `struct`, an `enum`, a `using` alias or a `constexpr` variable at namespace scope, outside a private namespace |

`passthroughs.parameter_names` drops C++ types, `const`, `&`, `&&` and default
values, and keeps the name. It drops `this->` from an argument. A
`std::forward<T>(x)` or `std::move(x)` argument counts as forwarding `x`.
Constructors, destructors, operators and `virtual` overrides are left out by
the rules, as constructors and decorated functions are in Python.

`export-cpp` uses the `private_namespaces` key from the cycle plan's
`[privacy]` table, default `["detail", "internal"]`, so one key marks C++
private code for both checks.

Two parity gaps stay open on purpose, and the plan records them in
`docs/checks.md`:

- `cognitive-complexity` has no C++ or Rust source. complexipy is Python-only,
  and lizard gives cyclomatic complexity and nesting depth, which
  `deep-nesting` and `hard_max_cyclomatic` already use.
- `arch-dead-code` has no C++ tool. Finding unused C++ needs a compiler
  database and clang, which is a new external tool.

### The shallow-module check

The deletion test asks: if this module were deleted and its code inlined into
its callers, would the callers get more complex? A deep module hides a lot of
code behind a small surface, so deleting it would spread that code around. A
shallow module has a surface about as large as its code, so deleting it costs
nothing. `modshape/shallow.py` scores each charter module three ways from data
Sprawl already has.

| Measure | How it is read | Shallow when |
| --- | --- | --- |
| Depth | Code lines from lizard `nloc`, divided by the number of public symbols from `rules/surface` | below `[modshape] min_depth`, default 15 |
| Forwarding share | Pass-through functions from `arch-passthrough`, divided by all functions in the module | at or above `[modshape] max_forwarding`, default 0.5 |
| Single caller | Modules that import this one, from `graph.module_edges` | exactly one, and the module has under `[modshape] min_lines` code lines, default 80 |

A module is reported when two of the three measures say shallow. One alone
is too weak: a small utility module has low depth by design, and one caller
is normal for a new module. The finding names which two fired and the numbers
behind them, and suggests inlining the module into its caller or merging it
with a neighbor.

Section `module-shallow`, keyed by module name, valued 1. A module with no
public symbols is skipped, since its depth has no meaning. Test modules, the
`tests` and `unassigned` catch-all modules, and modules whose charter has
`entry = true` are skipped.

### Static fan-in and fan-out limits

`modshape/fan.py` reads the module crossings from `graph.module_edges` over
the file edges of every language. Fan-in is the number of distinct charter
modules that import a module. Fan-out is the number it imports.

- Section `module-fan-out`, keyed by module, valued by fan-out. It fires when
  fan-out is above the module's `max_fan_out`, or the `[modshape]` default of
  8 when the charter sets none.
- Section `module-fan-in`, keyed by module, valued by fan-in. It fires when
  fan-in is above `max_fan_in`, default 12, and the module is not a stable
  base. A module with no outgoing edges to other repo modules, such as `core`,
  is a stable base and is expected to have high fan-in; it is skipped.

A module with both fan-in and fan-out above half their limits is a static hub.
`modshape` adds an info note for it in `graph-notes`, next to the history hub
that `arch_history.py` reports, so a reader can compare the two.

`unassigned` counts as a module for edges but is never reported itself.
Test modules are left out of both counts: a test importing a module does not
make the module harder to change.

### The cohesion metric

`modshape/cohesion.py` looks at the files inside one module and the import
edges between them. Two measures:

- Components: the number of connected groups the module's files form when
  each internal edge is treated as undirected. Two files also join when both
  are imported by the same outside module, since a shared consumer is a reason
  to keep them together.
- Cohesion: internal edges divided by the most internal edges the files could
  have, `n - 1` for `n` files. It is capped at 1. This rewards a module whose
  files are linked without rewarding a dense tangle.

Section `module-cohesion`, keyed by module, valued by the number of
components. It fires when a module of three or more files splits into two or
more components, or when cohesion is below `[modshape] min_cohesion`, default
0.5. The finding lists the files in each component. That list is the split
the module's charter would need, and it is the evidence the
`design-module-boundaries` skill asks for before a split.

Single-file modules are skipped. A module whose files are all `__init__.py`
re-exports or headers is skipped, since their edges are the module's own
surface.

## Tech Stack

Python 3 in `scripts/lib/agent_practice_sprawl` and ast-grep rule files in
`rules/`. No new tool.

## Global Constraints

- Docs-only for this plan. Each unit is built by a separate worker in its own
  worktree.
- Observe before enforce: every new section ships at warn.
- A unit that would break a module budget files a decision brief and stops.
- No new dependency and no new external tool.
- Merge the fan and cohesion units after U4 of
  `2026-12-18-cycle-scc-private-access.md`, which adds C++ edges. U1 here also
  edits `config.py`, so it merges after that plan's U1 and after U1 of
  `2026-12-18-owns-writes-toctou.md`.

## Config keys

| Key | Where | Default | Meaning |
| --- | --- | --- | --- |
| `max_fan_in` | `[[module]]` | unset | This module's fan-in limit. Unset uses `[modshape] max_fan_in`. |
| `max_fan_out` | `[[module]]` | unset | This module's fan-out limit. Unset uses `[modshape] max_fan_out`. |
| `entry` | `[[module]]` | `false` | The module is a program entry point, such as the CLI. It is skipped by the shallow check and fan-out is not limited. |
| `max_fan_in` | `[modshape]` | `12` | Default fan-in limit. |
| `max_fan_out` | `[modshape]` | `8` | Default fan-out limit. |
| `min_depth` | `[modshape]` | `15` | Code lines per public symbol below which a module counts as shallow on depth. |
| `max_forwarding` | `[modshape]` | `0.5` | Share of pass-through functions at which a module counts as shallow on forwarding. |
| `min_lines` | `[modshape]` | `80` | Code lines below which a single-caller module counts as shallow. |
| `min_cohesion` | `[modshape]` | `0.5` | Cohesion below which a module is reported. |

`max_fan_in`, `max_fan_out` and `entry` are charter keys.
`guardrails/config_diff.py` must count raising either limit, or setting
`entry = true`, as a weakening. Raising a `[modshape]` limit, lowering
`min_depth`, `min_lines` or `min_cohesion`, or raising `max_forwarding` is a
weakening too. All need the overseer.

`init` writes no per-module limits. It writes the `[modshape]` table with its
defaults as comments, and seeds the baseline with what the first run finds.

## Severity and rollout

Every new section ships at `severity = "warn"`. A repo moves each one to
`error` with `[sections.<name>] severity = "error"` after it has seen the
results. The order:

1. **Observe.** Release with the C++ rules, `module-shallow`,
   `module-fan-in`, `module-fan-out` and `module-cohesion` at warn. The C++
   rules feed existing sections, which keep their current severities. `init`
   seeds the baseline, so nothing fails on day one.
2. **Review.** Run `check` on this repo and on two consumer repos, one with
   C++ and one with TypeScript. Record per section the counts, every
   `module-shallow` and `module-cohesion` finding with a yes or no on whether
   a person would act on it, and the run time, in a brief. Tune the defaults
   before going further. If more than a third of the shallow or cohesion
   findings are ones a person would not act on, change the rule, not the
   threshold, and run the review again.
3. **Set this repo's limits.** Through the overseer, set `entry = true` on the
   CLI module and any per-module fan limits the review shows are justified,
   each with a reason in the charter.
4. **Enforce in this repo.** Set `module-fan-out` and `module-fan-in` to
   error. `module-shallow` and `module-cohesion` stay at warn: they suggest a
   redesign, and the existing `redesign` flow is where that is decided.
5. **Default to error.** Change a shipped default only through a separate
   decision brief, after at least two weeks of observe mode in consumer repos.

The new sections are in the fast tier. The
`agent-practice-sprawl-source-budget-series-engine` shared fact puts each fast
source at about 16 seconds. The fan and cohesion work is a pass over edges
already in memory; the shallow check joins three results already computed.
None should need more than one second on this repo. The C++ rules add to the
shared ast-grep scan, and step 2 measures that cost.

## Tests

- `tests/fixtures/rules/`: ast-grep rule tests for each new C++ rule, with a
  match and a near miss: a constructor, an operator, a `virtual` override, a
  function that reorders its arguments, a header with one declaration among
  its includes, a symbol in a `detail` namespace.
- `tests/test_arch_abstractions.py`: C++ pass-throughs, `std::forward` and
  `std::move` arguments, `this->` arguments, and a C++ middle-man class.
- `tests/modshape/test_shallow.py`: each measure alone does not report; each
  pair does; a module with no public symbols, a test module and an `entry`
  module are skipped; the finding names the two measures and their numbers.
- `tests/modshape/test_fan.py`: fan-in and fan-out counted over distinct
  modules, not files; test modules left out; a stable base skipped for
  fan-in; per-module limits override the default; the static hub note; the
  baseline ratchet holds.
- `tests/modshape/test_cohesion.py`: a linked module is one component; two
  groups with no edge are two; a shared outside consumer joins them; a
  single-file module is skipped; the cohesion value for a chain, a star and a
  full tangle.
- `tests/core/config`: the new charter and `[modshape]` keys, a negative or
  zero limit rejected, defaults.
- `tests/guardrails`: each weakening listed under Config keys is reported.

## Sprawl budget impact

One new module, `agent_practice_sprawl.modshape`, and its test module
`tests.modshape`. That is two new modules, under the `[plans] new_modules`
limit of 6. Unit U1 adds their charters.

`agent_practice_sprawl.inspect` is near its budget of 1553, so it takes only
the C++ text handling in `passthroughs.py`, under 40 lines. `core`, `checks`
and `guardrails` each gain under 60 lines. If one of them breaks its budget,
the worker asks the overseer for a raise in a decision brief rather than
moving code.

| Module | Planned new lines |
| --- | --- |
| `agent_practice_sprawl.modshape` | 450 |
| `agent_practice_sprawl.inspect` | 40 |
| `agent_practice_sprawl.core` | 60 |
| `agent_practice_sprawl.checks` | 25 |
| `agent_practice_sprawl.guardrails` | 25 |
| `rules` | 200 |
| Tests and fixtures | 900 |

The baseline gains four sections. This repo's `max_exceptions` of 246 stays
unchanged: what the first run finds is fixed or accepted with expiry, not
added as an exception.

## Complexity budget

| Item | Budget | Planned | Over by | Reason |
| --- | --- | --- | --- | --- |
| New modules or packages | 6 | 2 | 0 | `modshape` and its test module. |
| New external services or daemons | 0 | 0 | 0 | None. |
| New protocols or wire formats | 0 | 0 | 0 | Only new baseline sections and config keys. |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | None. |
| New lines | 2000 | 1700 | 0 | About 800 in source and rules, 900 in tests, split as in the table above. |

## Library search

not needed: the fan counts and connected components are a pass over edges
Sprawl already holds, and ast-grep already parses C++. Lizard gives code
lines. A cohesion library such as `cohesion` for Python measures LCOM inside
classes, not files inside a charter module, and covers only Python.

## Units

Each unit can be built in its own worktree once the units it depends on have
merged. U1 must land first because plan-lint and the module budget check need
the new charters.

| id | title | modules | depends_on | skeleton | check |
| --- | --- | --- | --- | --- | --- |
| U1 | Add charters for `modshape` and `tests.modshape`, the new charter keys and the `[modshape]` table with defaults | agent_practice_sprawl.core | | yes | `just test tests/boundaries/test_charters.py tests/budget_guard/test_ceiling.py tests/budget_guard/test_redesign.py tests/budget_guard/test_wiring.py tests/edgecheck/test_boundary_edges.py tests/edgecheck/test_rust_dot.py tests/guardrails/test_caps_expiry.py tests/guardrails/test_hard_limits.py tests/guardrails/test_radar.py tests/guardrails/test_splits.py tests/guardrails/test_weakening.py tests/portfolio/test_packages.py tests/portfolio/test_placement.py tests/portfolio/test_scan.py tests/portfolio/test_supply.py tests/rulegen/test_generate.py tests/test_adrlint.py tests/test_arch_abstractions.py tests/test_arch_history.py tests/test_arch_leftovers.py tests/test_arch_literals.py tests/test_astgrep.py tests/test_cli.py tests/test_compare.py tests/test_config.py tests/test_diffsize.py tests/test_diffsize_base.py tests/test_duplication.py tests/test_exceptions.py tests/test_fanout_perf_lints.py tests/test_function_smells.py tests/test_generated_globs.py tests/test_generated_hook.py tests/test_graph.py tests/test_graph_upgrade.py tests/test_history.py tests/test_hook_wiring.py tests/test_init_proposal.py tests/test_licenses.py tests/test_lines.py tests/test_moved_consumers.py tests/test_moves.py tests/test_perf.py tests/test_planlint_modules.py tests/test_privacy_access.py tests/test_privacy_deprecations.py tests/test_renamed.py tests/test_repo_checks.py tests/test_reuse_internals.py tests/test_reuse_rules.py tests/test_root.py tests/test_scope_compare.py tests/test_scope_graph.py tests/test_size_warnings.py tests/test_smell_catalogue.py tests/test_smells_astgrep.py tests/test_smells_compare.py tests/test_smells_python.py tests/test_smells_ts.py tests/test_sources.py tests/test_test_modules.py tests/test_toolgates.py` |
| U2 | C++ pass-through, method, re-export, statement and `export-cpp` rules, and C++ parameter text in pass-through matching | rules | U1 | no | `just test` |
| U3 | `module-shallow` source, registered in `check` | agent_practice_sprawl.checks | U2 | no | `just test tests/budget_guard/test_ceiling.py tests/edgecheck/test_boundary_edges.py tests/guardrails/test_caps_expiry.py tests/test_arch_abstractions.py tests/test_arch_history.py tests/test_arch_leftovers.py tests/test_arch_literals.py tests/test_cli.py tests/test_compare.py tests/test_exceptions.py tests/test_generated_globs.py tests/test_graph_upgrade.py tests/test_licenses.py tests/test_moves.py tests/test_perf.py tests/test_repo_checks.py tests/test_reuse_internals.py tests/test_reuse_rules.py tests/test_scope_compare.py tests/test_scope_first_check.py tests/test_size_warnings.py tests/test_smells_astgrep.py tests/test_smells_compare.py tests/test_smells_python.py tests/test_sources.py tests/test_stop_hook.py tests/test_toolgates.py` |
| U4 | `module-fan-in`, `module-fan-out` and `module-cohesion` sources, registered in `check` | agent_practice_sprawl.checks | U1 | no | `just test tests/budget_guard/test_ceiling.py tests/edgecheck/test_boundary_edges.py tests/guardrails/test_caps_expiry.py tests/test_arch_abstractions.py tests/test_arch_history.py tests/test_arch_leftovers.py tests/test_arch_literals.py tests/test_cli.py tests/test_compare.py tests/test_exceptions.py tests/test_generated_globs.py tests/test_graph_upgrade.py tests/test_licenses.py tests/test_moves.py tests/test_perf.py tests/test_repo_checks.py tests/test_reuse_internals.py tests/test_reuse_rules.py tests/test_scope_compare.py tests/test_scope_first_check.py tests/test_size_warnings.py tests/test_smells_astgrep.py tests/test_smells_compare.py tests/test_smells_python.py tests/test_sources.py tests/test_stop_hook.py tests/test_toolgates.py` |
| U5 | Fan limits, `entry` and `[modshape]` thresholds counted as weakenings | agent_practice_sprawl.guardrails | U1 | no | `just test tests/guardrails/test_caps_expiry.py tests/guardrails/test_hard_limits.py tests/guardrails/test_radar.py tests/guardrails/test_splits.py tests/guardrails/test_weakening.py` |

U3 and U4 put most of their code in the new `modshape` module that U1
creates. Their `modules` cell names only modules already in
`agent-practice-sprawl.toml`, because plan-lint accepts no others. Two workers
can run in parallel after U1: one on U2 and U3, one on U4 and U5. U4 can be
built before the cycle plan's U4 lands, but it sees no C++ edges until then.

After U3 and U4 merge, the lead runs the observe-mode review in step 2 of the
rollout and records the counts and timing in a brief. Step 3, setting this
repo's limits, is a charter change for the overseer, not a code unit.

## Decisions

- The shallow-module check needs two of three measures. Any one alone
  reports too many small, healthy modules.
- Fan-in and fan-out are counted in modules, not files, and test modules are
  left out. A file count would punish a module for being split well.
- Stable bases are skipped for fan-in. High fan-in on a module that imports
  nothing else in the repo is the goal of layering, not a fault.
- Cohesion is measured over files in a charter module, not over methods in a
  class. LCOM-style class metrics exist per language and need a parser per
  language; file edges are already shared across all five languages.
- C++ cognitive complexity and C++ dead code stay out of scope. Each needs a
  new external tool.
- Everything starts at warn. Moving a shipped default to error needs its own
  decision brief.

## Verification

- Every unit adds its tests before its code.
- `scripts/agent-practice-sprawl check --root . --no-update` stays at 0 fail
  after each unit.
- `just ci` is the gate for every unit. Run
  `scripts/agent-practice-sprawl plan-lint` on this plan when it changes.
