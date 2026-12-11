#!/bin/sh
# Sourced by install.sh. Do not run it directly.
# shellcheck disable=SC2154

# skip_host NAME: one line for a host --host auto did not find.
skip_host() {
	case $1 in
	claude) echo 'Skipped Claude Code: claude is not on PATH.' ;;
	codex) echo 'Skipped Codex: codex is not on PATH.' ;;
	grok) echo 'Skipped Grok: grok is not on PATH.' ;;
	agy) echo 'Skipped Antigravity (agy): agy is not on PATH.' ;;
	*) die "internal error: unknown host $1" ;;
	esac
}

# append_host NAME: add NAME to host_list.
append_host() {
	host_list="${host_list:+$host_list,}$1"
}

# resolve_hosts: set host_list to the hosts this run will touch.
# auto keeps the ones on PATH. all and a named list fail before any change
# when a requested command is missing.
resolve_hosts() {
	missing=
	case $host_mode in
	none)
		host_list=
		;;
	all)
		host_list=claude,codex,grok,agy
		;;
	list) ;;
	auto)
		host_list=
		rest=claude,codex,grok,agy
		while [ -n "$rest" ]; do
			h=${rest%%,*}
			case $rest in
			*,*) rest=${rest#*,} ;;
			*) rest= ;;
			esac
			if have "$h"; then
				append_host "$h"
			else
				skip_host "$h"
			fi
		done
		return 0
		;;
	*) die "internal error: unknown host mode $host_mode" ;;
	esac
	rest=$host_list
	while [ -n "$rest" ]; do
		h=${rest%%,*}
		case $rest in
		*,*) rest=${rest#*,} ;;
		*) rest= ;;
		esac
		have "$h" || missing="${missing:+$missing }$h"
	done
	[ -z "$missing" ] || die "missing host commands: $missing"
}

# each_host: run the next function once per selected host, with h set.
each_host() {
	action=$1
	rest=$host_list
	while [ -n "$rest" ]; do
		h=${rest%%,*}
		case $rest in
		*,*) rest=${rest#*,} ;;
		*) rest= ;;
		esac
		"$action"
	done
}

# removes_product: full uninstall also removes the CLI and the staged tree.
removes_product() {
	case $host_mode in
	none | auto | all) return 0 ;;
	*) return 1 ;;
	esac
}
