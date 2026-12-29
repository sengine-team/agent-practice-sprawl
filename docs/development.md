---
kind: reference
status: active
last_verified: 2026-12-09
---

# Develop and build Agent Practice Sprawl

The checkout command is `scripts/agent-practice-sprawl`. The installed command comes from the Python
package. Run the full gate before publishing changes.

```bash
just ci
```

`just ci` runs `just check`: Ruff lint and formatting checks, ShellCheck and shfmt checks, basedpyright, import-linter, pytest,
the plugin build and `install.sh` tests, the wheel smoke test, `agent-practice-docs check --strict`,
and `scripts/agent-practice-sprawl check --no-update --strict`. Run one recipe on its own with
`just <recipe>`; `just` lists them. `just sprawl` runs the self-check and forwards its arguments, and `just sprawl-audit` runs the read-only `audit` command. `just test` forwards its arguments to pytest, so
`just test -k "planlint and budget"` runs a focused selection, and with no arguments it runs
`tests -q`.

`just test-changed [BASE]` runs pytest only on the files that `test-select` picks for changes
since `BASE`, which defaults to `origin/master`. When `test-select` reports `full`, or the picked
globs match no pytest file, it runs the whole suite. When every changed file matches
`[growth] untested` and no module claims it, it runs `just docs` instead of pytest. It is not a
gate; `just ci` still runs everything. `just test-agreement BASE` runs the picked files and the full
suite, appends one row to `TEST_AGREEMENT_LOG` (default
`~/.local/state/agent-practice-sprawl/test-agreement.tsv`), and fails when the full suite fails or
the two results differ. A row compares results only when its mode is `selected`. A `full` fallback
row and a `none` row hold `-` for the selected result and agreement, and the printed summary counts
them apart. The nightly workflow `.github/workflows/nightly.yml` runs it against the last 24 hours
of commits and writes the row and the counts to the job summary. The [pilot plan](plans/2026-12-22-scorecard-and-charter-pilot.md) lists what
is still open.

Tests, the plugin checks and the wheel smoke run under `scripts/with-build-scratch`. When the
ignored `.env.just` sets `BUILD_SCRATCH_ROOT`, each run gets its own locked directory there as
`TMPDIR`. `just clean` removes this project's marked runs that no build holds locked; a run still
in use stays until a later cleanup. Pytest retains no `tmp_path` directories from finished tests.

## Code layout

[Architecture](architecture.md) has diagrams of how these parts fit together.

- `scripts/agent-practice-sprawl` is the command. `scripts/lib/agent_practice_sprawl/` holds all the logic, including
  `hook/` for the Stop hook. The package sits under `lib/` because `scripts/agent-practice-sprawl` is the
  command's own path.
- `names.py` defines the command, config, baseline folder and opt-in marker names.
- `hooks/common/stop_hook.py` is a thin entry that puts `scripts/lib/` on `sys.path` and calls
  `agent_practice_sprawl.hook.main()`.
- In `smells/`, `catalogue.py` reads the smell catalogue; `python.py`, `astgrep_rules.py`,
  `typescript.py` and `readers/functions.py` produce smell counts, and `combine.py` sums them into
  the smell sections.
- `scope/signals.py` and `readers/history.py` compute the scope signals, `scope/measurement.py` turns them into
  sections and `scope/findings.py` scores them into `refactor-due` and `no-charter`.
  `ratchet/seeding.py` seeds new sections and modules, and `findings.py` holds the shared ratchet.
- In `ratchet/`, `moves.py` finds the baseline's commit and the files moved since then: `renames.py` asks git
  for renames, untracked moves included, and `moved_edges.py` and `moved_consumers.py` carry
  import edges and consumers through a move or a module split. `checks/unparsed.py` keeps the baseline
  entries of files a Python smell tool could not parse.
- `checks/registry.py` lists every source. Each `checks/*_sources.py` file holds the functions a group of
  sources runs and, at its end, the `Source` rows that name them. `readers/tools.py` runs the
  outside tools for the full gates.
- Import a name from the file that defines it. The `__init__.py` of `audit/`, `checks/`,
  `diffsize/` and `ratchet/` re-export nothing, so importing one name loads only the files it needs.
- `checks/exceptions.py` counts the `[[exception]]` entries and prints proposed ones; `commands/judge.py`
  drops the `edges` findings they name and warns on stale ones.
