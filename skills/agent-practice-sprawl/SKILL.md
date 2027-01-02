---
name: agent-practice-sprawl
description: Use when planning or checking changes in a repo with agent-practice-sprawl.toml, interpreting Agent Practice Sprawl findings, accepting or ratcheting baselines, or configuring growth limits and module charters. Do not use for general refactoring without Sprawl config (use design-module-boundaries or refactor-into-modules), authoring performance budget scripts (use performance-budgets), or repository docs governance (use using-agent-practice-docs).
---

# Keep a repo's growth inside its declared limits

`agent-practice-sprawl` compares a repo with `agent-practice-sprawl.toml` and `.agent-practice-sprawl/baseline.json`. A regression is new growth past those limits. Fix it, or accept it with the accountable overseer's approved reason. Never edit the baseline or `agent-practice-sprawl.toml` by hand to silence a finding: `check` reports both as `config-change` / `limit-weakening`.

## On-demand references

Read these companion files only when you need their details:

- [references/cli-and-config.md](references/cli-and-config.md) — full 13-command CLI reference, 4-tier sidecar resolution, `[graph]`/`[smells]`/`[licenses]`/`[[perf]]` config keys, Stop hook, `just`/`agent-verify` wiring, and legacy config migration.
- [references/finding-kinds.md](references/finding-kinds.md) — all 66 unique finding kinds (severity, meaning, usual fix), moved-file tracking, and split-crossing exception workflow.
- [references/workflows.md](references/workflows.md) — worked examples (splitting tests/modules along boundaries, multi-repo split placement, sibling scratch-script compatibility check).

## Use the approval authority supplied by the session

In an independent session, the human owner approves Sprawl decisions. In a managed session, use the overseer the workflow authorizes. An owning division lead needs verified delegation for the decision and a verified expert opinion. Record the delegation, opinion, and approval with the change. If evidence is missing, ask the owner. Spending, production releases, destructive actions, and external communications still require separate owner approval.

For plan overages, redesign approvals, weakening approvals, and large batch accepts, the calling workflow exports `AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT` before launching `plan-lint`, `accept`, `check`, or the Stop hook (one exact grant per line):

- `plan-budget:<repo-relative-plan-path>=<overseer-id>`
- `redesign:<module>=<overseer-id>`
- `limit-weakening:<digest|key>=<overseer-id>`
- `batch-accept:<section>=<overseer-id>`

Leave the variable unset in independent sessions. Sprawl uses only supplied grants and never infers authority from the checkout, Git author, or repo metadata.

Write the applicable approval line outside code fences:

- `Owner approved over-budget items: <YYYY-MM-DD>: "<quote>"`
- `Overseer approved over-budget items: <id>: <YYYY-MM-DD>: "<quote>"`
- `Owner approved redesign of <module>: <YYYY-MM-DD>: "<quote>"`
- `Overseer approved redesign of <module>: <id>: <YYYY-MM-DD>: "<quote>"`

## Run the command

Use `agent-practice-sprawl` on `PATH` once installed (`sh ./install.sh` from a release tag or tested commit; never install from a git worktree), or `<plugin root>/scripts/agent-practice-sprawl` before installation. Every command takes `--root PATH` and `--sidecar DIR`.

Key daily commands (full 13-command table, 4-tier sidecar resolution, timeouts, and scratch rules in [references/cli-and-config.md](references/cli-and-config.md)):

- `agent-practice-sprawl check --strict [--full] [--all-warnings] [--verbose] [--format json]` — measures and compares against baseline **read-only by default** (never rewrites `.agent-practice-sprawl/baseline.json` unless `--update` is passed; `--no-update` is a compatibility no-op). `--strict` exits 1 in any mode if a fast source is unavailable or times out. `--full` runs slow sources (`cochange`, `arch-history`, ESLint smells, `api-break`, `dead-code`, `licenses`).
- `agent-practice-sprawl plan-lint [--all]` — lints changed plans (`[plans] globs`, default `docs/**/plans/*.md`) against merge base; exits 1 on problems in any mode.
- `agent-practice-sprawl adr-lint` — lints `docs/adr/` records; exits 1 on problems in any mode.
- `agent-practice-sprawl update` — tightens improved baseline values and seeds new sections/modules in place (never raises).
- `agent-practice-sprawl accept SECTION IDENTITY --reason '...'` — raises one baseline entry with an approved unique reason (`>= 5` words).
- `agent-practice-sprawl rules generate [--diff]` — regenerates `.agent-practice-sprawl/rules/` from charters (never hand-edit generated rules).
- `agent-practice-sprawl split-check` / `status` / `init` / `warm` / `library-search` — see [references/cli-and-config.md](references/cli-and-config.md).

## Hand budget findings back to the planner

Read the target repo's `agent-practice-sprawl.toml` and check whether `.agent-practice-sprawl/baseline.json` exists and is tracked. Report configured mode (`observe` by default) and baseline status. When Agent Practice Architecture is available, use `scope-budget` for design choices and `design-module-boundaries` for ownership changes; with Sprawl alone, use the repo's charters and this plan format:

