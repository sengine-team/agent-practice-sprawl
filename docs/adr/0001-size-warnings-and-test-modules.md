---
kind: decision
status: accepted
date: 2026-12-02
last_verified: 2026-12-20
applies_to:
  - scripts/lib/agent_practice_sprawl/commands/judge.py
  - scripts/lib/agent_practice_sprawl/config/**
  - scripts/lib/agent_practice_sprawl/init/scaffold.py
  - scripts/lib/agent_practice_sprawl/init/testing.py
enforced_by:
  - test:tests/checks/test_size_warnings.py
  - test:tests/test_test_modules.py
  - test:tests/config/test_config.py
---

# Warn on large test files and modules, and seed a test module per source module

## Context

Test files and test modules were never size-checked, so one catch-all `tests` module could grow without limit. Agents manage small, named modules far better than one large pile. The source was already split this way on 2026-12-01.

## Decision

- `[growth] test_warn_lines` (default 2000) makes `large-file` warn on a test file above it.
- `[growth] module_warn_lines` (default 2000) makes a new `large-module` warning fire for any module above it, except `unassigned`.
- A module's source lines and test lines are judged separately, each against the limit. A source module's attached tests do not hide its source size, and a large source module does not make small tests look large.
- `init` writes one `tests.<module>` per source module, with `paths = []` and `tests` globs, matched by a mirrored test folder or by file stem. Files it cannot match stay in the catch-all `tests` module. Each gets a budget of its size plus 15%, capped at `module_warn_lines` unless already over it.

## Alternatives rejected

- Summing source and test lines per module. A module with 1500 source lines and 1500 test lines would warn although neither is hard to follow.
- Putting a file-size limit on test files only through `warn_lines`. Test files are legitimately longer than source files, so they need their own limit.
- Failing instead of warning. The budget already fails on growth. This is a size signal, independent of budget.

## Consequences

Existing configs keep working: the keys have defaults, and a repo with only a `tests` module sees no change from init. Revisit the 2000 defaults if repos report that most warnings are noise.

The [plan](../plans/2026-12-02-modular-tests.md) lists the module owners and the budget.
