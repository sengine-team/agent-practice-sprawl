---
kind: research
status: active
created: 2026-12-20
last_verified: 2026-12-20
---

# Library search for module-scoped pytest selection

Neither `pytest-testmon` nor `pytest-picked` can select tests from `agent-practice-sprawl.toml` module paths, one-hop `consumers`, and the three full-suite fallbacks. B1-U2 builds that selector in `agent_practice_sprawl.testselect`.

## Agent Index

- **Kind:** research
- **Status:** active
- **Read when:** deciding whether module-scoped test selection should depend on pytest-testmon or pytest-picked.
- **Search terms:** pytest-testmon, pytest-picked, library search, test-select, B1-U2

## Goal

Decide whether an existing library can map `git diff --name-only <base>` paths through module `paths` and one-hop `consumers` to `tests` globs, and fall back to the full suite for an unmapped path, a module without `tests`, or a changed `agent-practice-sprawl.toml`.

## Method

On 2026-12-20, from this checkout, `scripts/agent-practice-sprawl library-search` queried PyPI (search.ecosyste.ms), npm, and crates.io. The terms sent were `pytest testmon`, then `pytest picked`, then `picked tests`. Each run used `--roots /mnt/data/offload` so the repo-name check had real git checkouts, and `--root` set to this checkout. Ship mode was `private` because this repo has no `[licenses]` table.

`pytest-picked` did not appear in those three result tables. A direct `https://pypi.org/pypi/pytest-picked/json` lookup on the same day confirmed the package exists. That lookup sent only the package name. The architecture plan `docs/plans/module-scoped-test-selection.md` is not in this offload checkout, so the verdict is recorded here and linked from `docs/plans/2026-12-20-scorecard-shscan-test-selection.md`.

## Evidence

`pytest testmon` returned `pytest-testmon` (MIT, verdict allow, last release 2026-12-08, Scorecard 2.5). PyPI summary: "selects tests affected by changed files and methods". The same search also returned unrelated npm and crates packages (`@seleniumhq/code-export-python-pytest`, `jest-pytest`, `@mergifyio/ci-core`, `cargo-affected`).

`pytest picked` did not return `pytest-picked`. Its top rows were `@mergifyio/ci-core`, `@picked/client`, `@picked/vite-plugin-picked`, `@picked/shopify`, and `@neralabs/rerail-pack-pytest`. `picked tests` did not return it either. The direct PyPI record for `pytest-picked` is MIT, with the summary "Run the tests related to the changed files".

Both tools choose tests from changed files and, for testmon, from executed methods. Neither reads module charters, stops at one hop of `consumers`, nor falls back to the full suite for an unmapped path, a module with no `tests` glob, or an edit to `agent-practice-sprawl.toml`.

## Conclusions

Do not depend on `pytest-testmon` or `pytest-picked`. The standard library has no charter-aware selector. Build `agent_practice_sprawl.testselect` and the `test-select` subcommand.

## Next steps

Implement B1-U2 against the charters already added by B1-U1. Keep `just ci` as the merge gate. Test selection never replaces that gate.

## What this does NOT establish

This search does not measure how fast either plugin is, and it does not review their coverage databases. It does not say those plugins are wrong for a repo that wants coverage-based or import-based selection. It only says they do not implement this plan's charter rules.