```markdown
## Complexity budget

| Item | Budget | Planned | Over by | Reason |
|---|---|---|---|---|
| New modules or packages | 6 | 0 | 0 | |
| New external services or daemons | 0 | 0 | 0 | |
| New protocols or wire formats (shared contracts only) | 0 | 0 | 0 | Internal report JSON and saved overrides stay within the tool. |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | |
| New lines, estimated | unset | 25 | 0 | |

## Library search

not needed: the plan only edits existing command documentation
```

Key planning rules:

- The new-modules limit is `[plans] new_modules` (default 6), whatever the table's budget column says. Count only code modules/packages created — regrouping existing files into `[[module]]` entries (such as a module split) is not a new module.
- Count a new protocol or wire format only when an independently maintained consumer relies on it (e.g. a JSON export another tool reads). Leave internal report JSON and saved overrides out of that row when the same tool owns both format and consumers.
- Before writing a module over ~150 lines or anything that parses, talks to another process, authenticates, retries, or handles files/time, run `agent-practice-sprawl library-search` (see [references/cli-and-config.md](references/cli-and-config.md#licenses-and-library-search)) and link the report in `## Library search`.
- Give a `>= 5`-word reason for every overage; record approval only in the approver's actual words.
- Confirm the plan path matches `[plans] globs`, run `agent-practice-sprawl plan-lint --root <repo>` (`--all` if outside changed-plan selection), and return plan path, lint findings, proposed charter/`budget_lines` changes, and required approvals to the planner.

## Verify implementation without updating the baseline

Run the repo's required checks or `agent-practice-sprawl check --root <repo> --strict`. Read findings and exit status together:

- `plan-lint` exits 1 for plan problems in either mode (`check` blocks on them in `enforce` mode; `observe` reports them).
- `check --strict` exits 1 in either mode when a fast source is unavailable or times out — report it as an incomplete required check. Exit 2 means a config or usage error.
- Report missing optional plugins and unavailable `--full` sources separately. An unavailable source leaves its sections unjudged; if required by the project, report verification as incomplete even when Sprawl exits 0.

## Handle findings, charters, and regressions

Look up any finding kind in [references/finding-kinds.md](references/finding-kinds.md). Follow these invariants:

- **Observe vs enforce:** `[growth] mode` defaults to `observe` (reports without blocking); `enforce` blocks on any failure. Switch modes only after overseer review and approval.
- **Charters and import rules:** The accountable overseer sets `owns`, `may_import`, `public`, `external`, `layer`, `capabilities`, `consumers`, and charter `exceptions`. Never widen a charter, add `may_import`/exceptions, or weaken limits yourself to clear a finding; propose the change instead. Never hand-edit `.agent-practice-sprawl/rules/`; change the charter and run `agent-practice-sprawl rules generate`.
- **Splitting instead of weakening:** When a file or module hits a line limit or budget, never drop or weaken test assertions to fit. Split tests and source along existing module boundaries into idiomatic subpackages/feature folders (see [references/workflows.md](references/workflows.md)).
- **Accepting regressions:** `accept` requires a unique, real-cause reason of at least 5 words approved by the accountable overseer (never "needed for the feature" or a reused reason):
  ```bash
  agent-practice-sprawl accept functions 'src/parse.py::read_token' \
    --reason 'parser grows one branch per new token kind'
  ```
- **Promoting smells:** Smells start as `warn`. Promote a smell to `fail` (or disable with `off`) only with overseer approval (syntax in [references/cli-and-config.md](references/cli-and-config.md#smell-promotion-and-sources)).
- **License overrides:** Inspect the upstream license yourself before writing `[licenses.overrides."<eco>:<name>"]` with an SPDX id and a `>= 5`-word reason; if no compatible license fits, remove the dependency or use the `clean-room` skill.

## Performance budgets (`[[perf]]`)

`agent-practice-sprawl perf [--name NAME] [--no-update]` ratchets `[[perf]]` budgets (`instructions`, `count`, `bytes`, `wall`) separately from `check` and the Stop hook, and `accept perf <identity>` raises an approved baseline. For authoring deterministic performance budget scripts, patterns, and `just` recipes, use the `performance-budgets` skill (`agent-practice-perf`). For Sprawl's `[[perf]]` CLI and TOML schema fields, see [references/cli-and-config.md](references/cli-and-config.md#perf-cli-and-config-schema).

## Stop hook, `just` recipes, and legacy repos

- Wire a `just agent-practice-sprawl *ARGS:` recipe forwarding `{{ARGS}}` to `agent-practice-sprawl check {{ARGS}}` so the Stop hook and CI share one source of truth; opt in locally with an untracked `.claude/agent-practice-sprawl-gate.local` marker (details and `agent-verify.toml` setup in [references/cli-and-config.md](references/cli-and-config.md#stop-hook-just-recipe-and-agent-verify-wiring)).
- Repos using legacy `sprawl.toml` / `growth.toml` / `agentic-sprawl.toml` must `git mv` config and state folder as a pure rename (never run `init` to bypass exit 2) following `docs/cut-over.md` ([README](../../README.md#upgrade-an-existing-installation)).
