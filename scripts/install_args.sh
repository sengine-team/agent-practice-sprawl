#!/bin/sh
# install.sh sources this file to read its arguments. Do not run it directly.

host_mode=
host_list=
dry_run=0
do_uninstall=0
skip_cli=0

# add_host TOKEN: record one --host value. auto, all and none are modes.
# claude, codex, grok and agy build a list. Mixing a mode with a list is an error.
add_host() {
	case $1 in
	auto | all | none)
		if [ "$host_mode" = "list" ]; then
			usage_error "--host $1 cannot be combined with --host $host_list"
		fi
		if [ -n "$host_mode" ] && [ "$host_mode" != "$1" ]; then
			usage_error "--host $1 cannot be combined with --host $host_mode"
		fi
		host_mode=$1
		;;
	claude | codex | grok | agy)
		if [ "$host_mode" = "auto" ] || [ "$host_mode" = "all" ] || [ "$host_mode" = "none" ]; then
			usage_error "--host $1 cannot be combined with --host $host_mode"
		fi
		host_mode=list
		case ",$host_list," in
		*",$1,"*) ;;
		*) host_list="${host_list:+$host_list,}$1" ;;
		esac
		;;
	*) usage_error "unknown host: $1" ;;
	esac
}

# take_hosts CSV: split a --host value on commas and record each token.
take_hosts() {
	rest=$1
	[ -n "$rest" ] || usage_error "--host needs a value"
	while [ -n "$rest" ]; do
		tok=${rest%%,*}
		case $rest in
		*,*) rest=${rest#*,} ;;
		*) rest= ;;
		esac
		[ -n "$tok" ] || usage_error "--host needs a value"
		add_host "$tok"
	done
}

# force_none FLAG: --cli-only and --no-register mean --host none.
force_none() {
	if [ "$host_mode" = "list" ] || [ "$host_mode" = "auto" ] || [ "$host_mode" = "all" ]; then
		usage_error "$1 cannot be combined with --host $host_mode"
	fi
	if [ "$skip_cli" -eq 1 ]; then
		usage_error "$1 cannot be combined with --skip-cli"
	fi
	host_mode=none
}

while [ "$#" -gt 0 ]; do
	case $1 in
	--host)
		[ "$#" -ge 2 ] || usage_error "--host needs a value"
		take_hosts "$2"
		shift 2
		;;
	--host=*)
		take_hosts "${1#--host=}"
		shift
		;;
	--dry-run)
		# shellcheck disable=SC2034 # install.sh reads dry_run after sourcing this file
		dry_run=1
		shift
		;;
	--uninstall)
		# shellcheck disable=SC2034 # install.sh reads do_uninstall after sourcing this file
		do_uninstall=1
		shift
		;;
	--cli-only | --no-register)
		force_none "$1"
		shift
		;;
	--skip-cli)
		if [ "$host_mode" = "none" ]; then
			usage_error "--skip-cli cannot be combined with --host none"
		fi
		skip_cli=1
		shift
		;;
	-h | --help)
		awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"
		exit 0
		;;
	*)
		usage_error "unknown argument: $1"
		;;
	esac
done

[ -n "$host_mode" ] || host_mode=auto

have() { command -v "$1" >/dev/null 2>&1; }

# path_has_dir DIR: true when physical DIR matches any PATH entry (including symlinks such as /var -> /private/var).
path_has_dir() {
	target=$1
	rest=${PATH:-}:
	while [ -n "$rest" ]; do
		entry=${rest%%:*}
		rest=${rest#*:}
		[ -n "$entry" ] || entry=.
		if [ "$entry" = "$target" ]; then
			return 0
		fi
		if [ -d "$entry" ]; then
			resolved=$(CDPATH='' cd -P -- "$entry" 2>/dev/null && pwd -P) || resolved=
			if [ "$resolved" = "$target" ]; then
				return 0
			fi
		fi
	done
	return 1
}
