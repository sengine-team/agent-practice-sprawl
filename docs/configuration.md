---
kind: reference
status: active
created: 2026-11-28
last_verified: 2026-12-12
---

# Configure Agent Practice Sprawl

`agent-practice-sprawl.toml` defines which files Agent Practice Sprawl measures, what each module owns, and which limits
and boundaries apply. `.agent-practice-sprawl/baseline.json` records the values Agent Practice Sprawl compares against
when checking for regressions. Start with [the usage guide](usage.md) to create those files.

The accountable overseer is the human owner in an independent session. In a managed session,
the workflow can supply a delegate for a specific decision after verifying their authority
and expert opinion. See [how the workflow supplies approval authority](checks.md#approval-authority-comes-from-the-calling-session).

Earlier releases used `agentic-sprawl.toml`, `sprawl.toml` or `growth.toml`. A repository that
still has one of those and no `agent-practice-sprawl.toml` is refused with exit 2. Rename the
config and its state folder as [the migration guide](cut-over.md) describes. Do not run `init`
there, because it would replace your limits.

- [Set the mode and basic limits](#the-growth-table-sets-the-mode-and-the-basic-limits)
- [Choose files and modules](#init-can-measure-part-of-a-monorepo)
- [Define module charters](#module-charters-say-what-each-module-is-for)
- [Set import rules](#a-charter-can-say-what-a-module-may-import) and [record dated edge exceptions](#a-crossing-import-can-be-a-dated-exception)
- [Give the import graph more time](#the-graph-table-sets-the-import-tool-timeout)
- [Set budgets](#module-budgets-and-ceilings), [enforce anti-auto-growth guardrails and hard ceilings](#anti-auto-growth-guardrails-and-hard-ceilings), [set the plan limits](#plans-which-files-are-plans-and-how-many-new-modules-they-may-add), [choose the comparison branch](#choose-the-comparison-branch), and [run performance checks](#performance-budgets)
- [Maintain the baseline](#the-baseline-only-drops-unless-someone-accepts-a-regression) and [follow moved files](#moved-files-keep-their-findings)

See the [check reference](checks.md) for findings, severities, measurement tools, and
license and reuse settings.

## Agent Index

- **Kind:** reference
- **Status:** active
- **Read when:** setting Agent Practice Sprawl limits, editing module charters, reviewing exceptions, or maintaining a baseline.
- **Search terms:** agent-practice-sprawl.toml, source globs, monorepo, module budgets, charter, import rules, generated rules, baseline, expiring_within_days, radar

## The `[graph]` table sets the import tool timeout

Set `timeout_seconds` in `agent-practice-sprawl.toml` when grimp or dependency-cruiser needs
more time to read imports.

```toml
[graph]
timeout_seconds = 25
```

Each tool invocation defaults to 15 seconds. The setting takes a whole number between 1 and
2,147,483 seconds. Sprawl gives the graph and checks that depend on it extra time equal to
any increase above 15 seconds. All invocations within the graph source share its deadline.
If either tool fails or times out, Sprawl marks the graph unavailable and discards partial
edges. The Stop hook still has its own [30-second limit](agent-plugin.md#how-the-hook-checks-a-repository).

The reuse check shares the default source deadline. On a large repository, set
`[reuse] timeout_seconds` to give it a longer deadline of its own:

```toml
[reuse]
timeout_seconds = 60
```

It takes a whole number between 1 and 2,147,483 seconds. A value shorter than the default
deadline changes nothing. Other sources keep their deadlines.

## The `[growth]` table sets the mode and the basic limits

Every key is optional. `init` writes `mode`, `source`, `tests`, `generated`, `vendor` and `dup_min_lines`.

| Key | Default without the key | What it sets |
| --- | --- | --- |
| `mode` | `"observe"` | `"observe"` reports findings and exits 0. `"enforce"` exits 1 on any `FAIL` and lets the Stop hook block. [Usage](usage.md#choose-observe-or-enforce-mode) compares them. |
| `source` | `["**"]` | Globs of the files that count as source. |
| `tests` | `[]` | Globs of test files. By default their lines count toward a shared `tests` module, as [below](#init-can-measure-part-of-a-monorepo). |
| `generated`, `vendor` | `[]` | Globs left out of every signal. |
| `untested` | `[]` | Globs of files that no test reads. [`test-select`](usage.md) selects nothing for one, unless a module claims it. List a file here only after checking that no test opens or imports it. |
| `cyclomatic_limit` | `15` | A function above this cyclomatic complexity is a `functions` entry. |
| `warn_lines` | `800` | A source file above this many lines gives a `large-file` warning. |
| `test_warn_lines` | `2000` | A test file above this many lines gives a `large-file` warning, `N lines (test file, warn above 2000)`. Generated and vendor files are skipped. |
| `folder_warn_files` | `20` | More direct source files in one folder gives a `wide-folder` warning. Set to `0` to disable source folder warnings. |
| `test_folder_warn_files` | `40` | More direct test files in one folder gives a `wide-folder` warning. Set to `0` to disable test folder warnings. |
| `module_warn_lines` | `2000` | A module above this many lines gives a `large-module` warning. Source lines and test lines are judged apart, [as below](#modules-above-module_warn_lines-warn). |
| `dup_min_lines` | `12`; `init` writes `8` | The smallest copied block jscpd reports. |
| `base` | `origin/HEAD`, then `master`, then `main` | The branch to compare with, as [below](#choose-the-comparison-branch). |

## Init can measure part of a monorepo

`agent-practice-sprawl init --paths 'plugins/x/**' 'plugins/y/**'` measures only those folders. Each glob is a
folder, a glob that matches only folders such as `plugins/*`, or a folder glob ending in `/**`,
such as `plugins/*/**`. The `source` and `tests` globs that `init` writes stay inside them, so
later checks do too. A glob whose folders another glob already covers is dropped. Two globs
where one folder holds another, such as `plugins/**` and `plugins/x/**`, are an error. Without
`--paths`, the generated `[growth].source` includes every suffix that `init` recognizes.
For example, a Python-only repo can later add `ui/main.ts`. If no module owns
`ui/**`, its lines count toward `unassigned`. With `--paths`, the generated globs
use the suffixes found in each selected folder. When adding a language there,
review the folder's source globs.

Older configurations may list only the suffixes present during adoption. Keep the
existing module budgets and baseline. Add the missing source glob within the
intended scope, such as `plugins/x/**/*.ts`, then run
`agent-practice-sprawl measure --json` and check `module_lines` before reviewing any budget increase.

`init` makes each first-level folder a module, named after the folder; under `--paths` the
name leads with the `--paths` folder, such as `x-hooks`. Inside a folder, these get modules of
their own: a Python package, each of its subpackages, such as `pkg.sub`, and each `hooks/`
folder. Each one needs at least 3 source files, or its files stay with the module around it.
When a folder keeps fewer than 3 files of its own after that, its largest inner module takes
them and the folder's glob too.

Module order in `agent-practice-sprawl.toml` matters. A file counts in the first module whose paths match it.
The `tests` module comes first and overlaps the others on purpose, so a test file always counts
as a test. Each other module takes `<folder>/**` and comes before the module around it, so a
folder added later counts in the module around it, not in `unassigned`.

A test file is one the `[growth] tests` globs match. By default its lines count toward the
shared `tests` module. A `[[module]]` can instead claim its own tests with `tests = [globs]`,
such as `tests = ["tests/test_store*.py"]`: a test file counts toward the first module whose
`tests` globs match it. A test file no module's `tests` globs match counts toward the `tests`
module when one is configured, and otherwise toward no module. A test file never counts
toward two modules or toward `unassigned`. The `tests` key changes only line counts and
budgets; tests stay out of the complexity and architecture checks and out of each module's
imports, surface and consumers. They are still scanned for test smells, as
[Checks](checks.md#code-smells-are-ratcheted-per-smell-and-every-one-starts-as-a-warning) describes.

`init` splits tests the way it splits source. It still writes the catch-all `tests` module
first, then one `tests.<module>` for each source module that has matching test files. A
`tests.<module>` has `paths = []` and `tests = [globs]`. `init` matches a test file to a module in
this order, and the first rule that fits wins:

1. A test folder inside a source folder, such as `src/core/tests/x.py`, goes to the module that owns `src/core`.
2. A test folder that mirrors a source folder, such as `tests/web/x.py` beside a source folder `web`, goes to the module that owns the files in that folder. The deepest folder that matches wins.
3. A test named for a source file, `test_x.py`, `x_test.py`, `x.test.*` or `x.spec.*`, goes to the module that owns `x.*`. When two modules own a file named `x`, the name says nothing and the file stays in the catch-all.

A file that fits no rule stays in the catch-all `tests` module. Its budget covers only those
files, so it is `0` when every test file has a module. Where every test file under a folder goes
to one module, the module's `tests` lists the folder as `folder/**`, so a new test file there
joins it. Otherwise it lists the files. Each `tests.<module>` budget is the current size plus
15%, held at 2000 lines unless the files are already over it, with a dated reason. Each also gets
`owns = "Tests the <module> module."` and empty `capabilities` and `consumers`, so it needs no
charter work. It owns no source files, so it has no imports to check. An existing config with only a
`tests` module keeps working unchanged.

## Modules above `module_warn_lines` warn

A module above `module_warn_lines` (2000 lines by default) gives a `large-module` warning, whatever its budget says. The
`unassigned` module is skipped, and the catch-all `tests` module and every `tests.<module>` are
judged. Source lines and test lines are counted apart, each against the limit. A source module's
attached tests (its `tests` globs) therefore do not hide its source size, and a large source
module does not make its small tests look large. The warning says which kind is large and tells
you to split the module, as the source modules were split. It does not change the budget: a module
can sit under its budget and still warn.

## Module charters say what each module is for

`init` gives each module a charter: `owns = ""` plus the `capabilities` and `consumers` it
detected. The accountable overseer sets `owns`; until then the module gets a `no-charter` warning. Six
signals score a module's new scope: unconnected file clusters, a new capability, a new consumer,
public surface growth, file-name prefix groups and, with `check --full` only, files in two
modules that change together in git history. A module scoring 3 or more gets `refactor-due`,
which fails in enforce mode. New `module-capability` findings also fail by default.
Each kind of signal scores once per module. A section or module
that has no baseline yet is seeded from its current values on its first check, with one warning.
For a new module that `scope` warning also lists the scope signals it shows on that first check:
clusters, capabilities and consumers outside its charter, and prefix groups, with their score and
the note that `refactor-due` starts at 3. Nothing fails because of them on that check. An
`__init__.py` that is empty or holds only a docstring, comments, `__all__` or `from __future__`
lines is left out of the cluster count and the cluster ratio, so carving off packages does not
lower the ratio by itself; one with real imports or code still counts.
Files that match `[growth] generated` or `[growth] vendor` are left out of every signal. One
ast-grep scan per check, configured by `rules/sgconfig.yml`, feeds the capability and surface
signals; `rules/capabilities.toml` maps imports to capabilities. The
skill lists each signal's threshold.

`init` proposes the `generated` and `vendor` lists for the common cases it finds
(`**/generated/**`, `*_pb2.py`, `dist/**`, `build/**`, `docs/**/templates/**`, design mock-up
folders under `docs/`; `node_modules/**`, `vendor/**`, `third_party/**`) and prints them for
review. Line counts and large-file warnings ignore these files too. Files under a top-level
`docs/` folder are not source unless a `source` glob starts with `docs/`, such as
`docs/**/*.py`. Every `check` prints an INFO note with the number of files these rules leave out.

## A crossing import can be a dated exception

An `[[exception]]` in `agent-practice-sprawl.toml` records a cross-module import you intend to keep, with a
reason and a date. Agent Practice Sprawl excludes that edge from new `edges` findings and tracks the
exception separately. Use this to record imports that were inside one module before a split
and now cross the new boundary.

```toml
[[exception]]
edge = "app.core -> app.perf : src/app/perf_config.py"
reason = "config reads the perf budgets until the perf module owns them"
since = 2026-11-24
expires = 2027-02-22
```

- `edge` is the `edges` finding's identity, `<importer module> -> <imported module> : <imported
  path>`, matched exactly. It names no importer file, as the `edges` baseline does not, so
  another file in the importer module that imports the same path is covered too.
- `reason` needs at least 5 words; `since` is a TOML date; `expires` is an ISO `YYYY-MM-DD`
  date on or after `since`. Existing repos in `observe` mode without `expires` get a migration
  warning (`exception-expiry`); in `enforce` mode a missing or expired `expires` date fails
  `check`. An unknown key, a missing required key, an `expires` before `since`, or a repeated
  `edge` is a config error.
- The set can only shrink. The `exceptions` section holds each exception under its edge id,
  valued 1, and fails on any exception the baseline does not have yet. A first check never
  seeds it from `agent-practice-sprawl.toml`: it starts empty, so every exception fails until it is accepted.
  Swapping a stale exception for a new edge fails too, since the new edge is a new identity.
  `agent-practice-sprawl accept exceptions --reason '...'` accepts a single new exception; for
  multiple new exceptions list each edge explicitly or pass `--allow-batch <N>` matching the
  exact count (and a `batch-accept:exceptions=<approver>` grant above `[guardrails] max_batch_accept`).
  Removing an exception drops its entry on the next `check` or `update`, so adding it back fails again.
- An exception whose import no longer exists warns as `exception <edge>: stale`, so it gets
  removed. While the import graph did not run, no exception is called stale.
- `check` prints `INFO exceptions: N dated import exceptions, oldest <date>`.
- `agent-practice-sprawl exceptions` lists them. `agent-practice-sprawl exceptions --propose --reason '...'` prints an
  `[[exception]]` entry for every `edges` finding that is new now, after moves are followed,
  not only the imports a split made cross. So run it on a tree where only `agent-practice-sprawl.toml` changed,
  and delete any entry that is not a split crossing before the accountable overseer reviews the rest. Without
  `--reason` it prints `reason = "TODO"`, which the config refuses, so the output cannot be used
  unread.
- `config-change` names each exception's keys by its edge, such as `exception.<edge>.reason`,
  so removing one does not renumber the others.

## A charter can say what a module may import

A charter can list what its module may import. Agent Practice Sprawl checks imports in Python,
TypeScript, Rust and shell against that list, and writes the matching rule file for each
language's own tool. The accountable overseer sets these keys, as with `owns`:

```toml
[[module]]
name = "proofs"
paths = ["src/book_workbench/proofs/**"]
owns = "Building and keeping proof PDFs for a title"
may_import = ["core", "production"]
public = ["src/book_workbench/proofs/__init__.py"]
external = ["pypdf"]
layer = "domain"            # optional
exceptions = [
  { import = "app.settings", reason = "settings move into core in plan X", expires = "2027-02-01" },
]

[layers]
order = ["app", "domain", "core"]   # top layer first
```

- `may_import` names the modules this one may import. Every other module is denied. Each entry
  must name a configured module. Leaving the key out allows every module. An empty list allows none.
- `public` lists the files other modules may import. Leaving the key out opens every file. An empty
  list closes every file.
- `external` lists the third-party packages the module may use. Standard-library imports, Node
  built-ins and relative imports are never judged against it. Leaving the key out allows any
  package. An empty list allows none.
- `layer` is optional. A module may import from its own layer and from the layers after it in
  `[layers] order`.
- `parent` is optional. It names the surface or layer charter for the module, usually
  `docs/charters/<surface>.md`. An empty string means the module has no charter file.
- `exceptions` lists imports that break the rules today and stay for now. Each names the target,
  a reason of at least 5 words and an `expires` date. Write the target the way the language
  names it: a dotted module in Python, a repo-relative path in TypeScript and shell, a `crate::`
  path in Rust, or a package name. An optional `from` glob limits it to some of the module's
  files.

A module that sets none of the five keys changes nothing. A module without `may_import` gets
no generated native rule, but agent-practice-sprawl still checks its other keys itself. Files in no module,
`tests` and `unassigned` are never judged, as importer or as target.

Charter `exceptions` and the top-level `[[exception]]` table do different jobs. A charter
exception excuses a `boundary` finding. An `[[exception]]` excuses an `edges` finding, keyed by
its edge. A resolved crossing needs neither an `[[exception]]` nor a baseline acceptance when
the importer lists the target in `may_import`, the target lists the importer in `consumers`,
the imported path matches the target's explicit `public` globs, and the layer rule passes.
Sprawl still checks the import against the charters. Config edits that exempt more imports
require a `limit-weakening` grant for the reported `charter-import` identity. The
[redesign approval record](plans/2026-12-15-charter-import-redesign-approvals.md)
lists the grants used for this repository's rollout.

### The findings

`boundary` fails by default. The other findings below default to warnings and can be made
blocking with `severity = "fail"` in their `[sections.<kind>]` tables. An overlap
`charter-mismatch` always fails because the module paths conflict.

| Finding | When |
| --- | --- |
| `boundary` | An import breaks `may_import`, `public`, `external` or `layer`. Or a native tool reports a break, a cycle or an orphan. Or a shell `source` cannot be resolved: that one always warns, whatever the severity, and a `# shellcheck source=` directive above the line fixes it. |
| `boundary-exception` | A charter exception has expired, or matches no import. |
| `charter-mismatch` | A module's `consumers` and the other modules' `may_import` lists disagree. A target with no `consumers` list, an importer with no `may_import`, and the `app` consumer are not compared. Two modules whose `paths` match the same file give an overlap, with identity `overlap a, b`, which always fails. |
| `charter-empty` | A module's `paths` match no files. |
| `rules-stale` | A file under `.agent-practice-sprawl/rules/` differs from what `agent-practice-sprawl rules generate` would write, is missing, or is extra. |

Overlaps and `charter-empty` are judged only for modules that set an import key. An overlap
with `tests` or `unassigned` is never a finding. Nor is one where the module listed first sits
inside the later one, such as `pkg.sub` listed before `pkg`: the first match decides where a file
counts, as `agent-practice-sprawl init` lays modules out. Any other overlap fails.

Each message names the module, quotes its `owns` and ends with a fix hint: change the import,
or ask the accountable overseer to change the charter. The `boundary-edges` baseline section, and
`boundary-edges-full` for Rust, counts distinct pairs of importing and imported files for each
module pair. If the charters can exempt a crossing, only the remaining imports count, under
an identity such as `residual:["a", "b"]`. An old `a->b` total gives no credit to that identity.
Use an expiring acceptance for any remaining debt that the accountable overseer approves.

With no boundary charter anywhere, `check` skips both boundary sections, so the first charter
seeds them. A baseline written before `boundary_rule` existed may still hold them empty. The
first run that judges such a section re-seeds it from what it measures, with one warning, and
records `boundary_rule`. `check --no-update` never saves that, so it fails instead and tells
you to run `update` once. A legacy repo that had a charter but zero crossings stored the same
empty section, so its first crossing after the upgrade is re-seeded, not failed. If that repo
gains crossings before its first upgraded run, review `boundary-edges` in the diff that run
writes, and remove any crossing the charter should not allow.
Remove redundant top-level `[[exception]]` tables and run `update` to drop their baseline rows
and edge accepts that are now exempt. A partial scan can report growth it already measured.
Only a complete scan can tighten an aggregate baseline or accept a new count.

### The rule files are generated, never written by hand

`agent-practice-sprawl rules generate` writes the rule files into `.agent-practice-sprawl/rules/`. `--diff` prints what would
change and writes nothing. `--charters FILE` reads the charters from a proposed file instead of
`agent-practice-sprawl.toml`. It refuses to write outside `.agent-practice-sprawl/rules/`, as through a symlink.

| Language | File | Tool `check --full` runs | Override |
| --- | --- | --- | --- |
| Python | `importlinter.ini`, one `forbidden` contract per module | import-linter 2.17 | `AGENT_PRACTICE_SPRAWL_LINT_IMPORTS` |
| TypeScript | `dependency-cruiser.cjs`, one rule per module | dependency-cruiser 18.9.0 | `AGENT_PRACTICE_SPRAWL_DEPCRUISE` |
| Rust | `deny/<crate>.toml`, `[bans]` per crate | cargo-deny 0.22, and cargo-modules 0.28 `dependencies --acyclic` and `orphans --deny` | `AGENT_PRACTICE_SPRAWL_CARGO_DENY`, `AGENT_PRACTICE_SPRAWL_CARGO_MODULES` |
| Shell | none | shellcheck 0.11 with `-x`, reporting only sources it cannot follow | `AGENT_PRACTICE_SPRAWL_SHELLCHECK` |

When two modules own files in one Python package, its `__init__.py` belongs to one of them and says
nothing about the other. The contracts that name such a package list modules one by one, with
`as_packages = false`, so a rule on the marker does not cover the files below it.

Agent Practice Sprawl also checks edges itself. The fast check reads Python, TypeScript and shell edges
from the import graph, ast-grep and `agent-practice-sprawl sh-scan`. `check --full` adds Rust module edges from
cargo-modules' `dependencies` output, since stable Rust has no way to forbid a sibling import.
Each dependency in a crate's `Cargo.toml` counts as an import by the files that name it in code.
Comments and string literals do not count, and neither do hidden folders, the crate's `tests`,
`benches` and `examples` folders, or a folder with its own `Cargo.toml`. If no file names it, it
counts as an import by the crate's root file. [Upgrade](installation.md#upgrade) describes what
this changes for an existing baseline.

Only `check --full` runs the native tools and the `rules-stale` comparison. A fast `check` and
the Stop hook do not report `rules-stale`.

A PreToolUse hook in [the optional agent plugin](agent-plugin.md) denies hand edits under
`.agent-practice-sprawl/rules/` in a repo with the `.claude/agent-practice-sprawl-gate.local` marker. It catches the edit tools, Codex
`apply_patch`, and shell commands that redirect into the folder or `tee` into it. It does not
catch other shell writes, such as `cp`, `mv` or `sed -i`. `rules-stale` in `check --full` is the
backstop for those. When a command cannot be split into words, such as one holding a heredoc,
the hook scans the raw text, heredoc bodies included. If the hook itself fails, it allows the
call and logs the error to the Stop hook's log.

To widen a rule, change the charter and run `agent-practice-sprawl rules generate`. A charter change needs [approval from the accountable overseer](checks.md#approval-authority-comes-from-the-calling-session).

## Module budgets and ceilings

When a module outgrows its configured `budget_lines`, compare the added work with its charter. For a proposed increase, show the current cap, measured lines, proposed cap, and why the responsibility belongs in this module. After the accountable overseer approves, update that module’s `budget_lines` in the configuration and review the result of `agent-practice-sprawl check --no-update`. The separate ceiling below still applies.

A module over 2,500 source lines gets a `module-ceiling` warning. Above 4,000 it fails
unless the accountable overseer records a sign-off in the module's `[[module]]` table. The ceiling
excludes test lines. The reason needs at least five words. A valid sign-off also silences the
2,500-line warning.

```toml
ceiling_signoff = { date = 2026-11-24, reason = "Keep current public interface together" }
```

The date may be a TOML date or a string. You can add `expires = 2026-12-24` inside the
sign-off, also as a date or string. Agent Practice Sprawl fails the over-ceiling module again the day
after expiration.

A budget reallocation counts as a split when one commit cuts at least as much as it
adds. This includes the full budget of a removed module. Agent Practice Sprawl counts none of that
commit's increases as raises. A raise also stops counting if a later change, committed
or in the working tree, restores the old limit or lowers it further.

A module whose `budget_lines` rose a second time within 30 days fails with
`redesign-due` until an authorized approval is recorded in a plan that matches `[plans] globs`.
Put the applicable line outside code fences.

- `Owner approved redesign of <module>: <YYYY-MM-DD>: "<quote>"`
- `Overseer approved redesign of <module>: <id>: <YYYY-MM-DD>: "<quote>"`

The date must be on or after the second raise. A malformed approval line fails with
`redesign-due` on the plan. A new or changed line gives a `redesign-approval` warning for
review. Delegated approval needs a matching
[workflow grant](checks.md#approval-authority-comes-from-the-calling-session). Record the
approver's actual words.
The check reads budget raises from Git history, including revisions that used an earlier config filename
(the latest 200 commits, within 5 s), and an uncommitted raise counts as today. Only modules in
the current config are judged. If git is missing, slow or shallow, one `redesign-due` warning
named `history` says the history was not fully read.

## Anti-auto-growth guardrails and hard ceilings

Three anti-auto-growth guardrails plus guaranteed hard fail ceilings stop agents from silently
growing limits, exceptions or accepted baselines.

### Check severity

Over-budget modules, redesign findings that require action, and accepted totals above
`max_accepted` fail by default. To report one of these as a warning, set
`severity = "warn"` in `[sections.module-budget]`, `[sections.redesign-due]`, or
`[sections.accepted-cap]`. The no-weakening gate checks changes to these settings.

### No-weakening gate

In `enforce` mode, `check` compares `agent-practice-sprawl.toml` and `.agent-practice-sprawl/baseline.json`
against `HEAD`. Any edit that weakens a limit — raising `budget_lines`, raising `cyclomatic_limit`
or other `[growth]` limits, raising `[guardrails]` or `[hard_limits]` ceilings (including removing
a stricter per-language hard limit), downgrading `mode = "enforce"` to `"observe"`, lowering a
section or smell severity, widening a module charter, adding a `[growth] untested`, `tests`, `generated` or `vendor` glob, adding `[[exception]]` or extending an
expiry date, or adding/raising baseline entries — fails with `FAIL limit-weakening` and a
deterministic 12-character hex digest of the exact weakening set. Downgrading `mode` from
`enforce` to `observe` or setting `[guardrails] max_expiry_days` above 90 (even in `observe` mode,
on a new config, or when already committed) still exits 1 and blocks the Stop hook unless approved.

To approve a legitimate weakening change, humans and overseers use one of two explicit paths
(neither is defaulted in CI, and any further edit changes the digest and invalidates approval):

- **Human CLI approval:** review the diff and run
  `agent-practice-sprawl check --no-update --approve-weakening <digest>`.
- **Managed workflow / overseer grant:** export
  `AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT='limit-weakening:<digest>=<approver-id>'`
  (or per-item `limit-weakening:<key>=<approver-id>`), scoped with
  `AGENT_PRACTICE_SPRAWL_APPROVAL_ROOT`.

Approved weakenings remain auditable as `WARN limit-weakening` lines quoting the approver and
digest.

**Deterministic net-negative module splits:** Splitting an existing `[[module]]` into two or more
cohesive `[[module]]` entries (either replacing the prior entry or carving out submodules while
keeping it) passes the no-weakening gate deterministically without `--approve-weakening` when:
every split module covers the same or narrower paths/tests, the sum of the split modules'
`budget_lines` is less than or equal to the prior module's `budget_lines`, every previously covered
file stays covered with zero hidden `unassigned` growth and no empty new split children, no charter
field widens (sibling split modules are allowed in `consumers` and `may_import`), and no other
limit, cap or `[hard_limits]` ceiling is weakened. `check` reports each verified split as an `INFO
module-split` line, and `agent-practice-sprawl split-check [--format json]` prints verified split
totals versus blocked net-positive raises, path drops, or ceiling weakenings.

### `[guardrails]` caps, batch review and mandatory expiry dates

```toml
[guardrails]
max_exceptions = 20          # max total [[exception]] entries (default 20)
max_accepted = 20            # max total accepted baseline regressions outside exceptions (default 20)
max_batch_accept = 5         # max entries accepted in one command without a batch-accept grant (default 5)
default_expiry_days = 90     # default lifetime for accept and exceptions --propose (default 90)
max_expiry_days = 90         # maximum allowed expiry horizon from today (default and hard limit 90)
```

- Exceeding `max_exceptions` or `max_accepted` fails `check` by default (`exception-cap`,
  `accepted-cap`). `accept` rejects additions that exceed either cap.
- Omitting identities on `accept exceptions` works only for a single new exception unless
  `--allow-batch <N>` matches the exact count. Accepting more than `max_batch_accept` entries at
  once requires `AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT='batch-accept:<section>=<approver-id>'`.
- Every `[[exception]]` and every accepted baseline regression (outside `exceptions`, which uses
  `[[exception]].expires`) needs an ISO `YYYY-MM-DD` `expires` date within `max_expiry_days`
  (default and hard limit: 90 days). `accept` accepts `--expires YYYY-MM-DD` (defaulting to
  `today + default_expiry_days`) and `exceptions --propose` prints `expires = YYYY-MM-DD`.
  Raising `max_expiry_days` above 90 is treated as a hard-limit weakening violation that blocks
  `check` unless explicitly approved via `--approve-weakening <digest>` or
  `AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT` (`limit-weakening:<digest>=<approver-id>` or
  `limit-weakening:guardrails.max_expiry_days=<approver-id>`, scoped with
  `AGENT_PRACTICE_SPRAWL_APPROVAL_ROOT`). `accept` and `exceptions --propose` also cap expiry dates
  at 90 days unless that `AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT` grant is present. Missing expiry
  dates warn in `observe` mode for backward compatibility and fail with a migration error in
  `enforce` mode. Expired entries fail `check` (`exception-expiry`, `accepted-expiry`).

`expiring_within_days` is optional. Leave it unset and `check` stays quiet about dates that
are still in the future. Set it to a positive number of days, or pass `--expiring-within 14d`
(`14`, `14D`, `off` and `0` are also accepted), and `check` adds warnings for `[[exception]]`
entries and accepted regressions that expire inside that window (`exception-expiring`,
`accepted-expiring`). The same run warns when a module's source lines exceed 90% of its
effective `hard_max_module_lines` (`near-ceiling`), including a module already over the ceiling.
The flag wins over the config value. `0` and `off` turn the window off. These warnings do not
fail `check`.

`agent-practice-sprawl radar <repo...>` prints the same warnings for each repository. It uses
`expiring_within_days` when that key is set, and 14 days when the key is absent. `--format json`
prints `repos` and `summary` with `repos`, `expiring`, `near_ceiling` and `errors`. The command
exits 0 when every repository can be read, and 1 when any repository cannot. Warnings do not
change that exit code. `--expiring-within off` still lists near-ceiling modules.

### Guaranteed hard fail ceilings (`[hard_limits]`)

`[hard_limits]` sets absolute ceilings that neither `accept`, `[[exception]]`, `budget_lines`,
`ceiling_signoff`, nor `[sections]` can bypass (`[sections.hard-limit]` is a config error).

```toml
[hard_limits]
hard_max_cyclomatic = 30       # default 30
hard_max_function_lines = 200  # default 200
hard_max_module_lines = 2500   # default 2500 (source lines)
hard_max_exceptions = 10       # default 10

[hard_limits.languages.python]
hard_max_cyclomatic = 25
hard_max_function_lines = 150
hard_max_module_lines = 2000
```

Per-language tables under `[hard_limits.languages.<lang>]` (`python`, `rust`, `typescript`,
`javascript`, `bash`, `c`, `cpp`, `go`, etc.; aliases like `py`, `rs`, `ts`, `sh`, `shell`
normalize to canonical names) override `hard_max_cyclomatic`, `hard_max_function_lines` and
`hard_max_module_lines` for matching files and modules, falling back to `[hard_limits]` defaults.
Exceeding any hard ceiling always emits `FAIL hard-limit` (blocking in `enforce` mode), and
`accept` refuses to record any function or exception above its hard ceiling. Raising `[hard_limits]`
or `[hard_limits.languages.*]` (or removing a stricter language override) is blocked by the
no-weakening gate unless explicitly approved.

## Plans: which files are plans and how many new modules they may add

The `[plans]` table controls plan linting and reconciliation.

```toml
[plans]
globs = ["docs/**/plans/*.md"]  # the default
new_modules = 6                 # the default
reconcile_tolerance = 0.25      # the default
```

`globs` lists the files treated as plans. `new_modules` is how many new modules or packages a
plan's complexity budget allows before that row needs a reason and a dated approval line. It
must be a whole number, 0 or more, and it overrides whatever the plan writes in the row's budget
column. Regrouping existing files into `[[module]]` entries in this file is not a new module for
that count: it adds no code and no responsibility. [ADR 0002](adr/0002-configurable-new-modules-limit-for-plans.md)
records why. See the
[checks reference](checks.md#plans-are-linted-for-a-complexity-budget-and-a-library-search).

`reconcile_tolerance` sets the extra fraction allowed for planned line counts.
Use a number from 0 to 1. At the default of 0.25, a plan for 100 new lines
allows 125. This allowance does not apply to the number of new modules.
The guardrails flag an increase in either `new_modules` or `reconcile_tolerance`
as a weakening.

## Choose the comparison branch

`[growth] base` is an optional branch name. The `diff-size` check measures changes from
`git merge-base HEAD <base>`. Without a setting it tries `origin/HEAD`, then `master`, then
`main`. The total for the branch warns above 400 changed lines or 20 changed files
in either mode.

The `api-break` and `contract-drift` gates ignore this setting. They always compare with the
default branch, `origin/HEAD`, then `master`, then `main`, and fail when there is none to compare
with. Any change of `base` is a `limit-weakening`, because it decides what the other checks see.

The Stop hook compares with its last passing check and fails above 1,000 lines in
enforce mode. After blocking once for size, it uses the blocked state as the new base.
Both comparisons exclude lock files, `generated` and `vendor` globs, and `.agent-practice-sprawl/`.

## Performance budgets

Use `agent-practice-sprawl perf` to run the commands in `[[perf]]` budgets. Both `check` and the Stop hook
skip them. If you use `just`, you can add a separate recipe.

```just
agent-practice-sprawl-perf:
    agent-practice-sprawl perf
```

A `wall` budget may set how many times hyperfine runs its command:

```toml
[[perf]]
name = "just-ci"
kind = "wall"
command = ["just", "ci"]
runs = 5
warmup = 1
reason = "Track full CI wall time"
```

- `runs` is a whole number from 2 to 100. Without it, hyperfine takes at least 10 timed runs, and more for a very short command.
- `warmup` is a whole number from 0 to 10 and defaults to 1. Warmup runs are not timed.
- Other kinds reject both keys. Releases without these keys ignore them and take at least 10 runs after 1 warmup.

One budget may take 1,800 seconds in all, warmup included. The default 11 runs therefore allow about 163 seconds each. Fewer runs keep the whole limit, so 5 runs and 1 warmup allow 300 seconds each. Above 11 runs the limit grows in proportion. A budget that passes the limit is reported as unavailable.

When `runs` is set, `perf` prints both counts beside the time. The baseline stores only the mean, so commit a change to `runs` or `warmup` together with a new baseline measurement. `check` reports the changed keys as `config-change` warnings.

## Moved files keep their findings

Findings are keyed by path, so `check` follows the files moved since the baseline's commit, the
last commit that changed the content of `.agent-practice-sprawl/baseline.json`, before it compares.
A commit that only renamed the baseline from an earlier release's folder (`.agentic-sprawl/`,
`.sprawl/` or `.growth/`) is skipped, and the commit before the rename is used. git's rename detection finds
committed, staged, unstaged and untracked moves, a move with small edits included (git's default
50% similarity). A moved file keeps its baseline entries, such as its copies and function
complexity, and a value that rose still counts as worse. With no committed baseline, or one that
changed since its commit, only moves since `HEAD` are followed.

A cross-module import edge and a module consumer follow a file that changed module only when the
file's new module did not exist at the baseline's commit, as after a split, and the file imported
the same path then. That holds for a split made in `agent-practice-sprawl.toml` alone, with no file moved, too.
A file that joins a module that already existed brings a new edge and a new consumer, and a new
import in a moved file is still new. Edges and consumers are traced through Python imports only,
so a TypeScript file that moves to another module still shows its edges as new.

A `moves renames` warning says git skipped inexact rename detection because too many files
changed; a moved file with edits may then show as new, so raise git's `diff.renameLimit`. An
`INFO` line says when moves were followed only in part: git took over 10 s, so no moves were
followed that run, or the baseline commit's config, under its current or an earlier release's
name, could not be read, so moved files take
their old modules from the current one.

## The baseline only drops unless someone accepts a regression

Each `check` lowers baseline values that improved and drops entries that are gone. Only
`accept` raises a value, and it needs a reason of at least 5 words that no other entry already
uses. Hand edits to `agent-practice-sprawl.toml` or the baseline show up as `config-change` warnings, compared
with `HEAD`. So does a v2 pair's `first_seen` record that was removed, dated later or valued
higher, since each restarts or slows its 30 days; a `first_seen` date must be `YYYY-MM-DD`. Commit both files after `init`. A file that is not committed gives no config-change warning.
