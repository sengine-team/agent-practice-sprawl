---
kind: feature
status: active
last_verified: 2026-12-12
actors: [human, llm]
surfaces: [cli, hook]
---

# Sidecar Sprawl parity for unowned repositories

Agent Practice Sprawl can measure an upstream or third-party repository without writing any configuration, baseline, rule, cache, or hook file into that checkout. All Sprawl files live in a companion sidecar directory while commands and hooks scan source files in `app_root`.

## Sub-features

- `feat.sidecar-resolution` (human, llm / cli, hook) resolves `(app_root, state_root)` with the unified 4-tier cross-suite contract:
  1. Explicit `--sidecar <dir>` flag or `AGENT_PRACTICE_SIDECAR` environment variable.
  2. Local-only pointer file `<git-common-dir>/info/agent-practice-sidecar` inside the upstream repository (resolved via `git rev-parse --git-common-dir`, so linked git worktrees inherit the pointer automatically and `git status` stays empty).
  3. Sidecar-side `sidecar.toml` declaring `app_root = "<path>"` when invoked from inside the sidecar directory.
  4. Optional fallback to `[sidecars.*]` in `${XDG_CONFIG_HOME:-~/.config}/agent-ops/config.toml` when present.
- `feat.sidecar-parity` (human, llm / cli, hook) produces identical `check` and `status` results whether invoked from the upstream checkout or the sidecar directory, and leaves `git -C <upstream> status --porcelain` empty after every command and Stop-hook run.

## How to get to it

Create an upstream repository and a companion sidecar directory, link them with `<git-common-dir>/info/agent-practice-sidecar` and `sidecar.toml`, and run Sprawl commands from either directory.

## Driving it

1. Wire the local-only upstream pointer and `sidecar.toml`, then initialize Sprawl into the sidecar:

```bash
common_dir=$(git -C "$upstream" rev-parse --git-common-dir)
printf '%s\n' "$sidecar" > "$common_dir/info/agent-practice-sidecar"
printf 'app_root = "%s"\n' "$upstream" > "$sidecar/sidecar.toml"
agent-practice-sprawl init --root "$upstream" --sidecar "$sidecar"
```

2. Run `status` and `check --no-update --format json` from both the upstream checkout and the sidecar directory, and compare the JSON reports:

```bash
(cd "$upstream" && agent-practice-sprawl status --format json)
(cd "$sidecar" && agent-practice-sprawl status --format json)
diff -u \
  <(cd "$upstream" && agent-practice-sprawl check --no-update --format json) \
  <(cd "$sidecar" && agent-practice-sprawl check --no-update --format json)
test -z "$(git -C "$upstream" status --porcelain)"
```

3. Create a linked git worktree of the upstream checkout and confirm it inherits the sidecar automatically through `--git-common-dir`:

```bash
git -C "$upstream" worktree add "$worktree" -b sidecar-test
(cd "$worktree" && agent-practice-sprawl status --format json)
(cd "$worktree" && agent-practice-sprawl check --no-update)
test -z "$(git -C "$worktree" status --porcelain)"
```

4. Enable the Stop hook in the sidecar by creating `$sidecar/.claude/agent-practice-sprawl-gate.local`, send a Stop payload with `cwd` set to either `$upstream` or `$sidecar`, and verify the hook runs and leaves `git -C "$upstream" status --porcelain` empty.

## Gotchas

- Place `.claude/agent-practice-sprawl-gate.local` inside the sidecar directory, never inside the upstream repository.
- When `sidecar.toml` uses a relative `app_root`, Sprawl resolves it relative to the directory containing `sidecar.toml`.
- When `<git-common-dir>/info/agent-practice-sidecar` uses a relative path, Sprawl resolves it relative to `<git-common-dir>/..`, so linked worktrees resolve the same sidecar path.
- Tool caches such as `complexipy`'s cache directory and Python bytecode writes are redirected away from `app_root`, so the upstream working tree stays clean.

## Agent Index

- **Kind:** feature
- **Status:** active
- **Read when:** configuring or verifying Agent Practice Sprawl for an unowned upstream repository using an out-of-repo sidecar directory, git worktrees, or the Stop hook.
- **Search terms:** sidecar, sidecar.toml, AGENT_PRACTICE_SIDECAR, --sidecar, agent-practice-sidecar, git-common-dir, app_root, worktree, zero writes, status
