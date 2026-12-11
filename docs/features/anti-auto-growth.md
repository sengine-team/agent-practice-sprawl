---
kind: feature
status: active
last_verified: 2026-12-11
actors: [human, llm]
surfaces: [cli]
---

# Enforce anti-auto-growth guardrails and hard ceilings

## Sub-features

- `feat.no-weakening-gate` (human, llm / cli) blocks unapproved weakening of limits or baseline entries against `HEAD` in enforce mode, including downgrading `mode = "enforce"` to `"observe"`, until the exact weakening digest is approved.
- `feat.net-negative-split` (human, llm / cli) verifies deterministic net-negative or budget-preserving `[[module]]` splits (two or more cohesive split modules covering the same or narrower paths whose `budget_lines` sum is `<=` the prior module's `budget_lines`, with zero dropped files, zero hidden unassigned growth, no charter widening, and no other limit or `[hard_limits]` weakening) so `check` passes without `--approve-weakening` while `split-check` reports verified totals vs blocked raises.
- `feat.caps-and-expiry` (human, llm / cli) enforces `[guardrails]` caps on total `[[exception]]` entries and accepted regressions, refuses silent wildcard batch acceptance, and requires non-expired ISO `YYYY-MM-DD` `expires` dates.
- `feat.hard-limits` (human, llm / cli) enforces un-overridable `[hard_limits]` and `[hard_limits.languages.<lang>]` ceilings that `accept`, `[[exception]]` and `budget_lines` cannot bypass.

## How to get to it

Continue in the [initialized scratch repository](repository-check.md) after switching `[growth] mode` to `"enforce"` and committing `agent-practice-sprawl.toml` and `.agent-practice-sprawl/baseline.json`.

## Driving it

1. Raise a module's `budget_lines` in `agent-practice-sprawl.toml` without approval and run `check`. Expect exit 1 with `FAIL limit-weakening` and a 12-character hex digest.

```bash
sed -i '0,/budget_lines = [0-9]\+/s//budget_lines = 500/' agent-practice-sprawl.toml
"$cli" check --no-update > "$proof/weaken-blocked.log" && exit 1 || true
grep 'FAIL limit-weakening' "$proof/weaken-blocked.log"
digest=$(sed -n 's/.*digest \([0-9a-f]\{12\}\).*/\1/p' "$proof/weaken-blocked.log" | head -n1)
"$cli" check --no-update --approve-weakening "$digest" > "$proof/weaken-approved.log"
grep "WARN limit-weakening.*approved by cli, digest $digest" "$proof/weaken-approved.log"
git restore -- agent-practice-sprawl.toml
```

2. Add an `[[exception]]` without `expires` in enforce mode and run `check`. Expect exit 1 with `FAIL exception-expiry` and a migration error.

```bash
cat >> agent-practice-sprawl.toml <<'TOML'

[[exception]]
edge = "client -> core : core/value.py"
reason = "Temporary migration crossing awaiting cleanup"
since = 2026-12-11
TOML
"$cli" check --no-update > "$proof/missing-expiry.log" && exit 1 || true
grep 'FAIL exception-expiry.*migration required' "$proof/missing-expiry.log"
git restore -- agent-practice-sprawl.toml
```

3. Add a named Python module with a generous `budget_lines = 500` and a strict per-language hard limit under `[hard_limits.languages.python]`. Confirm `check` fails with `FAIL hard-limit module-lines:app` even though the module is well within `budget_lines`, and confirm `accept hard-limit` exits 2.

```bash
mkdir -p app
printf 'VALUE = 1\nEXTRA = 2\n' > app/example.py
cat >> agent-practice-sprawl.toml <<'TOML'

[[module]]
name = "app"
paths = ["app/**"]
budget_lines = 500
reason = "Generous budget that still cannot bypass hard limits"
owns = "Sample app module"

[hard_limits]
hard_max_cyclomatic = 30
hard_max_function_lines = 200
hard_max_module_lines = 2500
hard_max_exceptions = 10

[hard_limits.languages.python]
hard_max_module_lines = 1
TOML
git add app/example.py agent-practice-sprawl.toml
git commit -qm 'add app module with strict python hard limit'
"$cli" check --no-update > "$proof/hard-limit.log" && exit 1 || true
grep 'FAIL hard-limit module-lines:app' "$proof/hard-limit.log"
"$cli" accept hard-limit module-lines:app --reason 'attempting to bypass hard ceiling fails' 2> "$proof/hard-accept.err" && exit 1 || test $? -eq 2
grep 'un-overridable' "$proof/hard-accept.err"
```

4. Split a committed module into two cohesive modules with the same or narrower paths and a net-negative `budget_lines` total (`45 + 45 = 90 <= 100`). Confirm `check` and `split-check` exit 0 without `--approve-weakening`, and confirm a sneaky net-positive split (`60 + 50 = 110 > 100`) fails closed with exit 1.

```bash
mkdir -p mod/api mod/db
printf 'A = 1\n' > mod/api/a.py
printf 'B = 2\n' > mod/db/b.py
cat >> agent-practice-sprawl.toml <<'TOML'

[[module]]
name = "mod"
paths = ["mod/**"]
budget_lines = 100
reason = "Committed module ready for split verification"
owns = "Sample module to split"
TOML
git add mod/api/a.py mod/db/b.py agent-practice-sprawl.toml
git commit -qm 'add mod module for split proof'
python3 - <<'PY'
from pathlib import Path
p = Path("agent-practice-sprawl.toml")
old = '[[module]]\nname = "mod"\npaths = ["mod/**"]\nbudget_lines = 100\nreason = "Committed module ready for split verification"\nowns = "Sample module to split"\n'
new = (
    '[[module]]\nname = "mod.api"\npaths = ["mod/api/**"]\nbudget_lines = 45\nreason = "Split API slice"\nowns = "API slice"\n\n'
    '[[module]]\nname = "mod.db"\npaths = ["mod/db/**"]\nbudget_lines = 45\nreason = "Split DB slice"\nowns = "DB slice"\n'
)
assert old in p.read_text(encoding="utf-8")
p.write_text(p.read_text(encoding="utf-8").replace(old, new, 1), encoding="utf-8")
PY
"$cli" split-check > "$proof/split-ok.log"
grep 'VERIFIED split mod: mod.api (45) + mod.db (45) = 90 <= 100 (delta -10)' "$proof/split-ok.log"
"$cli" check --no-update > "$proof/split-check-ok.log"
grep 'INFO module-split mod -> mod.api, mod.db: verified net-negative split' "$proof/split-check-ok.log"
sed -i 's/budget_lines = 45/budget_lines = 60/' agent-practice-sprawl.toml
"$cli" split-check > "$proof/split-blocked.log" && exit 1 || true
grep 'BLOCKED module.mod.split' "$proof/split-blocked.log"
git restore -- agent-practice-sprawl.toml
```

## Gotchas

`--approve-weakening` requires the exact digest of the current weakening diff; any further edit invalidates it. Managed workflows supply `AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT='limit-weakening:<digest>=<approver>'` (or `batch-accept:<section>=<approver>` above `max_batch_accept`) scoped with `AGENT_PRACTICE_SPRAWL_APPROVAL_ROOT`. Observe mode keeps backward compatibility by warning on missing expiry dates and exiting 0.
