#!/usr/bin/env bash
# Fixture for test_function_smells: lizard 1.26.1 parses Bash functions.
set -euo pipefail

read_approval() {
	local file=$1 line
	if [[ -r $file ]]; then
		while IFS= read -r line; do
			case $line in
			approved=*)
				if [[ $line == approved=yes ]]; then
					return 0
				fi
				;;
			esac
		done <"$file"
	fi
	return 1
}

apply() {
	if read_approval "$1" && [[ -n ${2:-} ]]; then
		echo "upgrading to $2"
	fi
}
