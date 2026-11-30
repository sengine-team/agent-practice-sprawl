#!/bin/sh
set -eu

if ! command -v uv >/dev/null 2>&1; then
	echo 'Install uv first (https://docs.astral.sh/uv/getting-started/installation/), then rerun this installer.' >&2
	exit 1
fi
root=$(CDPATH='' cd -P "$(dirname "$0")" && pwd -P)
version=$(cat "$root/VERSION")
uv tool install --reinstall --python 3.13 "$root"
bin=$(uv tool dir --bin)
actual=$("$bin/agent-practice-sprawl" --version)
if [ "$actual" != "agent-practice-sprawl $version" ]; then
	echo "Unexpected installed version: $actual" >&2
	exit 1
fi
printf 'Installed %s in %s\n' "$actual" "$bin"
case ":$PATH:" in
*":$bin:"*) ;;
*) echo 'Run uv tool update-shell and reopen your terminal to use agent-practice-sprawl on PATH.' ;;
esac
