---
kind: plan
status: active
created: 2026-12-15
last_verified: 2026-12-15
---

# Redesign approvals for charter-declared imports

## Agent Index

- **Kind:** plan
- **Status:** active
- **Read when:** checking the redesign approvals for charter-declared imports.
- **Search terms:** charter-declared imports, redesign-due, b-20261215-2341-1aaf, b-20261215-2343-980a

## Goal

Record the redesign approvals used to adopt charter-declared public imports in Sprawl.

## Architecture

The [charter import rules](../configuration.md#a-charter-can-say-what-a-module-may-import)
define which crossings qualify. This plan records the approvals for the affected
implementation and test modules.

## Tech Stack

Sprawl reads module charters and line budgets from TOML and records approval lines in Markdown.

## Global Constraints

Use each grant for the module it names. Keep the existing approval lines and their dates
for audit.

## Decision log

- Delegation: `b-20261213-1704-8cf7`.
- Guardrails approvals: `b-20261215-2341-1aaf`, reviewed in `b-20261215-2338-f91a`.
- Checks and edgecheck approvals: `b-20261215-2343-980a`, reviewed in `b-20261215-2344-9103`.

Overseer approved redesign of agent_practice_sprawl.guardrails: agent-practice: 2026-12-15: "redesign:agent_practice_sprawl.guardrails"

Overseer approved redesign of tests.guardrails: agent-practice: 2026-12-15: "redesign:tests.guardrails"

Overseer approved redesign of agent_practice_sprawl.checks: agent-practice: 2026-12-15: "redesign:agent_practice_sprawl.checks"

Overseer approved redesign of tests.edgecheck: agent-practice: 2026-12-15: "redesign:tests.edgecheck"

## Complexity budget

| Item | Budget | Planned | Over by | Reason |
| --- | --- | --- | --- | --- |
| New modules or packages | 0 | 0 | 0 | |
| New external services or daemons | 0 | 0 | 0 | |
| New protocols or wire formats | 0 | 0 | 0 | |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | |
| New lines | 0 | 0 | 0 | |

## Library search

not needed: this change records existing grants and adjusts module budgets.
