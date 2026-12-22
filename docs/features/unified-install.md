---
kind: feature
status: active
last_verified: 2026-12-11
actors: [human, llm]
surfaces: [cli]
---

# Preview and select hosts with the unified installer

## Sub-features

- `feat.install-dry-run` (human, llm / cli) previews the CLI install, staged plugin build, and host registrations without changing files or user host settings.
- `feat.install-host-select` (human, llm / cli) selects explicit hosts (`--host claude,codex`, `--host none`, `--uninstall`) and rejects unknown hosts or options with exit 2.

## How to get to it

Run `sh ./install.sh` from the Agent Practice Sprawl checkout root with `--dry-run`. Do not run a live install from a development git worktree.

## Driving it

1. Preview the default auto-detected install plan and the CLI-only plan without modifying user state.

```bash
sh ./install.sh --dry-run > "$proof/install-auto.log"
grep 'uv tool install' "$proof/install-auto.log"
sh ./install.sh --host none --dry-run > "$proof/install-none.log"
grep 'build-plugin' "$proof/install-none.log"
```

2. Verify `--uninstall --host none --dry-run` plans removal and that an unknown host exits 2.

```bash
sh ./install.sh --uninstall --host none --dry-run > "$proof/uninstall-none.log"
grep 'uv tool uninstall' "$proof/uninstall-none.log"
sh ./install.sh --host unknown --dry-run 2> "$proof/install-bad.err" && exit 1 || test $? -eq 2
```

## Gotchas

Live `sh ./install.sh` modifies user-level tool and agent host registrations and is Unrun (destructive/external side-effect) in verification proofs; use `--dry-run` or the isolated fake-host suite `bash tests/test_install.bash` instead.
