---
kind: feature
status: active
last_verified: 2026-12-12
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
expires = 2027-03-11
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

Omitting the identity from `accept exceptions` works only for a single new exception unless `--allow-batch <N>` confirms the exact reviewed count; batches above `[guardrails] max_batch_accept` also require a `batch-accept:exceptions=<approver>` grant. Always give a reason of at least five words and a valid `expires` date (`YYYY-MM-DD`) within `[guardrails] max_expiry_days` (default and hard limit 90 days; raising above 90 requires explicit weakening-digest approval). In enforce mode, an uncommitted exception addition or baseline accept also triggers `limit-weakening` until explicitly approved. An accepted exception can still draw a stale-import warning.
