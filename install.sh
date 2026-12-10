#!/bin/sh
# Install or upgrade Agent Practice Sprawl for the current user.
#
# Usage: sh ./install.sh [--cli-only] [--no-register]
#
# 1. Installs the agent-practice-sprawl CLI with uv and checks its version.
# 2. Builds the agent plugin into DATA/agent-practice-sprawl/plugin, where
#    DATA is $XDG_DATA_HOME or ~/.local/share. The copy has no link to this
#    checkout, so the checkout can move or be deleted afterwards.
# 3. Registers that copy with each agent found on PATH: the
#    agent-practice-sprawl-local marketplace in Claude Code and Codex, and the
#    Grok hook file.
# Rerun from a newer checkout to upgrade. The plugin path stays the same.
#   --cli-only     install only the CLI
#   --no-register  build the plugin copy but leave agent settings alone
# Exit codes: 0 installed; 1 a step failed; 2 bad use.
set -eu

MARKETPLACE=agent-practice-sprawl-local
PLUGIN_ID=agent-practice-sprawl@$MARKETPLACE

die() {
	printf 'install.sh: %s\n' "$*" >&2
	exit 1
}

cli_only=0
register=1
for arg in "$@"; do
	case $arg in
	--cli-only) cli_only=1 ;;
	--no-register) register=0 ;;
	-h | --help)
		sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
		exit 0
		;;
	*)
		printf 'install.sh: unknown argument: %s\n' "$arg" >&2
		exit 2
		;;
	esac
done

have() { command -v "$1" >/dev/null 2>&1; }

have uv || die 'install uv first (https://docs.astral.sh/uv/getting-started/installation/), then rerun this installer'
root=$(CDPATH='' cd -P "$(dirname "$0")" && pwd -P) || die 'cannot find the checkout'
version=$(cat "$root/VERSION") || die 'cannot read VERSION'

uv tool install --reinstall --python 3.13 "$root" || die 'uv tool install failed'
bin=$(uv tool dir --bin) || die 'uv tool dir failed'
# uv can report a path such as ~/.local/share/../bin; resolve it to match PATH entries.
bin=$(CDPATH='' cd -P "$bin" && pwd -P) || die "cannot open $bin"
actual=$("$bin/agent-practice-sprawl" --version) || die 'the installed CLI did not run'
[ "$actual" = "agent-practice-sprawl $version" ] || die "unexpected installed version: $actual"
printf 'Installed %s in %s\n' "$actual" "$bin"
case ":$PATH:" in
*":$bin:"*) ;;
*) echo 'Run uv tool update-shell and reopen your terminal to use agent-practice-sprawl on PATH.' ;;
esac
[ "$cli_only" -eq 0 ] || exit 0

have bash || die 'bash is required to build the plugin'
have jq || die 'jq is required to build the plugin'
data=${XDG_DATA_HOME:-$HOME/.local/share}
dest=$data/agent-practice-sprawl/plugin
bash "$root/scripts/build-plugin" --out "$dest" >/dev/null || die "plugin build into $dest failed"
printf 'Built the plugin in %s\n' "$dest"
[ "$register" -eq 1 ] || exit 0

# register_claude: point the Claude marketplace at the plugin copy and install it.
register_claude() {
	list=$(claude plugin marketplace list --json) || die 'claude plugin marketplace list failed'
	current=$(printf '%s\n' "$list" | jq -r --arg n "$MARKETPLACE" '.[] | select(.name == $n) | .path') ||
		die 'cannot read the Claude marketplace list'
	if [ "$current" = "$dest/claude" ]; then
		claude plugin marketplace update "$MARKETPLACE" || die 'claude marketplace update failed'
	else
		if [ -n "$current" ]; then
			claude plugin marketplace remove "$MARKETPLACE" || die 'claude marketplace remove failed'
		fi
		claude plugin marketplace add "$dest/claude" || die 'claude marketplace add failed'
	fi
	claude plugin install "$PLUGIN_ID" || claude plugin update "$PLUGIN_ID" ||
		die "claude could not install $PLUGIN_ID"
	echo 'Registered the Claude Code plugin. Restart Claude Code sessions to load it.'
}

# register_codex: point the Codex marketplace at the plugin copy and install it.
register_codex() {
	list=$(codex plugin marketplace list --json) || die 'codex plugin marketplace list failed'
	current=$(printf '%s\n' "$list" | jq -r --arg n "$MARKETPLACE" \
		'[.. | objects | select(.name? == $n) | .root] | first // empty') ||
		die 'cannot read the Codex marketplace list'
	if [ "$current" != "$dest/codex" ]; then
		if [ -n "$current" ]; then
			codex plugin marketplace remove "$MARKETPLACE" || die 'codex marketplace remove failed'
		fi
		codex plugin marketplace add "$dest/codex" || die 'codex marketplace add failed'
	fi
	codex plugin add "$PLUGIN_ID" || die "codex could not install $PLUGIN_ID"
	trust_codex_hooks
	echo 'Registered the Codex plugin. Restart Codex sessions to load it.'
}

# trust_codex_hooks: re-trust the plugin's Codex hooks, whose hash changes on every install.
trust_codex_hooks() {
	if have agent-ops && agent-ops trust-codex-hooks --help 2>/dev/null | grep -q -- '--plugin'; then
		agent-ops trust-codex-hooks --plugin "$PLUGIN_ID" || die "agent-ops could not trust the $PLUGIN_ID Codex hooks"
	else
		echo "Warning: agent-ops is missing or its trust-codex-hooks lacks --plugin; new Codex sessions may ask to review the $PLUGIN_ID hooks." >&2
	fi
}

if have claude; then register_claude; else echo 'Skipped Claude Code: claude is not on PATH.'; fi
if have codex; then register_codex; else echo 'Skipped Codex: codex is not on PATH.'; fi
if have grok; then
	bash "$dest/claude/plugins/agent-practice-sprawl/hooks/grok/install_grok_hooks.sh" ||
		die 'grok hook install failed'
	echo 'Registered the Grok hooks. Start a new Grok session or run /hooks reload.'
else
	echo 'Skipped Grok: grok is not on PATH.'
fi
if have agy; then
	agy plugin install "$dest/agy/plugins/agent-practice-sprawl" ||
		die 'agy plugin install failed'
	echo 'Registered the Antigravity (agy) plugin.'
else
	echo 'Skipped Antigravity (agy): agy is not on PATH.'
fi
