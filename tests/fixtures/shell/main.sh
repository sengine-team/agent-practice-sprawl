#!/usr/bin/env bash
# Entry script for the shell scanner tests.
set -euo pipefail
HERE=$(dirname "$0")
NAME=util

. lib/greet.sh
# shellcheck source=lib/util.sh
source "$HERE/lib/util.sh"
source "$HERE/lib/$NAME.sh"

greet_user "world"
