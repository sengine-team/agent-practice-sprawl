---
kind: plan
status: active
created: 2026-12-18
last_verified: 2026-12-18
---

# Generated-artifact drift and serde, Pydantic and Zod schema coexistence

## Agent Index

- **Kind:** plan
- **Status:** active
- **Read when:** building the generated-artifact drift check or the serde, Pydantic and Zod schema coexistence lints, or checking which parts of public-contract drift are planned where.
- **Search terms:** public contract drift, generated-artifact drift, generated drift, regenerate, schema coexistence, serde, Pydantic, Zod, schema_sources, contract-drift, h-20261218-2249-7e13, b-20261212-1112-ea59

## Goal

Finish function 4 of the eight fitness functions ranked in
`b-20261212-1112-ea59`: public-contract drift. `b-20261218-2246-4e93` found
it unbuilt. Function 4 has five parts. The merged plan
`2026-12-18-contract-drift-adr-trace.md` already covers three of them and
defers the other two to a later plan. This is that plan.

| Part of function 4 | Planned in |
| --- | --- |
| TypeScript `.d.ts` diff against the merge-base | `2026-12-18-contract-drift-adr-trace.md`, U2 |
| C++ ABI diff with `abidiff` | `2026-12-18-contract-drift-adr-trace.md`, U2 |
| Rust `cargo-semver-checks` gate that does not skip quietly | `2026-12-18-contract-drift-adr-trace.md`, U3 |
| Generated-artifact drift | this plan |
| serde, Pydantic and Zod schema coexistence lints | this plan |

This plan builds the last two:

1. Generated-artifact drift. A repo declares which committed files a command
   generates. Sprawl reruns the command into scratch and reports each
   committed file that differs from what the command writes now.
2. Schema coexistence. Sprawl finds each data shape defined as a serde
   struct, a Pydantic model or a Zod schema. It reports a shape defined in
   two or more of them when the repo has not named which one is the source.
   It also reports two hand-kept copies whose fields differ.

Both start as warnings. They become errors only after a repo has run them in
observe mode and accepted or fixed what they found.

## What exists today

The plan reuses what Sprawl already has. It does not rebuild any of it.

- `rulegen/generate.py` reports `rules-stale` for Sprawl's own generated rule
  files: it renders each file in memory and compares it with the one on disk.
  That is generated-artifact drift for one fixed generator. Nothing does the
  same for a repo's own generators, such as an OpenAPI client, protobuf
  output or a JSON Schema export.
- `[growth] generated` lists globs of generated files so the line counts skip
  them. It says nothing about how to regenerate them.
- The `rulesguard` hook denies hand edits to Sprawl's generated rule files.
  It does not cover a repo's own generated files.
- No rule in `rules/` matches a serde derive, a Pydantic `BaseModel` or a
  Zod `z.object`. The `design-data-evolution` skill says to keep one source
  per data shape, as prose only.
- `2026-12-18-contract-drift-adr-trace.md` creates the
  `agent_practice_sprawl.contracts` module, the `[contracts]` table and the
  `contract-drift` section, and counts `[contracts]` changes as
  weakenings. This plan extends all four and must merge after that plan's
  U1, U2 and U4.

## Architecture

No new module. The new logic goes into `contracts`, which the earlier plan
creates for exactly this question: has a public contract changed in a way
nobody declared?

| Part | Owner | Why |
| --- | --- | --- |
| Rerunning each declared generator into scratch and comparing its output | `agent_practice_sprawl.contracts` (new `contracts/generated.py`) | Generated files a repo publishes are part of its contract. |
| Schema-definition rules for serde, Pydantic and Zod | `rules` (new `rules/schemas/*.yml`) | Rule files live there and ship in the wheel. |
| Turning rule matches into shapes with a name and fields, and the coexistence findings | `agent_practice_sprawl.contracts` (new `contracts/schemas.py`) | Same question, and it shares the `[contracts]` table. |
| `[contracts] generated` and `[contracts] schema_sources` keys | `agent_practice_sprawl.core` (`config.py`) | It owns config parsing. |
| Registering the `schema-coexistence` source | `agent_practice_sprawl.checks` (`sources.py`) | It owns the source list. Generated drift reports into the existing `contract-drift` source. |
| Removing a `generated` entry or a `schema_sources` entry counted as a weakening | `agent_practice_sprawl.guardrails` (`config_diff.py`) | It owns the no-weakening gate. |

Dependency direction is unchanged from the earlier plan: `checks` imports
`contracts`, and `contracts` imports `core`, `inspect` for `toolgates`,
and `astgrep`. No cycle is added.

### Generated-artifact drift

Each `[contracts] generated` entry names a command and the files it writes:

