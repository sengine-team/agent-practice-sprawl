#!/bin/sh
# Sourced by install.sh. Do not run it directly.
# shellcheck disable=SC2154

# content_hash DIR: 16 hex chars over the sorted file hashes.
content_hash() {
	sum=$(
		cd "$1" || exit 1
		find . -type f -print | LC_ALL=C sort | xargs -d '\n' sha256sum | sha256sum
	) || return 1
	printf '%s\n' "$sum" | awk '{ print substr($1, 1, 16) }'
}

# publish_tree DIR: move a finished build to its content hash and point current
# at it. The previous hash directory stays, so a session that already resolved
# a hook script can still execute it.
publish_tree() {
	hash=$(content_hash "$1") || die 'cannot hash the staged plugin'
	[ -n "$hash" ] || die 'cannot hash the staged plugin'
	mkdir -p -- "$stage_root/builds" || die 'cannot create the plugin stage'
	target=$stage_root/builds/$hash
	if mv -T -- "$1" "$target" 2>/dev/null; then
		:
	elif [ -d "$target" ]; then
		rm -rf -- "$1"
	else
		die "cannot publish $target"
	fi
	prev=
	if [ -L "$current" ]; then
		prev=$(readlink -- "$current" 2>/dev/null) || prev=
		case $prev in
		builds/*) prev=${prev#builds/} ;;
		*) prev= ;;
		esac
	fi
	link_tmp=$stage_root/current.new
	rm -f -- "$link_tmp"
	ln -s "builds/$hash" "$link_tmp" || die 'cannot create the current link'
	mv -Tf -- "$link_tmp" "$current" || die 'cannot update the current link'
	for dir in "$stage_root/builds"/*; do
		[ -d "$dir" ] || continue
		name=${dir##*/}
		if [ "$name" = "$hash" ]; then
			continue
		fi
		if [ -n "$prev" ] && [ "$name" = "$prev" ]; then
			continue
		fi
		rm -rf -- "$dir"
	done
}

stage_plugin() {
	have bash || die 'bash is required to build the plugin'
	have jq || die 'jq is required to build the plugin'
	have python3 || die 'python3 is required to build the plugin'
	have sha256sum || die 'sha256sum is required to stage the plugin'
	mkdir -p -- "$stage_root" || die 'cannot create the plugin stage'
	work=$(mktemp -d "$stage_root/.staging.XXXXXX") || die 'cannot stage the plugin'
	bash "$root/scripts/build-plugin" --out "$work/tree" >/dev/null || die "plugin build into $stage_root failed"
	publish_tree "$work/tree"
	rm -rf -- "$work"
	work=
	printf 'Built the plugin in %s\n' "$current"
}

remove_stage() {
	rm -rf -- "$stage_root"
	rm -rf -- "${data:?}/${PLUGIN:?}"
	echo "Removed the staged plugin in $stage_root."
}
