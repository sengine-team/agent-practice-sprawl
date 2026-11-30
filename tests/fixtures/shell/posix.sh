#!/bin/sh
# A POSIX script.
. ./lib/util.sh

say() {
	printf '%s\n' "$1"
}

say hello
