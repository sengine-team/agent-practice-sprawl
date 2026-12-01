---
kind: reference
status: active
last_verified: 2026-11-30
---

# Install Agent Practice Sprawl

Install the wheel with uv to get an `agent-practice-sprawl` command in Windows PowerShell, macOS, or
Linux. The wheel has no Python runtime dependencies. The checks launch separate measurement tools.

On macOS, WSL, or Linux, install the prerequisites below, then run
`sh ./install.sh` from the checkout. It installs or refreshes the user-level CLI
with uv and verifies its version. It then builds the agent plugin into
`~/.local/share/agent-practice-sprawl/plugin` and registers that copy with
Claude Code, Codex, and Grok if their commands are on PATH. The copy does not
depend on the checkout. Run the installer again from a newer checkout to upgrade.
Pass `--cli-only` to skip the plugin, or `--no-register` to build it without
changing agent settings. The plugin step needs Bash and `jq`. Mise is optional.
In WSL, install the Linux prerequisites inside your distribution.

## Choose how to install the tools

All platforms need Git, uv (which includes `uvx`), Python 3.13 or newer, and Node.js with npm.
Use Node.js 24 LTS for the npm-backed checks. uv can download Python 3.13 for the wheel
environment. The first build, installation, and checks need network access to download packages
and parser grammars.

### Without mise

- **Windows PowerShell:** Install [Git for Windows](https://git-scm.com/install/windows),
  [Node.js 24 LTS](https://nodejs.org/en/download) with npm using the Windows installer, and
  [uv](https://docs.astral.sh/uv/getting-started/installation/) using the PowerShell installer or
  `winget install --exact --id astral-sh.uv`. Reopen PowerShell so it sees the new PATH entries.
- **macOS:** Install [Git](https://git-scm.com/install/mac), [Node.js 24 LTS](https://nodejs.org/en/download)
  with npm, and [uv](https://docs.astral.sh/uv/getting-started/installation/). With Homebrew,
  `brew install uv` installs uv.
- **Linux:** Install [Git](https://git-scm.com/install/linux) from your distribution.
  Install [Node.js 24 LTS](https://nodejs.org/en/download) with npm and
  [uv](https://docs.astral.sh/uv/getting-started/installation/). For example, the official uv
  installer runs with `curl -LsSf https://astral.sh/uv/install.sh | sh`. Open a new shell to load
  the updated PATH.

On all three platforms, run `uv python install 3.13`.

### With mise

Install Git as above. Then install mise itself.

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

### Verify the dependencies

In either setup, run `git --version`, `uv --version`, `uvx --version`, and `node --version`.
Check npm with `npx --version` on macOS or Linux and `npx.cmd --version` in Windows PowerShell.
The `.cmd` suffix selects the npm batch launcher if PowerShell would otherwise select a script
blocked by the execution policy. Agent Practice Sprawl uses the npm files bundled beside `node.exe` for
its default npm-backed commands on Windows.

## Build and install the wheel

Use your existing checkout or clone the
[Agent Practice Sprawl repository](https://github.com/sengine-team/agent-practice-sprawl) into a dedicated directory.

```text
git clone https://github.com/sengine-team/agent-practice-sprawl.git
cd agent-practice-sprawl
```

For a release install, check out a tag that includes `scripts/agent-practice-sprawl`. Tags `v0.1.0` and `v0.2.0` build their original commands. Between releases, check out the exact commit your team has tested before building. On Linux, macOS, or WSL, `sh ./install.sh` does the steps below and installs the plugin; afterwards the checkout is no longer needed.

From the checkout root, use a fresh output directory so it contains a single wheel.

**Windows PowerShell**

```powershell
$wheelDir = Join-Path ([IO.Path]::GetTempPath()) ("sprawl-wheel-" + [guid]::NewGuid())
uv build --wheel --out-dir $wheelDir
$wheel = Get-ChildItem $wheelDir -Filter '*.whl' | Select-Object -First 1
uv tool install --python 3.13 $wheel.FullName
uv tool update-shell
```

**macOS or Linux**

```sh
wheel_dir=$(mktemp -d)
uv build --wheel --out-dir "$wheel_dir"
uv tool install --python 3.13 "$wheel_dir"/*.whl
uv tool update-shell
```

If uv updates your shell configuration, open a new terminal before running `agent-practice-sprawl`.
Use `uv tool dir --bin` to find the executable directory if the command is still missing.
See the [uv tool guide](https://docs.astral.sh/uv/guides/tools/) for installation and removal.

## Run your first check

Open the Git repository you want to measure. Run `init` once. If the repository already has
Agent Practice Sprawl configuration and a baseline, start with `check`.

```text
agent-practice-sprawl --version
agent-practice-sprawl warm
agent-practice-sprawl init
agent-practice-sprawl check --no-update --strict
```

`warm` caches the parser grammars. `init` creates `agent-practice-sprawl.toml` and
`.agent-practice-sprawl/baseline.json` for you to commit. `--no-update` preserves the baseline.
`--strict` fails if a required measurement tool cannot run. See [Usage](usage.md) for the
daily workflow and [Checks](checks.md) for tool versions and optional checks.

## Optional plugins and platform limits

The wheel and the first check above require neither `just` nor an agent plugin.
For Claude Code or Codex marketplaces and Grok hooks, see the
[optional plugin guide](agent-plugin.md). Plugin builds and hook scripts use Bash and Unix
utilities. The marketplace builder also needs `jq`. On macOS, ensure `readlink -f` and
`xargs -r` are available before building from checkout. On Windows, run the hook setup and
agent together inside WSL if you want to use that Linux workflow. The `portfolio` command also
requires POSIX file locking and should run in WSL on Windows.

The wheel install and first check were exercised on Linux. The
[install smoke workflow](../.github/workflows/install-smoke.yml) covers the wheel on Linux, macOS,
and Windows PowerShell when run by GitHub Actions. Native Windows and macOS results are pending.

## Agent Index

- **Kind:** reference
- **Status:** active
- **Read when:** installing Agent Practice Sprawl or diagnosing missing prerequisites.
- **Search terms:** installation, install smoke, Windows PowerShell, macOS, Linux, mise, uv, npx, wheel, WSL
