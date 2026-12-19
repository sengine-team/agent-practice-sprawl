#!/usr/bin/env bash
create() {
  if [ ! -e "$1" ]; then
    touch "$1"
  fi
}

create_fixed() {
  set -o noclobber
  : >"$1"
}

make_dir() {
  [ -d "$1" ] || mkdir "$1"
}

make_dir_fixed() {
  mkdir -p "$1"
}

delete() {
  [ -f "$1" ] && rm "$1"
}

delete_fixed() {
  rm -f "$1"
}

replace() {
  if [[ -f "$1" ]]; then
    echo new >"$1"
  fi
}

message_only() {
  if [ ! -e "$1" ]; then
    echo missing
  fi
}

fresh_temp() {
  work=$(mktemp -d)
  [ -d "$work" ] || mkdir "$work"
}

append() {
  [ -w "$1" ] && echo more >>"$1"
}
