#!/bin/sh
# Sourced by install.sh. Do not run it directly.
# shellcheck disable=SC2154

install_cli() {
	uv tool install --reinstall --python 3.13 "$root" || die 'uv tool install failed'
	bin=$(uv tool dir --bin) || die 'uv tool dir failed'
	# uv can report a path such as ~/.local/share/../bin; resolve it to match PATH entries.
	bin=$(CDPATH='' cd -P "$bin" && pwd -P) || die "cannot open $bin"
	version=$(cat "$root/VERSION") || die 'cannot read VERSION'
	actual=$("$bin/$PLUGIN" --version) || die 'the installed CLI did not run'
	[ "$actual" = "$PLUGIN $version" ] || die "unexpected installed version: $actual"
	printf 'Installed %s in %s\n' "$actual" "$bin"
	case ":$PATH:" in
	*":$bin:"*) ;;
	*) echo 'Run uv tool update-shell and reopen your terminal to use agent-practice-sprawl on PATH.' ;;
	esac
}

remove_cli() {
	bin=$(uv tool dir --bin) || die 'uv tool dir failed'
	bin=$(CDPATH='' cd -P "$bin" && pwd -P) || die "cannot open $bin"
	if [ -x "$bin/$PLUGIN" ]; then
		uv tool uninstall "$PLUGIN" || die 'uv tool uninstall failed'
	fi
	echo "Removed the $PLUGIN command."
}
