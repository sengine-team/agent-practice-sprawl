---
kind: reference
status: active
last_verified: 2026-12-11
---

# Install Agent Practice Sprawl

On macOS, Linux or WSL, run `sh ./install.sh` from a checkout of this repository. It installs the `agent-practice-sprawl` command for your user and registers the plugin with Claude Code, Codex, Grok and Antigravity when their commands are on PATH. On native Windows, build and install the wheel by hand as shown [below](#install-on-windows-powershell). Either way, install the prerequisites first.

## Agent Index

- **Kind:** reference
- **Status:** active
- **Read when:** installing, upgrading, verifying or removing Agent Practice Sprawl, or diagnosing missing prerequisites.
- **Search terms:** installation, install.sh, --host, --cli-only, --no-register, --dry-run, --uninstall, --skip-cli, upgrade, install smoke, Windows PowerShell, macOS, Linux, mise, uv, npx, wheel, WSL, PATH

## Install the prerequisites

All platforms need Git, uv (which includes `uvx`), Python 3.13 or newer, and Node.js 24 LTS with npm. uv can download Python 3.13 for you. The plugin step of the installer also needs Bash, `jq`, and a `python3` on PATH, because the plugin hooks and the Grok hook installer run `python3`. `uv python install 3.13` alone does not put `python3` on PATH. The first install and the first checks need network access to download packages and parser grammars. In WSL, install the Linux prerequisites inside your distribution.

### Without mise

- **Windows PowerShell:** Install [Git for Windows](https://git-scm.com/install/windows),
  [Node.js 24 LTS](https://nodejs.org/en/download) with npm using the Windows installer, and
  [uv](https://docs.astral.sh/uv/getting-started/installation/) using the PowerShell installer or
  `winget install --exact --id astral-sh.uv`. Reopen PowerShell so it sees the new PATH entries.
- **macOS:** Install [Git](https://git-scm.com/install/mac), [Node.js 24 LTS](https://nodejs.org/en/download)
  with npm, and [uv](https://docs.astral.sh/uv/getting-started/installation/). With Homebrew,
  `brew install uv jq` installs uv and jq.
- **Linux:** Install [Git](https://git-scm.com/install/linux) and `jq` from your distribution.
  Install [Node.js 24 LTS](https://nodejs.org/en/download) with npm and
  [uv](https://docs.astral.sh/uv/getting-started/installation/). For example, the official uv
  installer runs with `curl -LsSf https://astral.sh/uv/install.sh | sh`. Open a new shell to load
  the updated PATH.

On all three platforms, run `uv python install 3.13`.

### With mise

Install Git and, for the plugin, `jq` as above. Then install mise itself.

- **Windows PowerShell:** Run `winget install --exact --id jdx.mise`. Reopen PowerShell and
  run `(&mise activate pwsh) | Out-String | Invoke-Expression`. Add that line to your
  PowerShell profile (`$PROFILE`) to activate mise in later sessions.
- **macOS:** Run `brew install mise` if you use Homebrew.
- **Linux:** Run `curl https://mise.run | sh`. The installer puts mise in `~/.local/bin`.
  Add that directory to PATH if necessary.

On macOS or Linux, run `eval "$(mise activate zsh)"` in Zsh or `eval "$(mise activate bash)"`
in Bash. Add the Zsh line to `~/.zshrc`. For Bash, add the line to `~/.bashrc` for interactive
non-login shells or to `~/.bash_profile` for login shells, such as Bash in macOS Terminal.
See the official [mise installation](https://mise.jdx.dev/installing-mise.html) and
[shell setup](https://mise.jdx.dev/shell-setup.html) instructions for other options.

Run these commands in the activated shell. The global setting keeps the tools available after
you leave the Agent Practice Sprawl checkout.

```text
mise --version
mise use --global uv node@24
uv python install 3.13
```

### Check the prerequisites

Run `git --version`, `uv --version`, `uvx --version` and `node --version`. Check npm with `npx --version` on macOS or Linux and `npx.cmd --version` in Windows PowerShell. The `.cmd` suffix picks the npm batch launcher when PowerShell's execution policy would block the script version. On Windows, Agent Practice Sprawl uses the npm files bundled beside `node.exe` for its npm-backed checks.

## Install on macOS, Linux or WSL

1. Get a checkout. Use a release tag, or the exact commit your team has tested. Do not install from a git worktree you are developing in.

   ```sh
   git clone https://github.com/sengine-team/agent-practice-sprawl.git
   cd agent-practice-sprawl
   git checkout <tag or tested commit>
   ```

2. Run the installer from the checkout root:

   ```sh
   sh ./install.sh
   ```

   A successful run prints lines like these, after uv's own output:

   ```text
   Installed agent-practice-sprawl 0.2.0 in /home/you/.local/bin
   Built the plugin in /home/you/.local/share/agent-practices/agent-practice-sprawl/current
   Registered the Claude Code plugin. Restart Claude Code sessions to load it.
   Registered the Codex plugin. Restart Codex sessions to load it.
   Skipped Grok: grok is not on PATH.
   Skipped Antigravity (agy): agy is not on PATH.
   ```

3. Restart any open agent sessions so they load the plugin.

The checkout is not needed afterwards. The installed command and the plugin copy do not point back to it.

### What the installer changes

| Step | Where | How to see it |
| --- | --- | --- |
| Installs the CLI with `uv tool install --reinstall --python 3.13` | uv's tool folder, with the command in `uv tool dir --bin` | `uv tool list` |
| Builds the plugin copy | `$XDG_DATA_HOME/agent-practices/agent-practice-sprawl/current`, or `~/.local/share/agent-practices/agent-practice-sprawl/current` | `ls` shows `claude`, `codex` and `agy`. `current` is a link to a content-hashed build, and the previous build is kept |
| Registers the `agent-practice-sprawl-local` marketplace and installs `agent-practice-sprawl@agent-practice-sprawl-local` in Claude Code | Claude Code's user plugin settings | `claude plugin list` |
| Does the same in Codex, then trusts the Codex hooks when `agent-ops` supports it | Codex's plugin settings | `codex plugin list` |
| Installs the Grok plugin from the staged Claude tree, after removing every existing `agent-practice-sprawl` entry, and writes `agent-practice-sprawl-gate.json` | Grok's plugin list, and `$GROK_HOME/hooks` or `~/.grok/hooks` | `grok plugin list` and `ls ~/.grok/hooks` |
| Installs the Antigravity plugin from `agy/plugins/agent-practice-sprawl` | Antigravity's plugin list | `agy plugin list` |

After the Codex install, the installer runs `agent-ops trust-codex-hooks --plugin agent-practice-sprawl@agent-practice-sprawl-local` so new Codex sessions do not stop at "Hooks need review"; if `agent-ops` is missing or too old to take `--plugin`, it prints a warning and goes on. An agent that is not on PATH is skipped with a `Skipped ...` line. Nothing in any measured repository changes. The Stop hook stays silent until a repository opts in, as [Usage](usage.md#gate-an-agents-turn-with-the-stop-hook) describes.

![install flow](diagrams/install-flow.svg)

### Install only part of it

| Command | Result |
| --- | --- |
| `sh ./install.sh --host auto` | The default. Registers each of Claude Code, Codex, Grok and Antigravity whose command is on PATH, and skips the others. |
| `sh ./install.sh --host all` | Requires all four commands before it changes anything. |
| `sh ./install.sh --host claude,codex` | Registers that subset. Fails if one of them is missing. Repeat `--host`, or use `--host=claude,codex`. |
| `sh ./install.sh --host none` | Installs the command and stages the plugin. Does not register a host. `--cli-only` and `--no-register` mean the same thing. |
| `sh ./install.sh --skip-cli` | Stages the plugin and registers hosts. Leaves the installed command alone. |
| `sh ./install.sh --dry-run` | Prints the planned commands and changes nothing. |
| `sh ./install.sh --uninstall` | Removes this repo's registrations for the selected hosts. With `auto`, `all` or `none`, also removes the command and the staged plugin. |
| `sh ./install.sh --help` | Prints the usage. |

The installer exits 0 when it succeeds, 1 when a step fails or a requested host command is missing, and 2 for a bad argument.

### Register one agent by hand

After `--host none`, or to add an agent you installed later, register the plugin copy yourself. Rerunning `sh ./install.sh` does the same for every agent on PATH.

```sh
plugin=~/.local/share/agent-practices/agent-practice-sprawl/current

# Claude Code
claude plugin marketplace add "$plugin/claude" --scope user
claude plugin install agent-practice-sprawl@agent-practice-sprawl-local --scope user

# Codex
codex plugin marketplace add "$plugin/codex"
codex plugin add agent-practice-sprawl@agent-practice-sprawl-local

# Grok
grok plugin install "$plugin/claude/plugins/agent-practice-sprawl" --trust
bash "$plugin/claude/plugins/agent-practice-sprawl/hooks/grok/install_grok_hooks.sh"

# Antigravity
agy plugin install "$plugin/agy/plugins/agent-practice-sprawl"
```

For Grok, start a new session or run `/hooks reload`. The [agent plugin guide](agent-plugin.md) explains what the plugin does once it is loaded.

## Install on Windows PowerShell

`install.sh` needs a POSIX shell, so on native Windows build the wheel and install it with uv. From the checkout root, use a fresh output folder so it holds a single wheel:

```powershell
$wheelDir = Join-Path ([IO.Path]::GetTempPath()) ("sprawl-wheel-" + [guid]::NewGuid())
uv build --wheel --out-dir $wheelDir
$wheel = Get-ChildItem $wheelDir -Filter '*.whl' | Select-Object -First 1
uv tool install --python 3.13 $wheel.FullName
uv tool update-shell
```

Open a new PowerShell window afterwards. On macOS or Linux, `sh ./install.sh --host none` installs the command and stages the plugin without registering a host.

The agent plugin's hooks use Bash and Unix tools. To use them on Windows, run the installer and the agent together inside WSL. The `portfolio` command needs POSIX file locking and should also run in WSL.

## Check that it worked

Run these in a new terminal:

```sh
agent-practice-sprawl --version
agent-practice-sprawl warm
```

The first prints `agent-practice-sprawl 0.2.0`, or the version in the checkout's `VERSION` file. `warm` downloads the Python, TypeScript, TSX, JavaScript and Rust parser grammars once, so later checks work offline.

To confirm the plugin, run `claude plugin list` or `codex plugin list` and look for `agent-practice-sprawl@agent-practice-sprawl-local`, enabled, with the same version. Claude Code shows it read from `~/.local/share/agent-practices/agent-practice-sprawl/current/claude/plugins/agent-practice-sprawl`.

Then follow [Usage](usage.md#adopt-sprawl-in-a-repository) to set up your first repository.

The install was exercised on Linux. The [install smoke workflow](../.github/workflows/install-smoke.yml) covers the wheel on Linux, macOS and Windows PowerShell when GitHub Actions runs it. Native Windows and macOS results are pending.

## Upgrade

Update the checkout to the new tag or tested commit, then run `sh ./install.sh` again. The plugin path stays the same, so the agents pick up the new copy after a restart. On Windows, repeat the wheel steps. `uv tool install` replaces the old version.

A repository set up by an earlier release, with `sprawl.toml`, `growth.toml` or `agentic-sprawl.toml`, needs its files renamed. Follow the [migration guide](cut-over.md).

### Rust repositories: boundary and write counts change

The first check after this upgrade can report different Rust findings without any code change.

- `boundary-edges-full` now counts a crate dependency once for each file that names it, where it
  counted once for the crate's root file. An identity such as `src/lib.rs -> dep` can become
  `src/user.rs -> dep`, and one can become several. An exception or acceptance limited to the old
  file stops matching: point it at the files that use the dependency, or move the use. A finding
  also goes away when every file that uses the dependency is in a module allowed to import it, or
  is a test or belongs to no module.
- `write-capability` and `write-ownership` counts can rise, because `DirBuilder`, Unix `symlink`
  and imported forms such as `fs::File::create` and `tokio::fs::File::create` are now found.
  `File::create` and `std::fs::File::create` were already counted. The code made these writes
  before.
- `write-ownership` can gain findings for Rust statics. A write to a static that another file
  declares is now judged by the module of that file.
- A path that `serde` or `schemars` takes as a string, such as `#[serde(with = "dep::module")]`,
  now counts as a use of the dependency. A correct use like this can newly fail `boundary`, which
  blocks by default, because the import now belongs to the file with the attribute. Allow the
  import for that file's module, or move the type. A finding can also move to that file.
- `module-cohesion` can change. Test setup files and `[project.scripts]` targets that nothing
  imports are left out. An `__init__.py` with its own code no longer joins names it only re-exports,
  so a module can gain groups.
- `contract-drift` now compares only what a package's `package.json` entry points export, each entry
  on its own. Findings for internal files, stories and tests go away. Moving an export to another
  subpath is now a removal. A package whose entries cannot all be mapped is noted as
  `partly covered` or `not covered`.

Run `agent-practice-sprawl check --full --no-update` and read each new finding before accepting
any of them into the baseline.

## Uninstall

From the checkout, run:

```sh
sh ./install.sh --uninstall
```

That removes the registrations for every host command on PATH, the `agent-practice-sprawl` command, and the staged plugin, including a copy left at the previous `~/.local/share/agent-practice-sprawl` path. `sh ./install.sh --host claude --uninstall` removes only the Claude Code registration. The Stop hook's reports stay in `~/.local/state/agent-practice-sprawl` until you delete that folder.

Each measured repository keeps its `agent-practice-sprawl.toml`, its `.agent-practice-sprawl/` folder and any `.claude/agent-practice-sprawl-gate.local` marker. Remove those from a repository only if it should stop using Sprawl.

## Fix common install problems

| Symptom | Cause and fix |
| --- | --- |
| `Run uv tool update-shell and reopen your terminal to use agent-practice-sprawl on PATH.` | uv's tool folder is not on PATH. Run `uv tool update-shell`, then open a new terminal. `uv tool dir --bin` prints the folder. |
| `agent-practice-sprawl: command not found` right after installing | Same cause. Open a new terminal, or run the command by its full path from `uv tool dir --bin`. |
| `install.sh: install uv first ...` | uv is missing. Install it and rerun. |
| `install.sh: jq is required to build the plugin` | Install `jq`, then rerun. Staging the plugin needs it, including `--host none`. |
| `install.sh: python3 is required to build the plugin` | Install Python 3.13 system-wide so `python3` is on PATH, then rerun. |
| `install.sh: grok hook install failed` | The Grok hook installer needs `python3` on PATH. Install Python 3.13 system-wide, then rerun. |
| `install.sh: missing host commands: agy` | `--host all` or a named `--host` list included a command that is not on PATH. Install that host, or use `--host auto`. |
| `install.sh: unexpected installed version: ...` | The installed command reports a different version from the checkout's `VERSION` file. Rerun from a clean checkout of a tag or tested commit. |
| `agent-practice-sprawl: error: sprawl.toml in ... is an earlier release's config; rename it ...` | The repository uses an old file name. Do not run `init`, which would replace your limits. Follow the [migration guide](cut-over.md). The same applies to `growth.toml` and `agentic-sprawl.toml`. |
| A check reports `tool-unavailable` | A measuring tool could not download or run. Run `agent-practice-sprawl warm` with network access, and check `uvx --version` and `npx --version`. The [checks reference](checks.md#measuring-tools-are-pinned-by-version) lists each tool. |
| The agent does not run the Stop hook | Restart the agent session. Then check that the repository has the opt-in marker, as in [Usage](usage.md#gate-an-agents-turn-with-the-stop-hook). |
| The Stop hook runs twice | An older `sprawl-local` marketplace or `sprawl-gate.json` Grok hook is still registered. Remove it as the [migration guide](cut-over.md#update-callers-and-hooks) says. |
