#!/bin/sh
# Sourced by install.sh. Do not run it directly.
# shellcheck disable=SC2154

plan_host() {
	case $h in
	claude)
		echo "dry-run: claude plugin marketplace list --json"
		echo "dry-run: claude plugin marketplace add $claude_market --scope user"
		echo "dry-run: claude plugin install $PLUGIN_ID --scope user"
		echo "dry-run: claude plugin list --json"
		;;
	codex)
		echo "dry-run: codex plugin marketplace list --json"
		echo "dry-run: codex plugin marketplace add $codex_market"
		echo "dry-run: codex plugin add $PLUGIN_ID"
		echo "dry-run: agent-ops trust-codex-hooks --plugin $PLUGIN_ID"
		echo "dry-run: codex plugin list --json"
		;;
	grok)
		echo "dry-run: grok plugin list --json"
		echo "dry-run: grok plugin uninstall --confirm <repo_key>"
		echo "dry-run: grok plugin install $claude_plugin --trust"
		echo "dry-run: bash $claude_plugin/hooks/grok/install_grok_hooks.sh"
		;;
	agy)
		echo "dry-run: agy plugin install $agy_plugin"
		;;
	*) die "internal error: unknown host $h" ;;
	esac
}

plan_uninstall_host() {
	case $h in
	claude)
		echo "dry-run: claude plugin uninstall $PLUGIN_ID --scope user"
		echo "dry-run: claude plugin marketplace remove $MARKETPLACE"
		;;
	codex)
		echo "dry-run: codex plugin remove $PLUGIN_ID"
		echo "dry-run: codex plugin marketplace remove $MARKETPLACE"
		;;
	grok)
		echo "dry-run: grok plugin list --json"
		echo "dry-run: grok plugin uninstall --confirm <repo_key>"
		echo "dry-run: bash $root/hooks/grok/install_grok_hooks.sh --uninstall"
		;;
	agy)
		echo "dry-run: agy plugin uninstall $PLUGIN"
		;;
	*) die "internal error: unknown host $h" ;;
	esac
}

print_plan() {
	if [ "$do_uninstall" -eq 1 ]; then
		each_host plan_uninstall_host
		if removes_product; then
			echo "dry-run: uv tool uninstall $PLUGIN"
			echo "dry-run: rm -rf $stage_root"
			echo "dry-run: rm -rf $data/$PLUGIN"
		fi
		return 0
	fi
	if [ "$skip_cli" -eq 0 ]; then
		echo "dry-run: uv tool install --reinstall --python 3.13 $root"
	fi
	echo "dry-run: $root/scripts/build-plugin --out $current"
	each_host plan_host
}
