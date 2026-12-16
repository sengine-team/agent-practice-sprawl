---
kind: reference
status: active
last_verified: 2026-12-16
---

# Install the optional Agent Practice Sprawl agent plugin

Install the plugin with `sh ./install.sh` to use its skills and hooks in Claude Code, Codex,
Grok or Antigravity. The installer copies the plugin out of the checkout, so agents can keep
using it if you move or remove the checkout. For command-line workflows, see the [usage guide](usage.md).

## Agent Index

- **Kind:** reference
- **Status:** active
- **Read when:** installing or troubleshooting Agent Practice Sprawl's agent plugin, configuring the Stop hook, or finding hook reports.
- **Search terms:** Claude Code, Codex, Grok, Antigravity, agy, agent-practice-sprawl-local, build-plugin, Stop hook, opt-in marker, reports.jsonl

## Install with the installer

On Linux, macOS, or WSL, run `sh ./install.sh` from the checkout. It installs the CLI and stages
the plugin at `~/.local/share/agent-practices/agent-practice-sprawl/current`. `current` is a link
to a content-hashed build. The installer registers that copy with each of Claude Code, Codex,
Grok and Antigravity whose command is on PATH. Rerun the installer from a newer checkout to
point `current` at the new build. Restart agent sessions afterwards.

## Register the plugin by hand

After `sh ./install.sh --host none`, or for an agent installed later, register the installed
copy as [Installation](installation.md#register-one-agent-by-hand) shows. `--no-register` means
the same thing. Point each agent at
`~/.local/share/agent-practices/agent-practice-sprawl/current`, never at a checkout or a `dist/`
build. Hooks call `python3` from the agent's environment, so use Python 3.13 there too.

The plugin packages the [Agent Practice Sprawl](../skills/agent-practice-sprawl/SKILL.md),
[performance budgets](../skills/performance-budgets/SKILL.md), and
[clean-room](../skills/clean-room/SKILL.md) skills.

## Build the marketplaces to test a change

`scripts/build-plugin` stages the plugin from the checkout. The installer runs it into a
temporary directory, then publishes
`~/.local/share/agent-practices/agent-practice-sprawl/current` as a link to that build.
Run the script yourself, with Bash, `jq` and `python3` available, only to test the build:

```bash
plugin_build=$(scripts/build-plugin)
```

The command prints the absolute `dist/<version>` path. It holds two local marketplaces, both
named `agent-practice-sprawl-local`: `claude/` for Claude Code and Grok, and `codex/` for Codex.
It also holds the Antigravity plugin under `agy/plugins/agent-practice-sprawl/`.
Do not register a `dist/` build with an agent. Install with `sh ./install.sh` instead. The
[development guide](development.md) covers the source layout and the build tests.

## Install the Grok hooks

`sh ./install.sh` does this for you when `grok` is on PATH, and it also installs the Grok plugin
from the staged Claude tree. To install the hooks by hand, run the hook installer from the
installed plugin copy. The hook commands point to the folder you run it from.

```bash
bash ~/.local/share/agent-practices/agent-practice-sprawl/current/claude/plugins/agent-practice-sprawl/hooks/grok/install_grok_hooks.sh
```

The script writes `agent-practice-sprawl-gate.json` under `$GROK_HOME/hooks` or `~/.grok/hooks`. Start a new
Grok session or run `/hooks reload` to load the file. To remove it, run the same installer with
`--uninstall`.

## The Stop hook runs only in repos that opt in

Create an untracked `.claude/agent-practice-sprawl-gate.local` file in the repository you want the hook to
check. Add `/.claude/agent-practice-sprawl-gate.local` to the repository's local Git exclude file, whose path
you can find with `git rev-parse --git-path info/exclude`. The hook stays silent without a marker
and refuses to run if the marker is tracked.

```bash
mkdir -p .claude
touch .claude/agent-practice-sprawl-gate.local
git check-ignore .claude/agent-practice-sprawl-gate.local
```

With no `mode` setting, the hook uses observe mode. `agent-practice-sprawl init` also sets observe mode. In
observe mode, a check with findings reports a summary and lets the stop continue. The summary
gives the total failures and warnings. It lists up to ten `config-change` warnings and ten
`plan-approval` warnings, then counts any remaining warnings of each kind. A check with no
findings stays silent.

In enforce mode, a check with only warnings reports the same summary. If the check finds failures,
it blocks a stop once per working tree state. The message lists the failures, up to ten
`plan-approval` warnings with a count of any remaining ones, and the overall warning count. A
second stop with the same state continues and records the failures as unresolved. A check with no
failures clears remembered blocks.

## How the hook checks a repository

When the working tree changes, the hook runs `just agent-practice-sprawl --format json` if the
repository defines that recipe. The recipe controls whether the check updates the baseline.
Without that recipe, the hook calls the bundled `scripts/agent-practice-sprawl` directly, and
the check lowers the baseline when it finds improvements. The check has a 30-second limit.
`AGENT_PRACTICE_SPRAWL_HOOK_TIMEOUT` can lower that limit. A timeout or check error is logged
and lets the stop continue.

The hook creates a private `agent-practice-sprawl-check-*` directory and passes it to the
check as `TMPDIR`. It uses the same [scratch directory search order](checks.md#where-sprawl-puts-scratch-files)
as the CLI. On timeout, the hook kills the check's process group and removes the directory
along with the check's temporary Git objects. The hook also cleans up when it handles
`SIGTERM` while the check is running.

The hook measures changes since the last passing check. It keeps that check's snapshot in an
`objects` folder beside its state. The state and `reports.jsonl` are under
`~/.local/state/agent-practice-sprawl/<repo-name>-<root SHA-1, first 8 characters>/`. Set `XDG_STATE_HOME` to
use a different state location.

In opted-in repositories, the plugin also guards generated rule files against manual edits through
supported agent write tools. Change the module charter, then regenerate the rules as described in
the [configuration reference](configuration.md).

| Host | Hook file in the checkout |
| --- | --- |
| Claude Code | `hooks/hooks.json` |
| Codex | `hooks/codex/hooks.json` |
| Grok | `hooks/grok/agent-practice-sprawl-gate.json` |
| Antigravity | `hooks/agy/hooks.json` |
