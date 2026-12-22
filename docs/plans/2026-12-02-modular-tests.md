---
kind: plan
status: retired
created: 2026-12-02
last_verified: 2026-12-18
---

# Modular tests: size warnings and init test modules

Large test files and large modules now warn, and `init` seeds one test module per source module. This plan fixes who owns each part, what it costs and how it is checked.

> Retired 2026-12-18: implemented. Current truth: [architecture](../architecture.md) (module table), [checks](../checks.md) (`large-file`, `large-module`) and [ADR 0001](../adr/0001-size-warnings-and-test-modules.md). Code: `lines.py` (`large_modules`), `compare.py`, `testmodules.py`. Tests: `tests/test_size_warnings.py`, `tests/test_test_modules.py`. Remaining work: none.

## Agent Index

- **Kind:** plan
- **Status:** retired
- **Read when:** changing `large-file`, `large-module`, `[growth] test_warn_lines`, `[growth] module_warn_lines` or the `tests.<module>` modules that init writes.
- **Search terms:** large-module, test_warn_lines, module_warn_lines, tests.<module>, init test modules, modular tests

## Goal

The owner asked that test files over 2000 lines be flagged, and that tests be split into modules like code so agents can manage them. Three parts follow.

1. `large-file` also warns on a test file above `[growth] test_warn_lines` (default 2000).
2. A new `large-module` warning fires for any module above `[growth] module_warn_lines` (default 2000), counting source lines and test lines separately.
3. `init` writes one `tests.<module>` module per source module, claiming the test files that exercise it. Test files it cannot match stay in the catch-all `tests` module.

## Architecture

| Part | Owner | Why |
| --- | --- | --- |
| Two config keys, `Config` fields | `agent_practice_sprawl.core` (`config.py`) | It owns config parsing. |
| `large_modules` size rule, `is_test_module` name rule | `agent_practice_sprawl.core` (`lines.py`) | It owns line counting and which module a file belongs to. |
| `Measurement.large_test_files` | `agent_practice_sprawl.core` (`records.py`) | It owns the record that `check` passes around. |
| Measuring large test files | `agent_practice_sprawl.checks` (`measure.py`) | It measures every source. |
| `large-file` and `large-module` findings | `agent_practice_sprawl.checks` (`compare.py`) | It turns a measurement into findings. |
| Matching test files to modules | `agent_practice_sprawl.command` (new `testmodules.py`) | It owns the init proposal. |
| Writing the `tests.<module>` tables | `agent_practice_sprawl.command` (`scaffold.py`) | It writes the config text. |

No new import edge crosses a module boundary. `checks` and `command` already import `core`, and both are declared consumers of it.

## Tech Stack

Python 3.12 standard library only, run through `uv`, with ruff, basedpyright and pytest.

## Global Constraints

Existing configs keep working unchanged. No new import edge crosses a module boundary without a declared consumer. Every module stays at or under 2000 lines.

## Complexity budget

| item | budget | planned | over by | reason |
| --- | --- | --- | --- | --- |
| new modules or packages | 3 | 0 | 0 | One new file, `testmodules.py`, joins the existing command module. |
| new external services or daemons | 0 | 0 | 0 | None. |
| new protocols or wire formats | 0 | 0 | 0 | Only new JSON keys in `measure --format json`. |
| new abstraction layers or wrappers around a framework | 0 | 0 | 0 | None. |
| new lines | 450 | 420 | 0 | About 150 in source and 270 in tests, split across the owners above. |

## Library search

not needed: the work reads this repo's own config, line counts and file paths, and no library parses or matches them better than `files.matches`.

## Decisions

The main choices are recorded in [ADR 0001](../adr/0001-size-warnings-and-test-modules.md). In short: both thresholds are 2000, source and test lines are judged separately, and init seeds `tests.<module>`.

## Verification

- Unit tests first, then the code: `tests/test_size_warnings.py` and `tests/test_test_modules.py`.
- `scripts/agent-practice-sprawl check --root . --no-update` stays at 0 fail.
- `just ci` is the gate. Run `scripts/agent-practice-sprawl plan-lint` on this plan.
