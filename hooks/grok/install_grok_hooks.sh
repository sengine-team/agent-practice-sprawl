#!/usr/bin/env bash
# This file belongs to the agent-practice-sprawl repo. Edit it here. Do not regenerate it with make hooks.
# The standalone script is not a generated file.
# install_grok_hooks.sh — install agent-practice-sprawl into ~/.grok/hooks/ (global, always trusted)
#
#   install_grok_hooks.sh [--plugin-root PATH] [--hooks-dir PATH] [--uninstall]
#
# Coexists with peon (~/.grok/hooks/peon-bridge.json). Does not touch Claude
# settings or plugin_hooks. After install, start a new Grok session or /hooks reload.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
plugin_root="$(cd "$here/../.." && pwd)"
hooks_dir="${GROK_HOME:-$HOME/.grok}/hooks"
uninstall=0
name="agent-practice-sprawl-gate.json"
legacy_name="sprawl-gate.json"

while [[ $# -gt 0 ]]; do
	case "$1" in
	--plugin-root)
		plugin_root="$(cd "$2" && pwd)"
		shift 2
		;;
	--hooks-dir)
		hooks_dir="$2"
		shift 2
		;;
	--uninstall)
		uninstall=1
		shift
		;;
	-h | --help)
		sed -n '5,10p' "$0"
		exit 0
		;;
	*)
		echo "unknown arg: $1" >&2
		exit 2
		;;
	esac
done

template="$here/agent-practice-sprawl-gate.json"
target="$hooks_dir/$name"
legacy_target="$hooks_dir/$legacy_name"
[[ -f "$template" ]] || {
	echo "missing $template" >&2
	exit 1
}

if [[ "$uninstall" -eq 1 ]]; then
	rm -f -- "$target" "$legacy_target"
	echo "uninstalled $target"
	exit 0
fi

mkdir -p "$hooks_dir"
# Refuse to clobber peon file if misconfigured
if [[ "$(basename "$target")" == "peon-bridge.json" ]]; then
	echo "refusing to overwrite peon-bridge.json" >&2
	exit 1
fi

# Quote the root only inside a command string. --plugin-root changes the
# substituted path, not which renderer runs: the copy next to this script does.
renderer="$here/../../scripts/lib/agent_practice_sprawl/install_gate.py"
[[ -f "$renderer" ]] || {
	echo "missing $renderer" >&2
	exit 1
}
if command -v cygpath >/dev/null 2>&1; then
	plugin_root="$(cygpath -m "$plugin_root")"
fi
python3 -I "$renderer" "$plugin_root" "$template" "$target"
if [[ -e "$legacy_target" || -L "$legacy_target" ]]; then
	rm -f -- "$legacy_target"
	echo "removed legacy $legacy_target"
fi
