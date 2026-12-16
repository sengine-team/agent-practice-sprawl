---
kind: feature
status: active
last_verified: 2026-12-16
actors: [llm]
surfaces: [hook]
---

# Read a Stop-hook report

## Sub-features

- `feat.stop-report` (llm / hook) reports findings when an opted-in agent session stops.

## How to get to it

Use the [scratch session](../../.agents/skills/verify-app/SKILL.md) after the regression check and before accepting the exception. The commands below send a Claude Stop event directly to the plugin entry point.

## Driving it

1. Create the local opt-in marker and exclude it from Git.

```bash
mkdir -p .claude
touch .claude/agent-practice-sprawl-gate.local
echo .claude/agent-practice-sprawl-gate.local >> .git/info/exclude
```

2. Send the fixture path and preserve both the host reply and the report.

```bash
jq -n --arg cwd "$PWD" '{cwd:$cwd}' |
  AGENT_PRACTICE_SPRAWL_HOOK_HOST=claude python3 -I "$checkout/hooks/common/stop_hook.py" > "$proof/hook.json"
cp "$XDG_STATE_HOME"/agent-practice-sprawl/*/reports.jsonl "$proof/reports.jsonl"
jq -e '.systemMessage' "$proof/hook.json"
jq -e 'select(.host == "claude" and .result == "findings") | .findings[] | select(.kind == "exceptions" and .identity == "client -> core : core/value.py")' "$proof/reports.jsonl"
```

## Gotchas

Observe mode reports the finding without blocking the turn. The hook refuses a tracked marker. Repeating the event on the same tree can produce no new report.

The hook removes its private check directory on timeout. The timeout still appears in the
report. For a large fixture, set `TMPDIR` before sending the event to choose a writable parent
with enough room. See [hook scratch storage](../agent-plugin.md#how-the-hook-checks-a-repository).
