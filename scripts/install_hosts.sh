#!/bin/sh
# Sourced by install.sh. Do not run it directly.
# shellcheck disable=SC2154

# marketplace_root JSON NAME FIELD: print the registered path, or nothing.
marketplace_root() {
	printf '%s\n' "$1" | jq -r --arg n "$2" "$3" || die 'cannot read the marketplace list'
}

register_claude() {
	list=$(claude plugin marketplace list --json) || die 'claude plugin marketplace list failed'
	# shellcheck disable=SC2016 # jq filter; $n is a jq variable
	registered=$(marketplace_root "$list" "$MARKETPLACE" '.[] | select(.name == $n) | .path')
	if [ "$registered" = "$claude_market" ]; then
		claude plugin marketplace update "$MARKETPLACE" || die 'claude marketplace update failed'
	else
		if [ -n "$registered" ]; then
			claude plugin marketplace remove "$MARKETPLACE" || die 'claude marketplace remove failed'
		fi
		claude plugin marketplace add "$claude_market" --scope user || die 'claude marketplace add failed'
	fi
	if ! claude plugin install "$PLUGIN_ID" --scope user; then
		claude plugin update "$PLUGIN_ID" --scope user || die "claude could not install $PLUGIN_ID"
	fi
	list=$(claude plugin list --json) || die 'claude plugin list failed'
	printf '%s\n' "$list" | jq -e --arg id "$PLUGIN_ID" \
		'(if type == "array" then . else [] end) | any(.[]; .id == $id)' >/dev/null ||
		die "claude plugin list is missing $PLUGIN_ID"
	echo 'Registered the Claude Code plugin. Restart Claude Code sessions to load it.'
}

register_codex() {
	list=$(codex plugin marketplace list --json) || die 'codex plugin marketplace list failed'
	# shellcheck disable=SC2016 # jq filter; $n is a jq variable
	registered=$(marketplace_root "$list" "$MARKETPLACE" \
		'[.. | objects | select(.name? == $n) | .root] | first // empty')
	if [ "$registered" != "$codex_market" ]; then
		if [ -n "$registered" ]; then
			codex plugin marketplace remove "$MARKETPLACE" || die 'codex marketplace remove failed'
		fi
		codex plugin marketplace add "$codex_market" || die 'codex marketplace add failed'
	fi
	codex plugin add "$PLUGIN_ID" || die "codex could not install $PLUGIN_ID"
	if [ -f "$codex_market/plugins/$PLUGIN/hooks/codex/hooks.json" ]; then
		trust_codex_hooks
	fi
	list=$(codex plugin list --json) || die 'codex plugin list failed'
	printf '%s\n' "$list" | jq -e --arg id "$PLUGIN_ID" --arg n "$PLUGIN" \
		'(if type == "array" then . elif type == "object" then ((.installed | if type == "array" then . else [] end) + (.plugins | if type == "array" then . else [] end)) else [] end) | any(.[]; .pluginId == $id or .id == $id or .name == $n)' >/dev/null ||
		die "codex plugin list is missing $PLUGIN_ID"
	echo 'Registered the Codex plugin. Restart Codex sessions to load it.'
}

# trust_codex_hooks: re-trust the plugin's Codex hooks, whose hash changes when the staged bytes change.
trust_codex_hooks() {
	if have agent-ops && agent-ops trust-codex-hooks --help 2>/dev/null | grep -q -- '--plugin'; then
		agent-ops trust-codex-hooks --plugin "$PLUGIN_ID" || die "agent-ops could not trust the $PLUGIN_ID Codex hooks"
	else
		echo "Warning: agent-ops is missing or its trust-codex-hooks lacks --plugin; new Codex sessions may ask to review the $PLUGIN_ID hooks." >&2
	fi
}

# grok_ids JSON: one repo_key per matching plugin entry.
grok_ids() {
	printf '%s\n' "$1" | jq -r --arg n "$PLUGIN" '
		(if type == "array" then .
			elif (.plugins | type) == "array" then .plugins
			else [] end)
		| [ .[] | select(.name == $n) | (.repo_key // .name) | select(. != null and . != "") ]
		| unique | .[]
	' || die 'cannot read the Grok plugin list'
}

uninstall_grok_entries() {
	list=$(grok plugin list --json) || die 'grok plugin list failed'
	ids=$(grok_ids "$list") || die 'cannot read the Grok plugin list'
	[ -n "$ids" ] || return 0
	# shellcheck disable=SC2086 # ids are repo keys, one per line, with no spaces
	old_ifs=$IFS
	IFS='
'
	set -f
	for id in $ids; do
		[ -n "$id" ] || continue
		grok plugin uninstall --confirm "$id" || die "grok could not uninstall $id"
	done
	set +f
	IFS=$old_ifs
}

register_grok() {
	uninstall_grok_entries
	grok plugin install "$claude_plugin" --trust || die 'grok plugin install failed'
	bash "$claude_plugin/hooks/grok/install_grok_hooks.sh" || die 'grok hook install failed'
	echo 'Registered the Grok plugin and hooks. Start a new Grok session or run /hooks reload.'
}

register_agy() {
	agy plugin install "$agy_plugin" || die 'agy plugin install failed'
	echo 'Registered the Antigravity (agy) plugin.'
}

install_host() {
	case $h in
	claude) register_claude ;;
	codex) register_codex ;;
	grok) register_grok ;;
	agy) register_agy ;;
	*) die "internal error: unknown host $h" ;;
	esac
}

unregister_claude() {
	list=$(claude plugin marketplace list --json) || die 'claude plugin marketplace list failed'
	# shellcheck disable=SC2016 # jq filter; $n is a jq variable
	registered=$(marketplace_root "$list" "$MARKETPLACE" '.[] | select(.name == $n) | .path')
	[ -n "$registered" ] || return 0
	claude plugin uninstall "$PLUGIN_ID" --scope user || die "claude could not uninstall $PLUGIN_ID"
	claude plugin marketplace remove "$MARKETPLACE" || die 'claude marketplace remove failed'
	echo 'Removed the Claude Code plugin.'
}

unregister_codex() {
	list=$(codex plugin marketplace list --json) || die 'codex plugin marketplace list failed'
	# shellcheck disable=SC2016 # jq filter; $n is a jq variable
	registered=$(marketplace_root "$list" "$MARKETPLACE" \
		'[.. | objects | select(.name? == $n) | .root] | first // empty')
	[ -n "$registered" ] || return 0
	codex plugin remove "$PLUGIN_ID" || die "codex could not remove $PLUGIN_ID"
	codex plugin marketplace remove "$MARKETPLACE" || die 'codex marketplace remove failed'
	echo 'Removed the Codex plugin.'
}

unregister_grok() {
	uninstall_grok_entries
	bash "$root/hooks/grok/install_grok_hooks.sh" --uninstall || die 'grok hook uninstall failed'
	echo 'Removed the Grok plugin and hooks.'
}

unregister_agy() {
	agy plugin uninstall "$PLUGIN" || die 'agy plugin uninstall failed'
	echo 'Removed the Antigravity (agy) plugin.'
}

uninstall_host() {
	case $h in
	claude) unregister_claude ;;
	codex) unregister_codex ;;
	grok) unregister_grok ;;
	agy) unregister_agy ;;
	*) die "internal error: unknown host $h" ;;
	esac
}