- In `inspect/`, `architecture.py` lists definitions and fills the architecture sections; `version_pairs.py`
  finds v2 pairs and `shim_modules.py` finds shims, from the rules in `rules/architecture/`.
  `abstractions.py` finds one-implementation abstractions, `passthrough_files.py` pass-throughs and
  middle men, and `structure.py` shapes them into sections. `literals.py` finds path, port,
  socket, localhost-URL and env-var-name literals written in 2 or more source files
  (`arch-repeated-literal`, warn; `[architecture] literal_allowlist` exempts values), from
  `rules/architecture/literals.yml`.
- `inspect/apibreaks.py` and `deadcode/` run the two full gates `api-break` and `dead-code` (see their docstrings for each
  tool's condition and identity): `arch-api-break` (griffe against the merge-base with `[growth] base`, or
  without it `origin/HEAD`, else `master`/`main`, for each `[architecture] public_packages` entry;
  `cargo-semver-checks` for listed crates when installed), `arch-dead-code` (vulture 2.16 at
  confidence 80, knip 6.48.0 when `package.json` exists) and `arch-unused-dependency` (deptry
  0.25.1, knip, `cargo-machete` when installed). The first two fail when new and unused
  dependencies warn; counts ratchet; a tool that cannot run is unavailable. Absent `cargo-semver-checks` and `cargo-machete` are skipped quietly and keep their stored entries; a package new since the merge-base is skipped with a note. knip checks the root `package.json` only. Override a command with `AGENT_PRACTICE_SPRAWL_{GRIFFE,SEMVER_CHECKS,VULTURE,DEPTRY,KNIP,MACHETE}`.
- In `plans/`, `lint.py` finds changed plans and builds `plan` findings; `rules.py`,
  `budget.py` and `units.py` hold the rules, and `markdown.py` reads sections and tables.
- `decisions/lint.py` lints decision records under `docs/adr/` and builds `adr` findings; `decisions/front_matter.py` reads their front matter.
- `reuse/` holds the reuse checks: `reimplementation.py`, `internals.py` and `dependencies.py` for
  the reuse sections, `licenses.py`, `license_inventory.py`,
  `license_parsers.py`, `cargo_licenses.py`, `license_table.py` and `spdx.py` for the license
  check. `reuse/` makes no network calls.
  `reuse_config.py`, its own module, parses the `[reuse]` and `[licenses]` tables.
- `testselect/` holds module-scoped test selection: `select.py` maps changed paths to `tests` globs and one hop of `consumers`, and `command.py` prints the text or JSON report. `cli.py` runs `git diff --name-only` for `test-select`, because this package's charter has no `subprocess` capability.
- `library_search/` holds the `library-search` command: `library_search.py`, `search_command.py`,
  `search_terms.py`, `search_report.py`, `fetching.py` and `depsdev.py`. It is the only package whose
  charter allows the network, and it may import `reuse/` but never the other way round.
- `portfolio/deps/supply.py` and `portfolio/deps/osv.py` run the weekly copied-file and vulnerability
  checks.
- `shscan/scan.py` scans shell scripts for `agent-practice-sprawl sh-scan` and the boundary checks: `shscan/tree.py`
  reads shfmt's JSON tree into sources, functions and calls, and `shscan/command.py` prints a scan.
- `rules/` holds the ast-grep rules, the capability table and, under `rules/smells/`, the smell
  catalogue, the smell rules and `DECISIONS.md`.
- `tools/grimp_dump.py` runs under `uvx` to dump Python import edges, and
  `tools/symbols_dump.py` runs under `uv run` to list definitions with tree-sitter.
- `tests/` covers each source, the comparison, the CLI and the Stop hook. In
  `agent-practice-sprawl.toml`, each `tests.*` module claims the test files for one source
  module with `tests = [globs]`, and the fixtures have modules of their own. The shared `tests`
  module has a budget of 0, so a new test file needs a line in one of those `tests` lists.

## Release artifacts

`VERSION` records the release number. The wheel includes the CLI, rules, and measurement
helpers. Build agent plugin packages separately from the same checkout with
`scripts/build-plugin`. [Agent plugin installation](agent-plugin.md)

## Agent Index

- **Kind:** reference
- **Status:** active
- **Read when:** changing, testing or packaging Agent Practice Sprawl.
- **Search terms:** source layout, just ci, build-plugin, release, wheel, contributor guide
