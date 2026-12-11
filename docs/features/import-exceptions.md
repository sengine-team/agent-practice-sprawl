---
kind: feature
status: active
last_verified: 2026-12-11
actors: [human, llm]
surfaces: [cli]
---

# Accept an import exception and tighten the baseline

## Sub-features

- `feat.accept-exception` (human, llm / cli) records a reviewed exception with its reason.
- `feat.tighten-baseline` (human, llm / cli) removes the allowance after the exception goes away.

## How to get to it

Continue in the [initialized scratch repository](repository-check.md). Add this example entry once. Its edge is synthetic so the fixture can exercise acceptance without a dependency scanner.

```bash
cat >> agent-practice-sprawl.toml <<'TOML'

[[exception]]
edge = "client -> core : core/value.py"
reason = "Keep the old client working during migration"
since = 2026-12-11
TOML
```

## Driving it

1. Run the regression check and [Stop report](stop-report.md) first. Accept the exception, save the baseline and check again.

```bash
base=.agent-practice-sprawl/baseline.json
"$cli" accept exceptions --reason 'Reviewed the client migration dependency today' > "$proof/accept.log"
cp "$base" "$proof/accepted.json"
"$cli" check --no-update > "$proof/accepted.log"
```

Expect exit 0 and an accepted value of 1 with the supplied reason. The check should no longer report the exception as a failure.

2. In the fixture, restore the committed configuration to remove only the sample entry. Update the baseline and inspect the exceptions section. The accepted key should disappear.

```bash
git restore -- agent-practice-sprawl.toml
"$cli" update > "$proof/update.log"
cp "$base" "$proof/updated.json"
```

## Gotchas

Omitting the identity from `accept exceptions` accepts every new exception under one reason. Review the whole set first and give a reason of at least five words. An accepted exception can still draw a stale-import warning.
