#!/bin/sh

cli_only=0
register=1
# install.sh reads these flags after sourcing this file.
# shellcheck disable=SC2034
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
