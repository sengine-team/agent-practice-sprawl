---
name: verify-app
description: Verify Sprawl initialization, regression reporting, import exceptions, anti-auto-growth guardrails, hard ceilings, the expiring radar, the Stop hook and unified install.sh dry-run plans in a disposable Git repository.
---

# Verify Agent Practice Sprawl

## Doctor

Start in the checkout root in Bash. Use Python 3.13 or newer and a writable scratch directory. Check the docs CLI can scaffold feature pages when maintaining the map.

```bash
command -v git python3 jq
scripts/agent-practice-sprawl --version
agent-practice-docs new feature probe --dry-run
```

## Launch

Run the checkout CLI directly. Keep this shell open through cleanup. Set TMPDIR to the build scratch volume first if the system temporary directory lacks space.

```bash
checkout=$PWD
cli=$checkout/scripts/agent-practice-sprawl
proof=$(mktemp -d "${TMPDIR:-/tmp}/sprawl-proof.XXXXXXXX")
export XDG_STATE_HOME="$proof/state"
git init -q "$proof/repo"
cd "$proof/repo"
git config user.name Fixture
git config user.email fixture@example.invalid
git config commit.gpgsign false
git config core.hooksPath /dev/null
printf '# Fixture\n' > AGENTS.md
printf 'VALUE = 1\n' > example.py
git add AGENTS.md example.py
git commit -qm fixture
```

## Drive

1. Run `feat.initialize` in [Repository checks](../../../docs/features/repository-check.md).
2. Add the sample entry from [Import exceptions](../../../docs/features/import-exceptions.md). Run `feat.check-regression` while the exception awaits acceptance.
3. Run `feat.stop-report` in [Stop reports](../../../docs/features/stop-report.md) on that same tree.
4. Return to Import exceptions for `feat.accept-exception` and `feat.tighten-baseline`.
5. Run `feat.no-weakening-gate`, `feat.caps-and-expiry`, `feat.hard-limits`, `feat.net-negative-split` and `feat.expiring-radar` in [Anti-auto-growth guardrails](../../../docs/features/anti-auto-growth.md).
6. From `$checkout`, run `feat.install-dry-run` and `feat.install-host-select` in [Unified installer](../../../docs/features/unified-install.md).

To verify scratch routing and cleanup, run the focused tests from `$checkout`.
They cover custom `TMPDIR`, fallback directories, and cleanup after success, a Git
error, a timeout, and `SIGTERM`.

```bash
just test tests/diffsize/test_diffsize.py tests/test_stop_hook.py -k 'removes_temporary_objects or scratch_dir_routing or timeout_logged'
```

## Evidence

Keep stdout, the hook report and the baseline snapshots under `$proof`. Record Pass for each ID whose command returns the expected status and produces the stated evidence. Record Fail with the observed output for a mismatch, or Unrun with the missing prerequisite. Treat a hook timeout or runner error as a failed report check.

Real deployment, publishing and destructive operations are Unrun (destructive/external side-effect).

## Cleanup

From the same shell, remove only the generated repository and hook state after copying the report. Logs and baseline snapshots survive in the printed directory.

```bash
cd "$checkout"
rm -r -- "${proof:?}/repo" "$proof/state"
ls "$proof"
```

## Helpers

The checkout wrapper and the plugin hook accept the same scratch repository. The hook reads one JSON event on standard input. No installation or running host session is required.

## Feature-to-Source Map

Source paths below are relative to the checkout.

| Feature document | Source paths |
| --- | --- |
| docs/features/repository-check.md | scripts/lib/agent_practice_sprawl/cli.py, scripts/lib/agent_practice_sprawl/init/scaffold.py, scripts/lib/agent_practice_sprawl/commands/judge.py, scripts/lib/agent_practice_sprawl/commands/report.py |
| docs/features/import-exceptions.md | scripts/lib/agent_practice_sprawl/cli.py, scripts/lib/agent_practice_sprawl/checks/exceptions.py, scripts/lib/agent_practice_sprawl/commands/judge.py, scripts/lib/agent_practice_sprawl/baseline/storage.py |
| docs/features/anti-auto-growth.md | scripts/lib/agent_practice_sprawl/guardrails/__init__.py, scripts/lib/agent_practice_sprawl/weakening/detection.py, scripts/lib/agent_practice_sprawl/weakening/config_diff.py, scripts/lib/agent_practice_sprawl/weakening/splits.py, scripts/lib/agent_practice_sprawl/guardrails/limits.py, scripts/lib/agent_practice_sprawl/guardrails/hard_limits.py, scripts/lib/agent_practice_sprawl/guardrails/radar.py, scripts/lib/agent_practice_sprawl/readers/gitcalls.py, scripts/lib/agent_practice_sprawl/config/load.py |
| docs/features/stop-report.md | hooks/hooks.json, hooks/common/stop_hook.py, scripts/lib/agent_practice_sprawl/hook/entry.py, scripts/lib/agent_practice_sprawl/diffsize/budget.py |
| docs/features/unified-install.md | install.sh, scripts/install_args.sh, scripts/install_select.sh, scripts/install_plan.sh, scripts/install_cli.sh, scripts/install_stage.sh, scripts/install_hosts.sh |
