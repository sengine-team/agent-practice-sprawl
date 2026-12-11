---
kind: process
status: active
last_verified: 2026-12-11
---

# Verify Sprawl workflows

Follow the [verification skill](../../.agents/skills/verify-app/SKILL.md) to run these checks in order on disposable data.

| Feature | What to verify | Actors | Surfaces |
| --- | --- | --- | --- |
| [Repository checks](repository-check.md) | Initialize a repository and identify a regression. | human, llm | cli |
| [Import exceptions](import-exceptions.md) | Accept a dated exception and tighten the baseline after removing it. | human, llm | cli |
| [Stop reports](stop-report.md) | Read the host response and the stored finding. | llm | hook |

## Coverage

Partial. The live checks cover the five operations above. The [usage guide](../usage.md) also covers measurement, plan and ADR linting, grammar downloads, performance budgets, portfolio scans, library searches, shell scans, document inventory and rule generation. Exception proposals, additional check modes, plugin skills, the generated-file guard and other host integrations are outside this proof.

Real deployment, publishing and destructive operations are Unrun (destructive/external side-effect).
