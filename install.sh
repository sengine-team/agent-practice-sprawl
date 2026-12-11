#!/bin/sh
# Install or upgrade Agent Practice Sprawl for the current user.
#
# Usage: sh ./install.sh [--host auto|all|claude|codex|grok|agy|none|<csv>] [--dry-run] [--uninstall] [--skip-cli]
#
# --host auto (the default) installs the CLI, stages the plugin, and registers
# each of claude, codex, grok and agy that is on PATH. A missing host is skipped.
# --host all requires all four before it changes anything. A comma-separated list
# such as claude,codex registers that subset and fails if one is missing.
# --host none installs the CLI and stages the plugin but registers no host.
# --cli-only and --no-register are names for --host none.
# --skip-cli leaves an existing CLI in place and only stages and registers.
# --dry-run prints the planned commands and does not change the machine.
# --uninstall removes this repo's host registrations. With auto, all or none it
# also removes the CLI and the staged plugin. It leaves Stop-hook reports and
# any other product's files alone.
# The plugin is staged under $XDG_DATA_HOME/agent-practices/agent-practice-sprawl
# (or ~/.local/share when XDG_DATA_HOME is unset). current is a symlink to a
# content-hashed build, and the previous build is kept so a live session can
# still run the hook script it already resolved.
# Exit codes: 0 done; 1 a step failed; 2 bad use.
set -eu

MARKETPLACE=agent-practice-sprawl-local
PLUGIN=agent-practice-sprawl
PLUGIN_ID=$PLUGIN@$MARKETPLACE

work=
link_tmp=

# cleanup: drop the unpublished staging directory and a half-written symlink.
# The published hash directory sits outside work, so a failure cannot delete it.
cleanup() {
	rc=$?
	trap - EXIT
	if [ -n "$work" ] && [ -d "$work" ]; then
		rm -rf -- "$work" || rc=1
	fi
	if [ -n "$link_tmp" ] && [ -e "$link_tmp" ]; then
		rm -f -- "$link_tmp" || rc=1
	fi
	exit "$rc"
}
trap 'cleanup' EXIT

die() {
	printf 'install.sh: %s\n' "$*" >&2
	exit 1
}

usage_error() {
	printf 'install.sh: %s\n' "$*" >&2
	exit 2
}

case $0 in
*/*) install_dir=${0%/*} ;;
*) install_dir=. ;;
esac
# shellcheck source=scripts/install_args.sh
. "$install_dir/scripts/install_args.sh"
# shellcheck source=scripts/install_select.sh
. "$install_dir/scripts/install_select.sh"
# shellcheck source=scripts/install_plan.sh
. "$install_dir/scripts/install_plan.sh"
# shellcheck source=scripts/install_cli.sh
. "$install_dir/scripts/install_cli.sh"
# shellcheck source=scripts/install_stage.sh
. "$install_dir/scripts/install_stage.sh"
# shellcheck source=scripts/install_hosts.sh
. "$install_dir/scripts/install_hosts.sh"

root=$(CDPATH='' cd -P "${install_dir:-/}" && pwd -P) || die 'cannot find the checkout'
data=${XDG_DATA_HOME:-$HOME/.local/share}
stage_root=$data/agent-practices/agent-practice-sprawl
current=$stage_root/current
claude_market=$current/claude
codex_market=$current/codex
claude_plugin=$claude_market/plugins/$PLUGIN
agy_plugin=$current/agy/plugins/$PLUGIN

needs_uv=0
if [ "$do_uninstall" -eq 1 ]; then
	if removes_product; then
		needs_uv=1
	fi
elif [ "$skip_cli" -eq 0 ]; then
	needs_uv=1
fi
if [ "$needs_uv" -eq 1 ]; then
	have uv || die 'install uv first (https://docs.astral.sh/uv/getting-started/installation/), then rerun this installer'
fi

resolve_hosts

if [ "$dry_run" -eq 1 ]; then
	print_plan
	exit 0
fi

if [ "$do_uninstall" -eq 1 ]; then
	each_host uninstall_host
	if removes_product; then
		remove_cli
		remove_stage
	fi
	exit 0
fi

if [ "$skip_cli" -eq 0 ]; then
	install_cli
else
	echo 'Skipped the CLI install.'
fi

stage_plugin
each_host install_host
