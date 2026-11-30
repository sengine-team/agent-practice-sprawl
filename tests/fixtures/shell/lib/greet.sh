#!/usr/bin/env bash
# Greeting helpers, café edition.

# Print a greeting.
# Usage: greet_user NAME
greet_user() {
	echo "rm -rf is not called here" # neither is curl
	local stamp
	stamp=$(date +%s)
	printf '%s %s\n' "$1" "$stamp"
}

function greet_twice {
	greet_user "$1"
	greet_user "$1"
}
