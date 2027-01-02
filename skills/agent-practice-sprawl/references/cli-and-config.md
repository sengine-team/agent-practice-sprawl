# Agent Practice Sprawl — CLI, Config, Sidecars, and Hook Reference

On-demand reference for [SKILL.md](../SKILL.md).

## CLI commands

Every command takes `--root PATH` (default: current folder) and `--sidecar DIR` (override sidecar config/state directory). Use `check --all-warnings` to expand the text warning summary. `--verbose` also prints source runtimes. JSON output always includes every finding.

| Command | What it does |
| --- | --- |
| `agent-practice-sprawl init` | Writes `agent-practice-sprawl.toml` in observe mode with `dup_min_lines = 8` (the smallest copied block counted; the built-in default is 12 when the key is absent) and a first baseline, measured with the slow sources too. A slow source that fails or is skipped does not stop init; the first `check --full` seeds its section. Each module's budget is its current size plus 15%, including `unassigned`. Test files get their own shared `tests` module, which comes first; a module's `tests` key can claim its own tests later. Every other module gets a charter with `owns = ""` and the capabilities and consumers init detected. It prints a justfile recipe and a pre-commit hook to add, then the commands to commit `agent-practice-sprawl.toml` and `.agent-practice-sprawl/`. It refuses to overwrite an existing `agent-practice-sprawl.toml`. When a fast source that owns sections, or a smell producer, cannot run, init still writes the config and the baseline of every other source, names that source as not seeded, and exits 0. The first `check` that can run it seeds its sections. A slow source is unchanged: the first `check --full` seeds its section. `--paths GLOB...` measures only those folders: each glob is a folder, a glob of folders such as `plugins/*`, or ends in `/**`, such as `plugins/x/**`, and the written `source` and `tests` globs stay inside them. A glob another one covers is dropped; nested folders, such as `plugins/**` with `plugins/x/**`, are an error. Modules: one per first-level folder (under `--paths`, named `<folder>-<subfolder>`, such as `x-hooks`), plus one each for a Python package, its subpackages (`pkg.sub`) and `hooks/` folders inside it, when they hold 3 or more source files. Smaller ones stay in the module around them, and a folder left with fewer than 3 files of its own goes to its largest inner module. Module order matters: a file counts in the first module whose paths match. `tests` comes first and overlaps the others on purpose; each other module takes `<folder>/**` and comes before the module around it, so a folder added later counts there, not in `unassigned`. |
| `agent-practice-sprawl check` | Measures the repo and compares it with the baseline without modifying `.agent-practice-sprawl/baseline.json` (read-only by default). Pass `--update` to tighten improved values and seed new sections/modules in place; `--no-update` is kept as a backwards-compatible no-op (passing both `--update` and `--no-update` is an error). `--format json` prints `{"findings": [...], "measurement": {...}}`. `--full` also runs the slow sources: co-change and the architecture history smells (`arch-history`) from git history, ESLint smells, public API breaks (`api-break`), and dead code and unused dependencies (`dead-code`). When the history is too short or shallow, an `INFO` line says co-change and the history smells were skipped and their baseline entries stay. When reading the history times out, `history` is a `tool-unavailable` warning and so are `cochange` and `arch-history`, with the reason `needs history`; their entries stay. `--verbose` also prints each source's runtime (text format; JSON always has `measurement.runtimes`). `--strict` exits 1, in any mode, when a fast source is unavailable or timed out, and prints `strict: sources unavailable: <name> (<reason>)` on stderr; use it in a gate such as `make test`, which would otherwise pass with a tool missing. Without it nothing changes, and the Stop hook never uses it. |
| `agent-practice-sprawl update` | Tightens and seeds `.agent-practice-sprawl/baseline.json` in place. It never raises a value. |
| `agent-practice-sprawl accept SECTION IDENTITY --reason '...'` | Raises one baseline entry to its current value and records the reason and date. |
| `agent-practice-sprawl plan-lint [--all]` | Lints plan files (`[plans] globs`, default `docs/**/plans/*.md`) that differ from `HEAD`, are untracked, or were added or changed in commits on the branch since its merge base with the base branch (the same base `diff-size` uses); `--all` lints every plan. It says which base it used (`plan-lint: linted plans changed since <sha> (<base>)`, on stderr for `plan-lint`, an INFO line in `check`). A stale `origin/HEAD` lints old plans as branch changes, so set `[growth] base`. A plan renamed on the branch is linted under its new name; a deleted one is not. With no base branch found it lints only what differs from `HEAD` and says so; when git takes over 5 s in all it lints nothing, says to run `--all`, and `check` shows a `plan plan-lint` warning so the run never reads as a pass. `--all` looks up no base. `check` finds the merge base once for `diff-size` and plan-lint. Prints one `<plan>: <problem>` line per problem and exits 1 when any exists, in any mode. `check` runs the same lint. See [when terminal plans skip test impact and module budgets](https://github.com/sengine-team/agent-practice-sprawl/blob/master/docs/checks.md#terminal-plans-can-skip-test-impact-and-module-budgets). |
| `agent-practice-sprawl adr-lint` | Lints decision records in `docs/adr/` (`NNNN-kebab-title.md`, unique numbers, `status` and `date` front matter). Prints one `<record>: <problem>` line per problem and exits 1 when any exists, in any mode. `check` runs the same lint whenever `docs/adr/` exists. |
| `agent-practice-sprawl warm` | Downloads the tree-sitter grammars the architecture checks read into the local cache, so later checks work offline. Run it once after installing, with network access. A check that finds a grammar missing gives a `tool-unavailable` warning that names this command. |
| `agent-practice-sprawl library-search --terms '...' --out FILE` | Searches PyPI, npm and crates.io for a library before you build one and writes a candidate report. The only command that sends repo-derived text (the search terms) over the network; see "Licenses and library search" below. |
| `agent-practice-sprawl rules generate [--diff] [--charters FILE]` | Writes the native boundary rule files into `.agent-practice-sprawl/rules/` from the charters: `importlinter.ini`, `dependency-cruiser.cjs` and `deny/<crate>.toml`. `--diff` prints the change and writes nothing. `--charters` reads a proposed charter file instead of `agent-practice-sprawl.toml`. A module without `may_import` gets no rules. |
| `agent-practice-sprawl sh-scan [--json] [PATH...]` | Lists what each shell script sources, the functions it defines with their byte ranges, and the commands it calls, read from `shfmt --to-json` (`-ln posix` for an `sh` or `dash` `#!` line). A `source` or `.` with a literal path, or with a `# shellcheck source=` directive above it, resolves from the repo root; any other prints `<path>:<line>: warning: unresolved source <text>`. A script shfmt cannot parse prints a warning. With no paths it scans every listed `.sh` or `.bash` file and every file with no suffix and a shell `#!` line. A missing `shfmt` prints `tool-unavailable` and exits 2. |
| `agent-practice-sprawl measure --json` | Prints the raw measurement. It reads no baseline, so `module-cluster` and `module-surface` show the measured values, not the held values `check` compares. |
| `agent-practice-sprawl status [--format json]` | Prints the resolved `app_root`, `state_root`, sidecar resolution source, config mode, and baseline summary without writing files. |
| `agent-practice-sprawl split-check [--format json]` | Verifies net-negative or budget-preserving `[[module]]` splits against `HEAD` and reports verified split totals versus blocked raises, path drops, hidden unassigned growth, or limit weakenings. |

## Sidecars for unowned repositories

Keep `agent-practice-sprawl.toml`, `.agent-practice-sprawl/`, plans, ADRs, and `.claude/agent-practice-sprawl-gate.local` inside a companion sidecar directory while scanning source files in `app_root`. Sprawl resolves `(app_root, state_root)` with the unified 4-tier contract:

1. Explicit `--sidecar <dir>` flag or `AGENT_PRACTICE_SIDECAR` environment variable.
2. Local-only pointer file `<git-common-dir>/info/agent-practice-sidecar` inside the upstream repo (resolved via `git rev-parse --git-common-dir`, so linked git worktrees inherit it and `git status` stays empty).
3. Sidecar-side `sidecar.toml` with `app_root = "<path>"` when invoked from inside the sidecar directory.
4. Optional fallback to `[sidecars.*]` in `~/.config/agent-ops/config.toml` if present.

Running `status`, `check`, or the Stop hook from either the upstream repo or the sidecar directory produces identical results and leaves `git -C <upstream> status --porcelain` empty.

## Tool timeouts and scratch storage

Use `[graph] timeout_seconds` to give grimp or dependency-cruiser more time per invocation (default 15 seconds). Use `[reuse] timeout_seconds` to give the reuse check a longer deadline. The Stop hook still caps the whole check at 30 seconds.

For temporary Git objects, Sprawl tries a writable `TMPDIR` other than `/tmp`, then the `path` and `fallback_paths` under `[disk_scratch]` in `${XDG_CONFIG_HOME:-~/.config}/agent-practice/host.toml`, then Python's system temporary directory. The Stop hook gives its check a private `TMPDIR` and removes it after a timeout.

## Module charters, test assignment, and graph roots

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

- `tests` and `unassigned` take no charter.
- `tests = ["<glob>", ...]` on a `[[module]]` assigns matching `[growth] tests` files to that module's `budget_lines` (first matching module wins; unclaimed test files go to the shared `tests` module when present, never to `unassigned` or two modules). Tests stay out of complexity, architecture, imports, surface, and consumer checks, and are still scanned for test smells.
- `[growth] base = "<branch>"` names the branch `diff-size` and `plan-lint` measure from (default: `origin/HEAD`, then `master`, then `main`).
- `[growth] generated = [...]` and `[growth] vendor = [...]` exclude files from scope signals, line counts, large-file checks, and smells. `init` proposes `generated` folders, `*_pb2.py`, `*_pb2_grpc.py`, `dist/`, `build/`, `docs/**/templates/**`, design mock-up folders under `docs/`, and `node_modules/`, `vendor/`, `third_party/`. Files under top-level `docs/` are not source unless a `source` glob starts with `docs/`.
- The import graph finds Python packages anywhere under `source` globs (a folder with `__init__.py` whose parent has none; that parent is its import root). `[graph] python_roots = ["<folder>", ...]` adds extra import roots. Duplicate package names across roots, stdlib-shadowing names (`types`, `json`), and empty `python_roots` entries emit `INFO` lines and are excluded.
- List intentionally loose Python files (such as hook scripts) in `[graph] loose = ["<glob>", ...]` to clear un-acceptable `graph-coverage` warnings.
- Charter import rules (`may_import`, `public`, `external`, `layer`, `exceptions`): see "A charter can say what a module may import" in `docs/configuration.md`. Leaving a key unset leaves that rule open; an empty list closes it. Note that charter `exceptions` (for `boundary` crossings) and top-level `[[exception]]` entries (for import `edges`) are separate mechanisms. A resolved crossing is exempt from import ratchets when explicit `may_import`, `consumers`, `public`, and `layer` entries allow it; charter edits adding exemptions require a `limit-weakening` grant for `charter-import`.

## Smell promotion and sources

Every smell starts as `warn`. The catalogue's `suggested = "fail"` marks ones meant to block later (swallowed exceptions, placeholders, tests without assertions, and the six function smells). Promote or configure via either table (covers both `smell-<id>` and `smell-<id>-full`):

```toml
[smells.placeholder]
severity = "fail"          # or "warn", or "off" to stop measuring it
[smells.too-many-parameters]
threshold = 6              # function smells only
[sections.smell-swallowed-exception]
severity = "fail"
```

If both tables set a severity for one smell, they must agree or config fails. Unknown smell ids and `[sections.smell-<id>-full]` are config errors. An `off` smell has no section and keeps its baseline entries.

Four sources feed smells: `smells-python` (ruff, pydoclint, complexipy), `smells-astgrep`, `smells-functions` (lizard), and with `--full`, `smells-ts` (ESLint). A smell is judged only when every fast source that feeds it ran. Unparseable Python files emit an `INFO` line and keep baseline entries if every Python tool feeding that smell skipped them. Generated and vendored files have no smells; test files skip `in_tests = false` smells (comment/naming/placeholder) and exclusively get test smells.

## Licenses and library search

Enable license checks with a `[licenses]` table in `agent-practice-sprawl.toml` (`ship = "private" | "permissive" | "proprietary"`, default `private`). Runs in `check --full` and reads installed `.venv` and `node_modules` (run `uv sync` or `npm ci` first, otherwise reports `tool-unavailable`). Python checks read `pyproject.toml` `[project]` dependencies only; npm checks read repo-root `package.json` and `node_modules` only.

Override a failing `license` finding only after inspecting the upstream license yourself:

```toml
[licenses.overrides."python:some-package"]
license = "MIT"
reason = "upstream LICENSE file says MIT"
```

Keys are `python:<name>`, `npm:<name>`, or `rust:<name>` (Python/Rust lowercased with `-`/`_`/`.` runs collapsed to `-`). `license` must be an SPDX id known to `rules/licenses.toml`, and `reason` must be at least 5 words. Installed-but-not-shipped transitive dependencies without declared licenses warn unless `[licenses] bundles = true`.

Before writing a module over ~150 lines or anything that parses, talks to another process, authenticates, retries, or handles files/time:

```bash
agent-practice-sprawl library-search --terms "retry backoff" --need "<one sentence>" --out <report.md> --roots <repo folders>
```

- `--terms`: 1 to 5 generic words (the only repo-derived text sent over the network; never include a repo, product, or person name).
- `--ecosystems`: defaults to `pypi,npm,crates`; add GitHub with `pypi,npm,crates,github`.
- `--roots`: lists repo folders so terms naming a repo are refused (falls back to `$XDG_CONFIG_HOME/agent-practice-sprawl/portfolio.toml`; missing both exits 2).
- `uvx` and `npx` may download pinned tools on first use (`pip-licenses`, `license-checker-rseidelsohn`, ScanCode, ast-grep, jscpd).
- Fill in the report's verdict section and link it from the plan's `## Library search`. When a license rules out copying/vendoring, use the `clean-room` skill. Weekly `agent-practice-sprawl portfolio` reports also propose `copied-library-file` and `vulnerability` (osv.dev).

## `[[perf]]` CLI and config schema

`agent-practice-sprawl perf [--name NAME] [--no-update]` runs each `[[perf]]` budget, seeds new ones, fails on a rise above baseline plus `tolerance_pct`, and writes drops back. `check` and the Stop hook never run it.

- `instructions`: runs `command` under valgrind and reads callgrind's `summary:` line (default `tolerance_pct = 2`).
- `count`: `command`'s last stdout line is a JSON object mapping names to integers; identities are `<name>.<key>` (tolerance `0%`).
- `bytes`: total size of `paths` globs (symlinks skipped, each file counted once; tolerance `0%`).
- `wall`: hyperfine mean in microseconds; rises only warn; `runs` and `warmup` configure run counts.

Schema fields: `name`, `kind`, `command` (list of strings, for `instructions`/`count`/`wall`) or `paths` (list of globs, for `bytes`), `reason`, plus optional `tolerance_pct`, `runs`, `warmup`.

A missing valgrind/hyperfine, nonzero exit, or unparseable output is reported per budget as unavailable and makes `perf` exit 1 (never a pass). Raise a baseline after overseer approval with `agent-practice-sprawl accept perf <identity> --reason '...'`, which reruns that budget. For script authoring patterns and justfile wiring, use the `performance-budgets` skill (`agent-practice-perf`).

## Stop hook, `just` recipe, and `agent-verify` wiring

Opt in to the Stop hook with an untracked local marker:

```bash
mkdir -p .claude && touch .claude/agent-practice-sprawl-gate.local
echo .claude/agent-practice-sprawl-gate.local >> .git/info/exclude
```

On tree changes, the hook runs the repo's `agent-practice-sprawl` just recipe or the bundled check (30-second total cap), measuring diff from its last passing snapshot. Observe mode shows a summary and up to 10 warnings each for `config-change` and `plan-approval`. Enforce mode blocks once per tree state with failures, `plan-approval` warnings, and a warning count; a second stop on the same tree proceeds and logs failures as unresolved. Reports: `~/.local/state/agent-practice-sprawl/<repo>-<hash>/reports.jsonl`.

Recommended `just` recipe (forwards args so the hook can request JSON):

```just
agent-practice-sprawl *ARGS:
    agent-practice-sprawl check {{ARGS}}
```

For `agent-verify.toml`, `check` is read-only by default (never rewrites `.agent-practice-sprawl/baseline.json` unless `--update` is passed; `--no-update` remains a compatibility no-op):

```just
agent-practice-sprawl-verify:
    agent-practice-sprawl check
```

```toml
[inner]
python = "agent-practice-sprawl-verify"
```

Set remaining `[inner]` keys per the `authoring-agent-verify-profile` skill.

## Legacy repository migration

Repos initialized by earlier releases have `sprawl.toml`, `growth.toml`, or `agentic-sprawl.toml` and `.sprawl/`, `.growth/`, or `.agentic-sprawl/`. Commands exit 2 until renamed, and `init` refuses to overwrite. Do **not** run `init` to bypass it. Rename both with `git mv` into `agent-practice-sprawl.toml` and `.agent-practice-sprawl/` as a pure content-unchanged commit so `check` preserves baseline history, following `docs/cut-over.md` (linked from [README](../../../README.md#upgrade-an-existing-installation)).
