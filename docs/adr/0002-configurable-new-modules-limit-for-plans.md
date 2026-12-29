---
kind: decision
status: accepted
date: 2026-12-02
last_verified: 2026-12-20
applies_to:
  - scripts/lib/agent_practice_sprawl/config/**
  - scripts/lib/agent_practice_sprawl/plans/budget.py
  - scripts/lib/agent_practice_sprawl/plans/lint.py
  - scripts/lib/agent_practice_sprawl/planfit/rows.py
enforced_by:
  - test:tests/plans/test_planlint.py
  - test:tests/planfit/test_new_modules.py
  - test:tests/config/test_config.py
---

# Let each repo set the plan budget's new-modules limit, default 6

## Context

A plan's complexity budget allowed at most 3 new modules or packages. The limit was hardcoded in `planbudget.py` and overrode whatever the plan wrote in the row's budget column. The owner judged it too small: "our 'only 3 modules' rule is probably too small". Agents work best with small, named modules, so a rule that pushes plans toward fewer, larger modules works against the size checks in [ADR 0001](0001-size-warnings-and-test-modules.md).

## Decision

- The default limit is 6.
- `[plans] new_modules` in `agent-practice-sprawl.toml` sets it per repo. It must be a whole number, 0 or more. `plan-lint` and the plan lint inside `check` both read it from the loaded config.
- The configured value still overrides the plan's own budget column, so a plan cannot raise its own limit.
- A row over the limit still needs a reason of at least five words and the owner's `Owner approved over-budget items` line.
- Regrouping existing files into `[[module]]` entries in the toml, such as a module split, is not a new module for this count. It adds no code and no responsibility.

## Alternatives rejected

- Trusting the plan's budget column. The plan's author could then set any limit, and the owner approval line would protect nothing.
- Removing the row's limit. New modules are still the main way plans add scope, so the owner should see a large count.
- Keeping 3 and raising it per plan with owner approval. Every ordinary split would need an approval, which trains people to approve without reading.

## Consequences

Existing plans that passed still pass: the limit only rose. A repo that wants the old rule sets `new_modules = 3`. Revisit the default if plans that add 4 to 6 modules turn out to hide real scope growth.