```toml
[contracts]
generated = [
  { name = "openapi-client", command = ["just", "gen-client"], outputs = ["web/src/api/**"] },
  { name = "proto", command = ["buf", "generate"], outputs = ["gen/**"], inputs = ["proto/**"] },
]
```

For each entry, `contracts/generated.py`:

1. Copies the tracked files into a scratch worktree with `git worktree add
   --detach HEAD`, then copies over the working-tree changes, so the command
   sees what the developer sees.
2. Runs `command` in that worktree with a timeout from `[contracts]
   generated_timeout`. It never runs in the real checkout, so a generator
   cannot change the developer's files.
3. Compares every file matching `outputs` in the scratch tree with the
   checkout, byte for byte after normalizing line endings.
4. Removes the worktree.

When `inputs` is given and no file matching `inputs` or `outputs` changed
since the merge-base, the entry is skipped. That keeps the check cheap on
changes that cannot affect it.

The findings go into `contract-drift`, keyed
`generated:<name>::<path>: <message>`:

| Case | Message | Result |
| --- | --- | --- |
| A committed output differs from the fresh one | `stale` | fail when new |
| The command writes a file not committed | `missing` | fail when new |
| A committed file under `outputs` the command no longer writes | `orphan` | fail when new |
| The command exits non-zero or times out | none | the section is `tool-unavailable`, with the exit code in the note |

A generator that needs a tool the machine lacks fails the same way, so a
missing tool never passes quietly. A repo that cannot run a generator in
`check` lists it with `tier = "full"`, and `check` runs it only in the
full tier.

### Schema coexistence

A shape is one data definition the rules can read:

| Language | Definition | Fields from |
| --- | --- | --- |
| Rust | a `struct` or `enum` with `#[derive(..., Serialize, ...)]` or `Deserialize` | named fields, with `#[serde(rename = "...")]` and `rename_all` applied |
| Python | a class whose bases include `BaseModel` or `pydantic.BaseModel` | annotated class attributes, with `Field(alias=...)` applied |
| TypeScript | `const X = z.object({...})`, also through `.extend` and `.merge` on a literal object | the object literal's keys |

`contracts/schemas.py` normalizes each name: it drops a trailing `Schema`,
`Model`, `Dto` or `In` / `Out`, and lowercases it. Shapes with the same
normalized name in two or more languages form a group.

`[contracts] schema_sources` says which language is the source for a group
and how the others are made:

```toml
[contracts]
schema_sources = [
  { shape = "order", source = "rust", generated = ["web/src/api/**"] },
  { shape = "user", source = "python", hand_kept = ["ts"] },
]
```

The section is `schema-coexistence`, keyed `<shape>: <message>`, valued 1:

| Case | Message |
| --- | --- |
| A group with no `schema_sources` entry | `defined in <languages>; name one source` |
| A shape in a language that is neither the source nor listed, and not in a `generated` path | `<language> copy at <file> is not declared` |
| A `hand_kept` copy whose field names differ from the source's | `fields differ: <missing> / <extra>`, cut to 160 characters |

A copy inside a `generated` path is checked by generated-artifact drift
instead, so it is not compared field by field here. Field types are not
compared: mapping Rust, Python and TypeScript types is a type checker's job,
and a name check already catches the common case of a field added on one side.

Shapes with the same name in one language only are not grouped. Test modules
are skipped. A charter `exceptions` entry with a reason and an expiry can
keep one finding.

## Tech Stack

Python 3 in `scripts/lib/agent_practice_sprawl` and ast-grep rule files in
`rules/`. No new tool. The generators are the repo's own commands.

## Global Constraints

- Docs-only for this plan. Each unit is built by a separate worker in its own
  worktree.
- Observe before enforce: every new finding ships at warn.
- A unit that would break a module budget files a decision brief and stops.
- No new dependency and no new external tool.
- Merge after U1, U2 and U4 of `2026-12-18-contract-drift-adr-trace.md`.
- A generator runs only in a scratch worktree, never in the checkout.

## Config keys

| Key | Where | Default | Meaning |
| --- | --- | --- | --- |
| `generated` | `[contracts]` | `[]` | Generators: `name`, `command`, `outputs`, and optional `inputs` and `tier`. |
| `generated_timeout` | `[contracts]` | `120` | Seconds one generator may run. |
| `schema_sources` | `[contracts]` | `[]` | Per shape: `source` language, and `generated` globs or `hand_kept` languages for the copies. |

`guardrails/config_diff.py` counts these as weakenings: removing a
`generated` entry or narrowing its `outputs`, raising `generated_timeout`
past twice its old value, and adding or changing a `schema_sources` entry.
Each one lets a contract change go unreported.

