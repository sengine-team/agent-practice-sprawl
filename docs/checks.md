---
kind: reference
status: active
created: 2026-11-28
last_verified: 2026-12-19
---

# Agent Practice Sprawl check reference

Use this reference to look up what each check measures, when it runs, and how to
configure its findings. The [usage guide](usage.md) explains how to run a check and read
its result. See [configuration](configuration.md) for module, import, budget, and
baseline settings.

- [Measurement tools and overrides](#measuring-tools-are-pinned-by-version)
- [Scratch files](#where-sprawl-puts-scratch-files)
- [Code smells](#code-smells-are-ratcheted-per-smell-and-every-one-starts-as-a-warning)
- Architecture checks for [version pairs and shims](#architecture-leftovers-v2-pairs-and-shims),
  [structure and history](#architecture-smells-from-structure-plus-history),
  [abstractions and pass-throughs](#architecture-leftovers-one-implementation-abstractions-and-pass-throughs),
  and [API breaks and unused code](#api-breaks-dead-code-and-unused-dependencies)
- [Reuse and dependency licenses](#reuse-a-library-before-writing-one-and-check-its-license-first)
- [Plans](#plans-are-linted-for-a-complexity-budget-and-a-library-search) and [decision records](#decision-records-are-linted-when-docsadr-exists)

The [Agent Practice Sprawl skill](../skills/agent-practice-sprawl/SKILL.md) lists finding names and ways to address them.

## Agent Index

- **Kind:** reference
- **Status:** active
- **Read when:** investigating an Agent Practice Sprawl finding, selecting checks, or diagnosing an unavailable measuring tool.
- **Search terms:** check --full, check --strict, tool-unavailable, smells, architecture, dependencies, licenses, reuse, plan-lint, adr-lint, large-file, large-module, test_warn_lines, module_warn_lines

## Measuring tools are pinned by version

`check` runs `lizard==1.26.1` through `tools/lizard_rows.py` for function complexity, `npx --yes jscpd@5.4.3` for copied
code, `grimp==3.20` with `dependency-cruiser@18.9.0` for imports, and
`uvx --from ast-grep-cli==0.51.3 ast-grep` for imports by name and public surface. A tool that is missing or
offline gives a `tool-unavailable` warning for its sections. It never counts as a pass. The
environment variables `AGENT_PRACTICE_SPRAWL_LIZARD`, `AGENT_PRACTICE_SPRAWL_JSCPD`, `AGENT_PRACTICE_SPRAWL_GRIMP`,
`AGENT_PRACTICE_SPRAWL_DEPCRUISE` and `AGENT_PRACTICE_SPRAWL_ASTGREP` replace each tool's command.

`agent-practice-sprawl sh-scan` reads shell scripts with `shfmt --to-json`: `shfmt` from `PATH`, else
`mise x shfmt@3.14.1 -- shfmt`. `AGENT_PRACTICE_SPRAWL_SHFMT` replaces the command. A missing `shfmt` is a
`tool-unavailable` warning and exit 2, never a pass.

The smell tools are pinned the same way: `uvx ruff@0.17.6`, `uvx pydoclint==0.12.0` and
`uvx complexipy==9.0.0` for Python, and ESLint 10.15.0 with eslint-plugin-sonarjs 4.2.2 and
typescript-eslint 8.73.0 through `npx` for TypeScript and JavaScript. `AGENT_PRACTICE_SPRAWL_RUFF`,
`AGENT_PRACTICE_SPRAWL_PYDOCLINT`, `AGENT_PRACTICE_SPRAWL_COMPLEXIPY` and `AGENT_PRACTICE_SPRAWL_ESLINT` replace them.
pydoclint parses with the Python that runs it, so it runs as `uvx --python X.Y` with the minimum
of `requires-python` in the repo's `pyproject.toml`, when there is one. ruff and complexipy have
their own parsers and read every Python version's syntax.

Agent Practice Sprawl reads definitions for the architecture checks from universal-ctags when
`ctags --version` reports Universal Ctags. BSD ctags, including the macOS default, is ignored.
When universal-ctags is absent it runs `tools/symbols_dump.py` using
`uv run --no-project --with tree-sitter-language-pack==1.25.2`. Both extract definitions
for Python, TypeScript, JavaScript and Rust.

Run `agent-practice-sprawl warm` with network access to cache the Python, TypeScript, TSX, JavaScript,
and Rust grammars for offline use. When the architecture check needs a grammar and cannot
download it, Agent Practice Sprawl reports `tool-unavailable` and points to `agent-practice-sprawl warm`.
`AGENT_PRACTICE_SPRAWL_SYMBOLS=ctags` or `AGENT_PRACTICE_SPRAWL_SYMBOLS=tree-sitter` selects one tool. Any other value
makes the source unavailable. `AGENT_PRACTICE_SPRAWL_CTAGS` and `AGENT_PRACTICE_SPRAWL_TREE_SITTER` replace their commands.

`check --strict` exits 1 in any mode when a fast source is unavailable or timed out, and names the
sources on stderr. A gate such as `make test` uses it so a missing tool cannot pass silently. Without
`--strict` the missing tool is only a `tool-unavailable` warning, and the Stop hook stays that way.

jscpd always gets `--min-tokens 50` and `--min-lines <dup_min_lines>` as appended arguments, so they
also apply under a `AGENT_PRACTICE_SPRAWL_JSCPD` override. The smallest copied block is `dup_min_lines` in
`[growth]`: `init` proposes 8, and the built-in default for a config without the key is 12.

## Where Sprawl puts scratch files

The branch diff check creates an `agent-practice-sprawl-objects-*` directory for temporary Git
objects. Sprawl tries a writable `TMPDIR` other than `/tmp` first, then the `path` and
`fallback_paths` under `[disk_scratch]` in
`${XDG_CONFIG_HOME:-~/.config}/agent-practice/host.toml`. If none is usable, it uses Python's system temporary directory.
For example, run `TMPDIR=/path/to/writable/scratch agent-practice-sprawl check --no-update`.
Sprawl removes the temporary object directory when measurement unwinds, including after a
`SIGTERM` handled by the checkout CLI. A forced kill can interrupt cleanup.
The [Stop hook](agent-plugin.md#how-the-hook-checks-a-repository) also owns a scratch directory
for the check it launches.

## Code smells are ratcheted per smell, and every one starts as a warning

`rules/smells/catalogue.toml` lists 23 smells, such as swallowed exceptions, placeholders, TODOs
without an owner, tests without assertions and too many parameters. Each smell has its own section,
`smell-<id>`, whose identities are `<path>::<enclosing function>` (`<module>` for top-level code)
with a count of places. A new identity or a higher count is a finding, and the report adds the
catalogue's one-line fix to it. A smell entry moves to another file only when its own function
or file is gone, as after a rename or a split; a smell fixed in one file never hides a new one in
another.

Every smell starts as `warn`. To make one fail in enforce mode, set
`[smells.<id>] severity = "fail"` or `[sections.smell-<id>] severity = "fail"`; if both are set
they must agree. `severity = "off"` stops measuring the smell, and its baseline entries are kept
untouched. `[smells.<id>] threshold` changes a function smell's limit.

Four sources produce smells: `smells-python` (ruff, pydoclint, complexipy), `smells-astgrep`
(the one ast-grep scan), `smells-functions` (lizard's metrics) and, with `check --full` only,
`smells-ts` (ESLint). After they run, their counts are summed into the smell sections. A smell
section is judged only when every fast source that feeds it succeeded, so a missing linter gives
a `tool-unavailable` warning and leaves that smell's baseline alone. ESLint's places go in a
separate section, `smell-<id>-full`, so the fast `smell-<id>` section has the same value with
or without `--full`.

Lizard applies `too-many-parameters`, `deep-nesting` and `file-complexity` to the languages
listed for those smells, including Bash. Lizard reports zero Bash parameters and can undercount
nesting.

Two smells read what the code says about a failure. `swallowed-exception` leaves out a handler that
hands its error on, by a call, a `return`, or a name or object that is read later, on every way
through it. A report behind `if verbose:` or in a `debug` log still counts, because it is usually off.
`or-true` leaves out a `|| true` with `# may fail: <reason>` after it or in the comment directly
above. Other comments do not count.

Linters run with isolated configs and ignore suppression comments, which the `suppression` smell
counts instead. Generated and vendored files have no smells. Test files have no comment or
naming smells and no placeholders (`in_tests = false`), and only test files have test smells. A
baseline written before smells existed gets each smell section seeded on its next check,
with one `baseline` warning per section.

## Architecture leftovers: v2 pairs and shims

The `architecture` source flags what a half-finished migration leaves behind. Its sections use
`<path>::<name>` identities, with `<module>` for a whole file.

| Section | What it holds | Default severity |
| --- | --- | --- |
| `arch-version-pair` | Two live copies, such as `store.py` and `store_v2.py`, valued by the old copy's callers | warn |
| `arch-dead-shim` | A shim or re-export module that nothing imports | fail |
| `arch-shim` | A shim that still has importers, valued by their count | warn |

A v2 pair is two names that match once a version marker is stripped. The strong markers are
`_v<N>`, `new_`, `old_`, `legacy_`, `_compat`, `_legacy`, `_old` and `_new`, and their camelCase
forms such as `StoreV2`, `newStore`, `LegacyClient` and `ClientCompat`. Files with a strong marker
pair within one folder, and so do definitions. A trailing `2` is a weak marker: it pairs
definitions within one file only, and never after `log`, `atan`, `sha`, `md`, `vec`, `base`,
`http` or `utf`. A name that starts with `_` once stripped never pairs. Both copies must have
importers or callers outside the tests. A pair is judged once it is more than 30 days old, or
sooner when the old copy gains callers. A name outside the marker list, such as `store_next`, is
not a pair, but its copied code still shows up in the `clones` section.

The baseline keeps each live pair's first-seen date and lowest old-copy caller count under
`first_seen`. The 30 days start at the first check that saves the baseline: a plain `check` or
`update` saves it, and `check --no-update` never does, so a pair seen only by `--no-update` runs
is never judged on age. `improve` and `accept` keep the dates, and a rename carries them to the
new path. A pair that disappears loses its date and starts again if it comes back.

A shim is a module whose module-level statements are 90% or more re-exports. It is also a shim
when its header comment, before the first statement, carries a marker such as "deprecated",
"backwards compat", "legacy shim" or "kept for compatibility", or when it calls
`warnings.warn(..., DeprecationWarning)` at module level anywhere in the file. A re-export is
`export ... from`, `pub use`, Python's `__all__`, or a Python `from X import ...` that is a star
import, aliases every name to itself, lists every name in `__all__`, or sits in a module with no
function or class. So a module with nine imports and one function is not a shim. A package's own
`__init__.py`, `index.ts` or `mod.rs` re-exports its API on purpose, so it counts only with a
marker, or when its folder is named compat, legacy or shim. Importers come from the import graph
and exclude tests. A file the graph did not read, such as Rust, unpackaged Python or TypeScript
with no tsconfig above it, goes in `arch-shim` with value 0 and never fails.

## Architecture smells from structure plus history

The `arch-history` source runs only in `check --full`. It reads the import graph and the same
git history as `module-cochange`, which is read once per run. Source files only count. All three
sections warn by default. An edge counts as coupled when its two files changed in the same commit
more than 2 times.

| Section | What it holds |
| --- | --- |
| `arch-unstable-interface` | A file over 10 files import, more than 10 of them coupled to it |
| `arch-crossing` | A file with more than 4 coupled importers and more than 4 coupled imports |
| `arch-divergent` | A file whose commits form 3 or more groups of at least 2 commits, commits joined when they share another source file |

When the history rule is not met (shallow clone, fewer than 20 commits, git failing), the three
sections are skipped with an info note and keep their baseline entries. When reading the history
times out, the `history` source is a `tool-unavailable` warning, and so are `cochange` and
`arch-history` with the reason `needs history`. Their sections are not judged and keep their
entries.

## Architecture leftovers: one-implementation abstractions and pass-throughs

The `structure` source adds three sections, all warn by default, from the same ast-grep scan and
the lizard function list. The rules are `rules/architecture/abstractions/` and
`rules/architecture/passthrough.yml`.

| Section | What it holds | Identity |
| --- | --- | --- |
| `arch-single-impl` | A Python `Protocol` or `ABC`, a TypeScript `interface`, a Rust `trait` or a C++ class with a pure virtual function, with exactly one implementer outside tests | `<path>::<Name>` |
| `arch-passthrough` | The number of functions in a file whose whole body is one `return F(args)` or `F(args)` with exactly the function's own parameters | `<path>::<module>` |
| `arch-middle-man` | A class with at least two methods where at least half are pass-throughs | `<path>::<Class>` |

Implementers are matched to abstractions by name within one language: explicit subclassing,
`implements` and `impl Trait for`. A Protocol that is only satisfied structurally has none. Files
under the `tests` globs hold neither abstractions nor implementers, because test doubles implement
an interface on purpose. A class that is itself an abstraction does not implement another one, and
two abstractions with the same name in one language are not reported. List a deliberate one in
`[architecture] seams` as `path::Name`.

A pass-through compares text. A leading `self`, `cls`, `this` or Rust `self` is dropped from the
parameters, and one leading argument of that kind from the arguments. Annotations, defaults, `?`
and `mut` are dropped, and `*args`, `**kw` and `...rest` must be passed the same way. A C++
parameter drops its type, `const`, `&`, `&&` and default, and keeps the name. A keyword
argument `a=a` forwards `a`; `a=b` does not. An argument `this->x` forwards `x`, and
`std::forward<T>(x)` and `std::move(x)` forward `x`, including a leading `::` and nested
template arguments. A bare `move(x)` or `forward<T>(x)` stays as written. Reordered, added, dropped or computed
arguments are not a forward. A function with no parameters counts only when it calls a method
on an object (the callee has a `.` or `->`), so a bare `run()` entry point does not.
A callee built with arguments or a string of its own, such as
`build_opener(HttpsOnly).open(request)` or `Path("/x").exists()`, is not a forward.
Constructors, destructors, operators, `virtual` and `override` functions, and Python functions
with a decorator other than `staticmethod`, `classmethod`, `property` or `override` are left
out. A function the lizard list does not contain is not counted. Pass-throughs and middle men
are judged in source files only.

`rules/surface/export-cpp.yml` counts a header's public symbols: a function declaration, a
class, a struct, an enum, a using alias or a constexpr variable at namespace scope. A symbol
in a `detail` or `internal` namespace is left out. Those two names are the default
`[privacy] private_namespaces`.

Two C++ gaps stay open. `cognitive-complexity` has no C++ or Rust source. complexipy is
Python-only, and lizard's cyclomatic complexity and nesting depth are already `deep-nesting`
and `hard_max_cyclomatic`. `arch-dead-code` has no C++ tool. Finding unused C++ needs a
compiler database and clang, which this check does not run.

## API breaks, dead code and unused dependencies

Two more sources run only in `check --full`: `api-break` and `dead-code`. A tool runs only when
its condition holds, and a tool that holds its condition but cannot run makes the source a
`tool-unavailable` warning, never a pass. Counts ratchet like the other sections.

| Section | What it holds | Identity | Default severity |
| --- | --- | --- | --- |
| `arch-api-break` | A break in the public API of an `[architecture] public_packages` entry since the merge-base, from griffe for Python and `cargo-semver-checks` for a crate | `<package>::<object>: <message>` | fail when new |
| `contract-drift` | A removed, changed or newly required export in the emitted `.d.ts` of a `[contracts] ts_packages` folder since the merge-base, from the repo's `tsc`. Only exports reachable from the `package.json` entry points count: a `dist/` entry is mapped through the tsconfig's `outDir` and `rootDir` to its one source, such as `src/canvas.ts` or `src/canvas/index.ts`. Each `exports` condition, fallback-list condition and `typesVersions` redirect is mapped on its own, except that a `types` condition answers for its siblings. Each entry is compared with the HEAD entry of the same subpath and conditions, else with the mapped entries of its subpath, and a new condition must keep what every earlier one of its subpath offered. A name is reported once. An entry that mapped at the merge-base and does not at HEAD, or whose replacements all do not, is a finding. Any other entry that does not map is noted as `partly covered` or `not covered` and the rest are still compared. Such a package keeps its stored entries, except a `removed` one whose name a mapped entry exports again. Also a removed or changed symbol in a `[contracts] cpp_libraries` library against its stored `.sprawl/abi/<name>.abi`, from `abidiff`. The first run writes a missing dump. | `<package>::<symbol>: <message>` | warn |
| `schema-coexistence` | One data shape defined as two or more of a serde struct or enum, a Pydantic model and a Zod `z.object`, grouped by name without a trailing `Schema`, `Model`, `Dto`, `In` or `Out`. Reports a group with no `[contracts] schema_sources` entry, a copy in a language that is neither the source nor `hand_kept` and outside the entry's `generated` globs, and a `hand_kept` copy whose field names differ from the source's, compared without case, `_` or `-`. Test files are skipped. | `<shape>: <message>` | warn |
| `arch-dead-code` | Unused code from vulture (source files only) and knip (unused files, exports and types) | `<path>::<name>`; `<path>::<file>` for a whole unused file | fail when new or higher |
| `arch-unused-dependency` | Unused dependencies from deptry (DEP002), knip (`dependencies`, `devDependencies`) and `cargo-machete` | `<manifest>::<dependency>`, such as `pyproject.toml::requests` | warn |
| `reimplementation` | A function that does by hand what the standard library covers: atomic write, JSON file I/O, file hash, retry with backoff, argument parsing, path containment, hex or base64 coding, TOML or YAML parsing, date parsing (`rules/purpose`, see its README). Only functions of at most 25 lines count. Utilities, vendored, generated and test files are left out; `[reuse] utilities` lists the utilities | `<path>::<function>#<purpose>` | warn |

vulture names the code it finds, so its names repeat: `os` for an unused import, `unreachable` for
unreachable code. An entry follows a file rename, but it never moves to another file with the
same name, so removing one dead import does not hide a new one elsewhere. The same holds for every
`arch-*` section.

Unused dependencies only warn. deptry and knip run outside the project's environment, so they can
miss a package that is imported under another name, such as `pillow` imported as `PIL`. A
dependency that Python loads with a literal `importlib.import_module("name")` counts as used. Remove
the dependency, or `accept` it with the reason it is used.

The base for API breaks is the merge-base of `HEAD` with `origin/HEAD`'s branch, else `master`,
else `main`. `[growth] base` does not change it. With none of these, the check fails. A package that is new since the
merge-base is skipped with a note while the rest still run.

To change a severity, set `[sections.<name>] severity`, for example
`[sections.arch-dead-shim] severity = "warn"`. The `[smells.<id>]` table is for the smell
catalogue only. The `[architecture]` table holds `seams`, `literal_allowlist` and
`public_packages` for the later architecture checks; `config_changes` reports every edit to it.

## TypeScript filesystem writes: known gaps

The `write-capability` and `write-ownership` sections count a TypeScript or TSX call as a file
write when it reaches Node's `fs`, `fs/promises`, `fs-extra` or `graceful-fs`. These forms are
not counted:

- a name destructured from `fs` in two steps, as a nested pattern, with a default value or by
  assignment: `const { promises: p } = d; p.rm(x)`, `const { promises: { rm } } = d`,
  `const { rm = y } = d`, `({ rm } = d)`
- a name destructured from a copy of an `fs` binding: `const c = d; const { rm } = c`
- a `require` cast in parentheses or angle brackets, with a non-null `!`, or to a union or
  generic type: `(require("fs") as any).rm(x)`, `<any>require("fs")`
- a cast on a single member: `const rm = require("fs").rm as any`
- a `require` of a template string, with a comment inside, or split over lines with a trailing
  comma: ``require(`fs`)``, `require(/* c */ "fs")`
- the default export of a dynamic import: `(await import("fs")).default`
- an `import()` handled with `then`: `import("fs").then((d) => d.rm(x))`
- an assignment after a bare declaration, under a name other than `fs`, `fsp`, `fsPromises` or
  `promises`: `let d; d = require("fs")`
- a copy of an `fs` binding used as the receiver: `const c = d; c.rmSync(x)`
- a receiver followed by `!`, a comment or a bracketed member: `d!.writeFileSync(x)`,
  `d /* c */ .writeFileSync(x)`, `d["writeFileSync"](x)`
- functions that only `fs-extra` has, such as `remove` and `outputFile`

Where assignments copy a name in a circle, such as `fs = fsp` in one function and `fsp = fs` in
another, only some of the writes through those names may be counted.

## Rust filesystem writes: what is left out, and known gaps

A `fs::` call counts as a file write. It is left out only when the same file declares `mod fs`
without `cfg` or `path`, in scope at the call, with no other `fs` binding, item macro or
`extern crate` in that file, and the module's body or file has no `pub use`, no `use` of a glob or
of anything named like `fs`, no item macro and no conditional module. A shim reached through
`use crate::`, `self::` or `super::` is therefore counted.

These writes are not counted:

- a call through another name for the module: `use std::fs as f; f::write(a, b)`
- a function imported by name: `use std::fs::write; write(a, b)`
- a macro called inside the function that expands to `use std::fs`
- a procedural attribute on `mod fs` that changes what the module holds
- a constant that names the standard function: `pub const write = std::fs::write`
- the standard library under another name: `use std as s`
- a `DirBuilder` held in a variable: `let mut b = fs::DirBuilder::new(); b.create(path)`. The
  one-expression form, `fs::DirBuilder::new().create(path)`, is counted
- a `#[path]` file when both candidate `fs.rs` files exist

## Which files count toward module cohesion

A file that no other file imports, and that imports nothing from its own module, is still counted
unless something shows that it is started by name. The import graph cannot say
which module a file started by name belongs to, so such a file is left out. The evidence is:

- a `#!` first line
- a Python `if __name__ == "__main__":` guard
- the name `__main__.py`, `conftest.py`, `setup.py`, `manage.py`, `noxfile.py`, `asgi.py` or
  `wsgi.py`
- a tool config name such as `vite.config.ts`, or a TypeScript `.d.ts` declaration file
- a test setup file: `setup` in a `test`, `tests` or `__tests__` folder, or `setupTests`, as
  `.js`, `.ts`, `.jsx`, `.tsx` or their module forms
- a `[project.scripts]` or `[project.gui-scripts]` target in the root `pyproject.toml`

An import from a test does not count.

An `__init__.py` joins the files linked to it only when a file of the module imports it and it
defines a function or class of its own. Imports, constants such as `__version__` or `__all__`, and
a module-level `__getattr__` or `__dir__` join nothing. Of the files it imports, it joins only
those whose imported names its own code reads, so one small function does not join everything the
file re-exports.

Two kinds of Python link are missing from the import graph. They are read from the text of the
files, and only for a module that would otherwise be reported. A name imported from a package
links the importer to the file that defines the name, through any `__init__.py` that only passes it
on. A file that imports a sibling by its bare name, as a script started by its path can, is linked
to that sibling unless the name is a standard library module.

## Module cohesion for C and C++

Files of a module that include the same header, directly or through other headers of the module,
form one group. A header that every file reaches, such as a common types or logging header,
therefore makes the whole module one group.

## Reuse a library before writing one, and check its license first

The reuse checks find code that a library or the standard library already covers, and dependency
licenses that do not fit how the repo ships. They also point to `library-search` before new code is
written, and to the clean-room skill when a license rules out copying.

### Sections and the license finding

| Kind | When it runs | What it means | Default severity |
| --- | --- | --- | --- |
| `reimplementation` | every `check` | A function of at most 25 lines does by hand what the standard library covers (see the table above). | warn |
| `fork-or-upstream` | every `check` | Code reaches into a dependency's internals in more than 3 places: it patches the dependency's attributes or reads its private names. `self` and `cls` never count. | warn |
| `vendor-or-clean-room` | `check --full` | A dependency is used for at most 2 imported names but brings 20 or more packages. Large frameworks are never proposed, such as torch, numpy, django or react. | warn |
| `license` | `check --full`, with a `[licenses]` table | A dependency's license does not fit `[licenses] ship`. | fail or warn, see below |

`fork-or-upstream` proposes a fork, or asking upstream for a public way to do the same thing.
`vendor-or-clean-room` proposes vendoring the part the repo uses, or a clean-room rewrite. Its
detail carries the dependency's license verdict when `check --full` read one. Add more frameworks
that should never be proposed with `[reuse] frameworks`.

### When a license finding fails

A `license` finding fails when a dependency the repo declares itself has an `avoid` or
`clean-room` verdict. A dependency that only arrives with another one, such as the CUDA packages
torch installs, is installed but not shipped. On such a dependency the same verdicts only warn. Set
`[licenses] bundles = true` when the repo ships its whole environment, and they fail too. A
`dynamic-link-only` verdict always warns.

Each ecosystem's tool reads only what ships:

- **Python.** pip-licenses reads the repo's `.venv`. It keeps the packages that `uv export
  --no-dev --frozen` lists, so dependency groups and dev extras such as `dev` or `test` are left
  out. Without a `uv.lock`, or when `uv export` fails, it judges the direct runtime dependencies
  and warns that it did.
- **Rust.** `cargo metadata --offline --locked` follows normal and build dependencies only.
- **npm.** license-checker reads `node_modules` with `--production`. It reads only the `package.json`
  and `node_modules` at the repo root. Packages in subfolders are not checked.

A repo that declares runtime dependencies but has no `.venv` or `node_modules`, or one that holds
none of them, gets a `tool-unavailable` warning that says to run `uv sync` or `npm ci`. It never
passes with nothing read. When only some declared packages are installed, the check warns and
names the missing ones.

Python license checks read `pyproject.toml` projects only. A repo whose dependencies sit only in
`requirements*.txt`, `setup.py` or `setup.cfg` reports `no pyproject.toml dependency list to read`,
and `uv sync` does not fix it. Either add a dependency list to `[project]` in `pyproject.toml`, or
accept that the Python license check is unavailable for that repo.

To clear a failing license, check the upstream license by hand. Then record it in
`[licenses.overrides]`. The key is the finding's identity: `python:<name>`, `npm:<name>` or
`rust:<name>`. Write Python and Rust names the way the code does: lower case, with each run of `-`,
`_` and `.` as a single `-`, so `Foo_Bar` becomes `python:foo-bar`. npm names stay as written. The
`license` must be an SPDX id that `rules/licenses.toml` knows; an unknown id is `avoid` again. The
`reason` needs at least 5 words:

```toml
[licenses.overrides."python:some-package"]
license = "MIT"
reason = "upstream LICENSE file says MIT"
```

If the real license is proprietary and no SPDX id fits, remove the dependency, or rebuild what it
does with the [clean-room skill](../skills/clean-room/SKILL.md). A dependency that is installed but
not shipped, and has no declared license, already only warns unless `[licenses] bundles = true`.

### The `[licenses]` and `[reuse]` tables

| Key | Default | What it sets |
| --- | --- | --- |
| `[licenses] ship` | `"private"` | How the repo ships. `private`: the code stays in house, so copyleft dependencies are allowed (AGPL and source-available licenses such as BUSL warn, and no license is `avoid`). `permissive`: the code is distributed under a permissive license, so permissive code is vendored with notice, weak copyleft is dynamic-link only, and strong copyleft needs a clean-room rewrite. `proprietary`: the code is distributed closed, so strong copyleft is `avoid` and weak copyleft is dynamic-link only or clean-room. Any `[licenses]` table turns the license check on, even an empty one. |
| `[licenses] bundles` | `false` | `true` when the repo ships its whole environment, so transitive verdicts fail like direct ones. |
| `[licenses.overrides."<ecosystem>:<package>"]` | none | `license` (an SPDX id) and `reason` (5 or more words) for a package whose printed license is wrong or missing. |
| `[reuse] utilities` | `[]` | Folders, files or globs where hand-written helpers belong; `reimplementation` skips them. |
| `[reuse] own_copyright` | `[]` | Copyright holders that are the owner's, so the weekly copied-file check skips their files. |
| `[reuse] frameworks` | `[]` | More frameworks `vendor-or-clean-room` never proposes, by distribution or import name. |

The license table itself is `rules/licenses.toml`. It maps SPDX ids to families, gives each family
a verdict per way of shipping, and lists the names tools print instead of SPDX ids. A license it
does not know is `avoid`.

### Search for a library before building one

Run `agent-practice-sprawl library-search` before writing a module of more than about 150 lines, and before
writing anything that parses, talks to another process, authenticates, retries, handles files or
handles time:

```bash
agent-practice-sprawl library-search --terms "retry backoff" --need "retry flaky HTTP calls" --out docs/library-search/retry.md
```

It queries PyPI, npm and crates.io by default. To add GitHub, name every source you want:
`--ecosystems pypi,npm,crates,github`. It writes a Markdown table of candidates with each license
verdict for the repo's `ship`, Scorecard and advisories. The report ends with an empty verdict
section to fill in. A plan links the report under `## Library search`.

`library-search` sends only `--terms`, which must be 1 to 5 generic words. `--need` stays in
the report. The tests use recorded answers and never touch the network. `uvx` and `npx` may also download the
pinned tools on first use, such as pip-licenses, license-checker-rseidelsohn, ScanCode, ast-grep,
jscpd and lizard.

A term that names a repo under the portfolio roots is refused before any request. The command reads
those roots from `--roots <repo folders>`, or else from `$XDG_CONFIG_HOME/agent-practice-sprawl/portfolio.toml`
(`~/.config/agent-practice-sprawl/portfolio.toml` when the variable is unset). `--roots` takes precedence.
With neither, the command exits 2 and asks for them.

### Weekly proposals: copied library files and known vulnerabilities

`agent-practice-sprawl portfolio` adds two proposals to its weekly report:

- **`copied-library-file`.** ScanCode reads each repo's files at `HEAD` from a copy outside the
  repo. A file is proposed when it carries a copyright line from a holder that `[reuse]
  own_copyright` does not list. A license header alone does not flag a file. Vendored, test and
  generated files are skipped. Results are cached by file content. A file ScanCode fails on in 2
  runs is not sent again, and the report notes how many there are per repo.
- **`vulnerability`.** osv-scanner reads the lockfiles at `HEAD` and looks the package names and
  versions up at osv.dev. It does not resolve manifests online (`--no-resolve`). When osv.dev
  can't be reached it reports itself unavailable, and the reason says so. Install `osv-scanner`
  separately to run this check.

## Large files and large modules warn

`wide-folder` warns when a folder directly holds more than 20 source files or 40 test files. It counts the two kinds separately and skips generated and vendored files and trivial Python package initializers. The warning has no baseline, adds no scope points and never fails a check. JSON reports the folder, kind, file count and limit in `measurement.wide_folders`.

`linked-prefix-group` warns for both prefix groups when a file in one group imports a file in the other. The groups can be in different folders within the same module. The warning adds no scope points and has no baseline entry.

`large-file` warns on a source file above `[growth] warn_lines` (default 800) and on a test file above `[growth] test_warn_lines` (default 2000). The detail names the limit that applied: `900 lines (warn above 800)` for source and `2150 lines (test file, warn above 2000)` for a test. Files that match `generated` or `vendor` are skipped. `large-module` warns on a module above `[growth] module_warn_lines` (default 2000), for example `2100 source lines (warn above 2000); split it into smaller modules`. Source lines and test lines are measured apart, each against the limit, so a module's attached tests never hide its source size. The `unassigned` module is skipped. Neither finding fails, in any mode, and `large-module` does not depend on the module's `budget_lines`. `check --format json` lists the test files in `measurement.large_test_files`. The code is `lines.py` (`large_modules`), `checks/measurement.py` and `commands/judge.py`.

## Plans are linted for a complexity budget and a library search

`agent-practice-sprawl plan-lint [--all]` checks the plan files that match `[plans] globs` (default
`["docs/**/plans/*.md"]`). Only plans that differ from `HEAD`, are untracked, or were added or changed in
commits on the branch since its merge base with the base branch (`[growth] base`, else
`origin/HEAD`, `master`, `main`, the same base `diff-size` uses) are checked, so old plans never
fail; `--all` checks every plan. A note says which base was used (`plan-lint: linted plans changed
since <sha> (<base>)`; stderr for `plan-lint`, an INFO line in `check`). A stale `origin/HEAD`
makes old plans count as branch changes, so set `[growth] base` then. A plan renamed on the branch
is linted under its new name, and a deleted plan is not linted. `check` finds the merge base once
for `diff-size` and plan-lint. All the git calls that find the base and its changed plans share
5 s. When no base branch is found, only plans that differ from `HEAD` are checked, and the note
says so. When git takes longer than that, no plans are checked: a `plan plan-lint` warning and the
note say so and say to run `--all`, so the run never reads as a pass. `--all` looks up no base.
It prints `<plan>: <problem>` per problem and exits 1 when any exists, in any mode. `check` runs
the same lint: each problem is a `plan` fail finding (blocking only in enforce mode), and an
approval line that is new or changed against the merge base, so one committed on the branch
counts too, is a `plan-approval` warning that quotes it. With `--all` or no base branch the line
is compared with `HEAD`. A plan renamed on the branch has no file under its new name at the merge
base, so each of its approval lines warns as added. A plan needs a `## Complexity budget` table with the columns
`item | budget | planned | over by | reason` and a row each for new modules or packages (at most
`[plans] new_modules`, default 6, whatever the plan's own budget column says),
new external services or daemons, new protocols or wire formats, new abstraction layers or wrappers
around a framework (0 each), and new lines, a `## Library search` that
links an existing report or says `not needed: <reason>`, no `[NEEDS CLARIFICATION]` marker, a
valid table whenever it has a `## Units` section, and `Surprises`, `Decision log` and `Outcomes`
sections whenever it has `## Progress`. The lint code is in `scripts/lib/agent_practice_sprawl/plans/lint.py`.

A Units table starts with `id | title | modules | depends_on | skeleton | check`. The agent-ops
format may add any of `tier | mode | irreversibility | config_writes` after those, in any order and
each at most once, as agent-ops `plan_source` accepts them. Every row must match the header's width.
The same checks apply to every format. List a skeleton row when the table contains several units
and use module names from `agent-practice-sprawl.toml`. A `config_writes` cell lists the exact
repo-relative paths of protected configuration the unit may change, separated by commas, or `-`
for none. `plan-lint` does not check those paths; `agent-ops units init` rejects globs, `..`,
`.` or `.git` parts and repeats.

A plan with a Units table may add a `## Module budgets` table with the columns
`module | cap | estimates | grant`, one row per module. `estimates` lists each unit's estimated
added lines in that module as `<unit>: <lines>`, separated by commas, or `-` for none. Caps
and estimates are plain whole numbers, without thousands separators. Every
named unit must be in the Units table and list the module in its `modules` cell. The module's
measured lines, its attached tests included as `check` counts them, plus the sum of the
estimates must not exceed `cap`. A `cap` above the module's `budget_lines` in
`agent-practice-sprawl.toml` needs the id of the brief that granted it,
`b-YYYYMMDD-HHMM-xxxx`, in the `grant` cell. `plan-lint` checks only the id's form, not the brief.
The table needs `agent-practice-sprawl.toml` and a Units table.

`plan-lint` also checks each unit's test impact, reading Python imports with `ast`. A test file
that imports a module the unit changes must belong to a test module the unit lists, or the
unit's `check` cell must name the file's path as a word of its own, optionally with a
`::<test>` suffix; a whole-suite command such as `just ci` does not count. One problem names each unit and test module with the files. A `tests.*` module a
unit lists that is already at its `budget_lines` needs a `## Module budgets` row. The code is
`plans/modules.py` and `plans/impact.py`. In sidecar mode both checks measure the app checkout,
not the state checkout that holds the plans. They need git to list the files; when it cannot,
a `## Module budgets` table fails and test impact is skipped.

Count only modules or packages the plan creates in code. Regrouping existing files into new
`[[module]]` entries in `agent-practice-sprawl.toml`, such as splitting an oversized module, is
not a new module for the plan budget, because no new code or responsibility appears.

Count new protocols or wire formats that independently maintained consumers rely on, such as a
JSON export another tool reads. A versioned report or overrides file stays outside this row when
the same tool owns the format and all its consumers. Capture that work in the plan's scope and
applicable estimates. `plan-lint` checks the declared count against the fixed zero limit and
requires a reason of at least five words and a dated approval for an overage. The planner classifies
the formats. Use `Owner approved over-budget items: <YYYY-MM-DD>: "<quote>"` for an owner
decision or `Overseer approved over-budget items: <id>: <YYYY-MM-DD>: "<quote>"` for a
matching delegated decision.

### Terminal plans can skip test impact and module budgets

For a selected plan, `plan-lint` and `check` skip test impact and module-budget
checks only when the working-tree plan has a terminal status. Its `Units` and
`Module budgets` sections must match the same path at the comparison commit.

The comparison uses the merge base with the configured or discovered base
branch. It uses `HEAD` for `plan-lint --all` or when no merge base is found and
plan selection stays within its time budget. In sidecar mode, the comparison
uses the state checkout that holds the plans.

The plan must start with front matter delimited by exact `---` lines. The
linter accepts blank lines, comments, and unique unindented keys with simple,
unquoted values. Each key and value need a colon followed by at least one
space. Use `status: implemented`, `status: superseded`, `status: retired`, or
`status: abandoned` in lowercase.

Missing or unsupported front matter prevents the skip. This includes duplicate
keys, nested or quoted values, a missing closing delimiter, and a second
delimiter immediately after the closing one with only blank lines in between.

Outside fenced code blocks, the comparison finds level-two headings that begin
with `Units` or `Module budgets`, ignoring case. It compares each section's
exact source from the heading through the line before the next level-two
heading, or the end of the file. Whitespace and line endings count.

A section may be absent on both sides. Adding, removing, or changing a section
prevents the skip. Duplicate matching headings or an unclosed code fence
anywhere in either version also prevent it.

The comparison needs a nonempty UTF-8 file at the same path in Git. A new or
renamed path without that file, a failed or timed-out read, or invalid UTF-8 in
the comparison file leaves the normal checks in place. An unreadable
working-tree plan fails lint.

When the skip applies, `plan-lint` prints a `warning:` line for the plan. It
names the plan's status and says test impact and module budgets were skipped
because the sections match the comparison commit. The warning does not change
the exit status. `check` records it as a `plan` warning.

Complexity budget, library search, clarification markers, Units table
validation, and Progress checks still run. New or changed approval lines still
warn.

### Approval authority comes from the calling session

Use the human owner in an independent session. In a managed session, the workflow may supply
an authorized overseer. An owning division lead needs verified delegation for the specific
decision and a verified expert opinion. Record references to the delegation, opinion and
approval in the plan or change record. Route the decision to the owner if any of that
evidence is missing. Spending, production releases, destructive actions and external
communications still require separate owner approval.

Set `AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT` in the environment of `plan-lint`, `accept` or `check`,
including when the Stop hook launches the check. Pass one grant per line. Each grant names
the exact scope and the overseer ID: `plan-budget:<plan-path>=<id>`, `redesign:<module>=<id>`,
`limit-weakening:<digest|key>=<id>`, or `batch-accept:<section>=<id>`.

```sh
export AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT='plan-budget:docs/plans/example.md=example-division
redesign:parser=example-division
limit-weakening:a1b2c3d4e5f6=example-division'
agent-practice-sprawl check --no-update
```

Supply this context only to invocations for the authorized repository. Leave it unset for
an independent check. Sprawl checks the approval record against the supplied ID and scope.
The calling workflow verifies authority, expert input and the decision itself before supplying a
grant. Sprawl does not discover leadership
from the checkout, Git history or repository metadata. Keep supplying the applicable grants
when later managed checks need those records. An owner approval continues to count in
either session.

For charter changes, module budget increases, ceiling sign-offs, baseline accepts and other
Sprawl overrides, follow the same approval workflow and record the decision with the change.
Sprawl still applies the existing reason, date, expiry, history and baseline checks.

## Decision records are linted when `docs/adr/` exists

`agent-practice-sprawl adr-lint` checks every `docs/adr/*.md` whose name starts with a digit; `check` runs
the same lint whenever the folder exists, and each problem is an `adr` fail finding. Names that
start with a letter, such as `README.md` or `template.md`, are skipped; other digit-led names must
read `NNNN-kebab-title.md` (4 digits) and carry unique numbers. Two records made in parallel
worktrees with the same number fail after the merge, and the detail names the next free number.
Front matter between `---` lines needs `status: proposed | accepted | superseded | rejected` and
`date: YYYY-MM-DD`. A superseded record needs `superseded_by: NNNN` naming an existing record. A
rejected record that lists `paths:` (as `- item` lines or `[a, b]`) must have them all within one
`[[rejected]]` entry in `agent-practice-sprawl.toml` (a subset of that entry's globs), or name the entry with
`rejected: <name>`, in which case the paths must be a subset of that entry's. Front matter is read
with a small standard-library parser: a leading BOM and trailing ` # comments` are ignored, unknown
keys are ignored, and a repeated key fails. The code is `scripts/lib/agent_practice_sprawl/decisions/lint.py` and `front_matter.py`.
