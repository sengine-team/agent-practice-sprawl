---
kind: process
status: active
last_verified: 2026-12-12
---

# Verify Sprawl workflows

Follow the [verification skill](../../.agents/skills/verify-app/SKILL.md) to run these checks in order on disposable data.

| Feature | What to verify | Actors | Surfaces |
| --- | --- | --- | --- |
| [Repository checks](repository-check.md) | Initialize a repository and identify a regression. | human, llm | cli |
| [Import exceptions](import-exceptions.md) | Accept a dated exception and tighten the baseline after removing it. | human, llm | cli |
| [Anti-auto-growth guardrails](anti-auto-growth.md) | Block unapproved weakening, verify net-negative module splits, enforce caps and expiry dates, warn before an expiry or a hard ceiling, and verify un-overridable hard ceilings. | human, llm | cli |
| [Sidecar parity](sidecar.md) | Resolve a companion sidecar across all 4 tiers, inherit it in linked git worktrees, match upstream vs sidecar check output, and keep upstream `git status` empty. | human, llm | cli, hook |
| [Stop reports](stop-report.md) | Read the host response and the stored finding. | llm | hook |
| [Unified installer](unified-install.md) | Preview CLI, staged plugin, and host-selection plans with `./install.sh --dry-run`. | human, llm | cli |

## Coverage

Partial. The live checks cover the fourteen sub-features across the six feature docs above. The [usage guide](../usage.md) also covers measurement, plan and ADR linting, grammar downloads, performance budgets, portfolio scans, library searches, shell scans, document inventory and rule generation. Exception proposals, plugin skills, the generated-file guard and live host installation are outside this proof.

Real deployment, publishing and destructive operations are Unrun (destructive/external side-effect).