`init` lists, as comments, the Pydantic, serde and Zod groups it finds and
any file in `[growth] generated` that has no generator, for the overseer to
fill in.

## Severity and rollout

Generated drift reports into `contract-drift`, a `full` source that ships
at warn. `schema-coexistence` reads the shared ast-grep scan, so it is a fast
source, and also ships at warn.

1. **Observe.** Release with both at warn. `init` seeds the baseline with
   what exists, so nothing fails on day one.
2. **Review.** Run `check` on this repo and on two consumer repos: one with
   a generated client and one with Pydantic and Zod side by side. Record in a
   brief the counts, the generator run times and any false matches. Fix the
   name normalizing before going further if more than a quarter of groups are
   false.
3. **Declare.** Write `generated` and `schema_sources` for the consumer
   repos through the overseer, then fix or accept what the checks find.
4. **Enforce.** Set `schema-coexistence` to error in repos that finished
   step 3. Generated drift follows `contract-drift`, which the earlier plan
   moves to error.
5. **Default to error.** Change the shipped default only through a separate
   decision brief, after at least two weeks of observe mode in consumer repos.

The `agent-practice-sprawl-source-budget-series-engine` shared fact puts each
fast source at about 16 seconds. `schema-coexistence` should need under one
second on this repo. Generator time is the repo's own and is bounded by
`generated_timeout`; step 2 records it.

## Tests

- `tests/contracts/test_generated.py`: a fixture generator written as a
  small script; a stale, a missing and an orphan output each fire; a fresh
  output does not; a non-zero exit and a timeout give `tool-unavailable`;
  `inputs` skips an untouched entry; the checkout is unchanged after a run;
  `tier = "full"` is skipped in the fast tier.
- `tests/contracts/test_schemas.py`: each row of the shape table is read with
  its fields and renames; name normalizing groups `OrderSchema`, `Order` and
  `OrderModel`; a group with no source fires; an undeclared copy fires; a
  `hand_kept` copy with a missing field fires and with equal fields does not;
  a copy under a `generated` path is not compared; test modules are skipped;
  an `exceptions` entry is honored until it expires.
- `tests/core/config`: `generated` and `schema_sources` parsing, a missing
  `command`, an unknown language, the defaults.
- `tests/fixtures/rules/`: ast-grep rule tests for every new rule file, run by
  the existing rule test.
- `tests/guardrails`: each weakening listed under Config keys is reported.

## Sprawl budget impact

No new module. `contracts` and `tests.contracts` come from the earlier plan,
which planned 480 lines for `contracts`. This plan adds about 420 more.
`contracts` gets its charter and budget in that plan's U1; U1 here files a
decision brief to raise that budget by 420 before any code lands, if the
earlier U1 set it lower than 900.

| Module | Planned new lines |
| --- | --- |
| `agent_practice_sprawl.contracts` | 420 |
| `agent_practice_sprawl.core` | 50 |
| `agent_practice_sprawl.checks` | 10 |
| `agent_practice_sprawl.guardrails` | 25 |
| `rules` | 150 |
| Tests and fixtures | 800 |

`core` has a budget of 1300, `checks` 2035 and `guardrails` 1854. If a unit
breaks one, the worker asks the overseer for a raise in a decision brief
rather than moving code. The baseline gains one stored section,
`schema-coexistence`. This repo's `max_exceptions` of 246 stays unchanged.

## Complexity budget

| Item | Budget | Planned | Over by | Reason |
| --- | --- | --- | --- | --- |
| New modules or packages | 6 | 0 | 0 | Uses `contracts` from the earlier plan. |
| New external services or daemons | 0 | 0 | 0 | None. |
| New protocols or wire formats | 0 | 0 | 0 | Only new baseline keys and config keys. |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | None. |
| New lines | 2000 | 1455 | 0 | About 655 in source and rules, 800 in tests, split as in the table above. |

## Library search

not needed: no new library is added. The generators are the repo's own
commands, so Sprawl only runs them and compares bytes. ast-grep already
parses Rust, Python and TypeScript. Tools that turn one schema language into
another, such as `typeshare`, `datamodel-code-generator` or `zod-to-ts`,
are generators a repo can declare under `generated`; none checks that copies
agree, which is what this plan adds.

## Units

Each unit can be built in its own worktree once the units it depends on have
merged. U1 depends on the earlier plan's U1, U2 and U4 being merged.

| id | title | modules | depends_on | skeleton | check |
| --- | --- | --- | --- | --- | --- |
| U1 | `[contracts] generated`, `generated_timeout` and `schema_sources` keys with defaults | agent_practice_sprawl.core | | yes | `just test tests/boundaries/test_charters.py tests/budget_guard/test_ceiling.py tests/budget_guard/test_redesign.py tests/budget_guard/test_wiring.py tests/edgecheck/test_boundary_edges.py tests/edgecheck/test_rust_dot.py tests/guardrails/test_caps_expiry.py tests/guardrails/test_hard_limits.py tests/guardrails/test_radar.py tests/guardrails/test_splits.py tests/guardrails/test_weakening.py tests/portfolio/test_packages.py tests/portfolio/test_placement.py tests/portfolio/test_scan.py tests/portfolio/test_supply.py tests/rulegen/test_generate.py tests/test_adrlint.py tests/test_arch_abstractions.py tests/test_arch_history.py tests/test_arch_leftovers.py tests/test_arch_literals.py tests/test_astgrep.py tests/test_cli.py tests/test_compare.py tests/test_config.py tests/test_diffsize.py tests/test_diffsize_base.py tests/test_duplication.py tests/test_exceptions.py tests/test_fanout_perf_lints.py tests/test_function_smells.py tests/test_generated_globs.py tests/test_generated_hook.py tests/test_graph.py tests/test_graph_upgrade.py tests/test_history.py tests/test_hook_wiring.py tests/test_init_proposal.py tests/test_licenses.py tests/test_lines.py tests/test_moved_consumers.py tests/test_moves.py tests/test_perf.py tests/test_planlint_modules.py tests/test_privacy_access.py tests/test_privacy_deprecations.py tests/test_renamed.py tests/test_repo_checks.py tests/test_reuse_internals.py tests/test_reuse_rules.py tests/test_root.py tests/test_scope_compare.py tests/test_scope_graph.py tests/test_size_warnings.py tests/test_smell_catalogue.py tests/test_smells_astgrep.py tests/test_smells_compare.py tests/test_smells_python.py tests/test_smells_ts.py tests/test_sources.py tests/test_test_modules.py tests/test_toolgates.py` |
| U2 | Generated-artifact drift in the `contract-drift` source | agent_practice_sprawl.checks | U1 | no | `just test tests/budget_guard/test_ceiling.py tests/edgecheck/test_boundary_edges.py tests/guardrails/test_caps_expiry.py tests/test_arch_abstractions.py tests/test_arch_history.py tests/test_arch_leftovers.py tests/test_arch_literals.py tests/test_cli.py tests/test_compare.py tests/test_exceptions.py tests/test_generated_globs.py tests/test_graph_upgrade.py tests/test_licenses.py tests/test_moves.py tests/test_perf.py tests/test_repo_checks.py tests/test_reuse_internals.py tests/test_reuse_rules.py tests/test_scope_compare.py tests/test_scope_first_check.py tests/test_size_warnings.py tests/test_smells_astgrep.py tests/test_smells_compare.py tests/test_smells_python.py tests/test_sources.py tests/test_stop_hook.py tests/test_toolgates.py` |
| U3 | Schema-definition rules and the `schema-coexistence` source | rules | U1 | no | `just test` |
| U4 | `generated` and `schema_sources` changes counted as weakenings | agent_practice_sprawl.guardrails | U1 | no | `just test tests/guardrails/test_caps_expiry.py tests/guardrails/test_hard_limits.py tests/guardrails/test_radar.py tests/guardrails/test_splits.py tests/guardrails/test_weakening.py` |

U2 and U3 put most of their code in `contracts`. Their `modules` cell names
only modules already in `agent-practice-sprawl.toml`, because plan-lint
accepts no others. U2, U3 and U4 can run in parallel after U1.

After U2 and U3 merge, the lead runs the observe-mode review in step 2 of the
rollout and records the counts and timing in a brief. Step 3 is a config
change for the overseer, not a code unit.

## Decisions

- This plan covers only the two parts of function 4 the earlier plan
  deferred. It does not repeat the TypeScript, C++ or Rust gates.
- Generated drift reruns the repo's generator rather than hashing outputs. A
  hash would only say the file changed, not whether it is stale.
- Generators run in a scratch worktree, so `check` never writes to the
  checkout.
- Schema copies are matched by normalized name and compared by field names
  only. Field types are left to type checkers.
- A copy made by a declared generator is checked by drift, not by field
  comparison, so one copy is never reported twice.
- Everything starts at warn. Moving the shipped default to error needs its own
  decision brief.

## Verification

- Every unit adds its tests before its code.
- `scripts/agent-practice-sprawl check --root . --no-update` stays at 0 fail
  after each unit.
- `just ci` is the gate for every unit. Run
  `scripts/agent-practice-sprawl plan-lint` on this plan when it changes.
