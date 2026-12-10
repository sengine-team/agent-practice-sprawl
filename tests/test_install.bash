#!/usr/bin/env bash
# Behavioral checks for install.sh, with stub uv, claude, codex, grok and agent-ops commands.
# Runs the installer under dash and busybox ash when they are present.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
version="$(tr -d '[:space:]' <"$root/VERSION")"
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT

fail() {
	printf 'test_install: %s\n' "$*" >&2
	exit 1
}

# make_stubs DIR: write logging stubs for uv, claude, codex, grok and agent-ops into DIR/stubs.
make_stubs() {
	local dir="$1" stubs="$1/stubs"
	mkdir -p "$stubs" "$dir/uvbin"
	cat >"$stubs/uv" <<EOF
#!/bin/sh
echo "uv \$*" >>"$dir/log"
case "\$1 \$2" in
"tool install") printf '#!/bin/sh\necho "agent-practice-sprawl $version"\n' >"$dir/uvbin/agent-practice-sprawl"
	chmod +x "$dir/uvbin/agent-practice-sprawl" ;;
"tool dir") echo "$dir/stubs/../uvbin" ;;
esac
EOF
	# The claude stub keeps the registered marketplace path in DIR/claude-path.
	cat >"$stubs/claude" <<EOF
#!/bin/sh
echo "claude \$*" >>"$dir/log"
case "\$*" in
"plugin marketplace list --json")
	if [ -s "$dir/claude-path" ]; then
		printf '[{"name":"agent-practice-sprawl-local","path":"%s"}]\n' "\$(cat "$dir/claude-path")"
	else echo '[]'; fi ;;
"plugin marketplace add "*) printf '%s' "\$4" >"$dir/claude-path" ;;
"plugin marketplace remove "*) : >"$dir/claude-path" ;;
esac
EOF
	cat >"$stubs/codex" <<EOF
#!/bin/sh
echo "codex \$*" >>"$dir/log"
case "\$*" in
"plugin marketplace list --json")
	if [ -s "$dir/codex-path" ]; then
		printf '{"marketplaces":[{"name":"agent-practice-sprawl-local","root":"%s"}]}\n' "\$(cat "$dir/codex-path")"
	else echo '{"marketplaces":[]}'; fi ;;
"plugin marketplace add "*) printf '%s' "\$4" >"$dir/codex-path" ;;
"plugin marketplace remove "*) : >"$dir/codex-path" ;;
esac
EOF
	printf '#!/bin/sh\necho "grok $*" >>"%s/log"\n' "$dir" >"$stubs/grok"
	# DIR/agent-ops-mode picks the agent-ops stub's behavior: new (default), old (no --plugin) or fail.
	cat >"$stubs/agent-ops" <<EOF
#!/bin/sh
mode=\$(cat "$dir/agent-ops-mode" 2>/dev/null || echo new)
case "\$*" in
"trust-codex-hooks --help")
	if [ "\$mode" = old ]; then echo 'usage: agent-ops trust-codex-hooks [-h] [--dry-run]'
	else echo 'usage: agent-ops trust-codex-hooks [-h] [--plugin PLUGIN] [--dry-run]'; fi ;;
*)
	echo "agent-ops \$*" >>"$dir/log"
	[ "\$mode" != fail ] ;;
esac
EOF
	chmod +x "$stubs"/*
}

# run_install DIR SHELL [ARGS...]: run install.sh with DIR as HOME and the stubs first on PATH.
# SHELL may be two words, such as "busybox ash".
run_install() {
	local dir="$1" shell
	read -r -a shell <<<"$2"
	shift 2
	HOME="$dir/home" XDG_DATA_HOME="$dir/data" GROK_HOME="$dir/grok" \
		PATH="$dir/stubs:$dir/uvbin:$PATH" "${shell[@]}" "$root/install.sh" "$@" >"$dir/out" 2>&1
}

shells=()
for candidate in dash "busybox ash"; do
	if command -v "${candidate%% *}" >/dev/null 2>&1; then shells+=("$candidate"); fi
done
[ "${#shells[@]}" -gt 0 ] || fail 'neither dash nor busybox is installed'

for shell in "${shells[@]}"; do
	name="${shell// /-}"
	dir="$tmp/$name"
	make_stubs "$dir"
	plugin="$dir/data/agent-practice-sprawl/plugin"
	runner() { run_install "$dir" "$shell" "$@"; }

	# An earlier install registered another path: the first run replaces it.
	printf '%s' /old/claude >"$dir/claude-path"
	printf '%s' /old/codex >"$dir/codex-path"
	runner || fail "$shell: first install failed: $(cat "$dir/out")"
	if grep -q 'update-shell' "$dir/out"; then fail "$shell: PATH warning for a bin folder already on PATH"; fi
	test -f "$plugin/claude/plugins/agent-practice-sprawl/.claude-plugin/plugin.json" ||
		fail "$shell: no Claude plugin copy"
	test -f "$plugin/codex/.agents/plugins/marketplace.json" || fail "$shell: no Codex marketplace"
	test "$(cat "$dir/claude-path")" = "$plugin/claude" || fail "$shell: Claude path not updated"
	test "$(cat "$dir/codex-path")" = "$plugin/codex" || fail "$shell: Codex path not updated"
	grep -qx 'claude plugin marketplace remove agent-practice-sprawl-local' "$dir/log" ||
		fail "$shell: old Claude marketplace kept"
	grep -qx 'claude plugin install agent-practice-sprawl@agent-practice-sprawl-local' "$dir/log" ||
		fail "$shell: Claude plugin not installed"
	grep -qx 'codex plugin add agent-practice-sprawl@agent-practice-sprawl-local' "$dir/log" ||
		fail "$shell: Codex plugin not installed"
	grep -qx 'agent-ops trust-codex-hooks --plugin agent-practice-sprawl@agent-practice-sprawl-local' "$dir/log" ||
		fail "$shell: Codex hooks not trusted"
	grep -q "$plugin/claude/plugins/agent-practice-sprawl/hooks/common/stop_hook.py" \
		"$dir/grok/hooks/agent-practice-sprawl-gate.json" || fail "$shell: Grok hooks do not use the copy"
	if grep -rq -- "$root" "$dir/grok/hooks"; then fail "$shell: Grok hooks point at the checkout"; fi

	# A rerun keeps the same registration and only refreshes it.
	: >"$dir/log"
	runner || fail "$shell: rerun failed: $(cat "$dir/out")"
	grep -qx 'claude plugin marketplace update agent-practice-sprawl-local' "$dir/log" ||
		fail "$shell: rerun did not refresh the Claude marketplace"
	if grep -q 'marketplace remove\|marketplace add' "$dir/log"; then
		fail "$shell: rerun re-registered a marketplace"
	fi

	# An older agent-ops without --plugin only warns; a failing trust fails the install.
	echo old >"$dir/agent-ops-mode"
	: >"$dir/log"
	runner || fail "$shell: install with an older agent-ops failed: $(cat "$dir/out")"
	grep -q '^Warning: agent-ops' "$dir/out" || fail "$shell: no warning for an older agent-ops"
	if grep -q '^agent-ops' "$dir/log"; then fail "$shell: ran an older agent-ops"; fi
	echo fail >"$dir/agent-ops-mode"
	set +e
	runner
	status=$?
	set -e
	test "$status" -eq 1 || fail "$shell: failed hook trust exited $status"
	grep -q 'could not trust' "$dir/out" || fail "$shell: no error for failed hook trust"
	rm -f -- "$dir/agent-ops-mode"

	# --no-register builds the copy and leaves the agents alone.
	: >"$dir/log"
	runner --no-register || fail "$shell: --no-register failed"
	if grep -q '^claude\|^codex\|^agent-ops' "$dir/log"; then fail "$shell: --no-register touched an agent"; fi

	# --cli-only stops after the CLI, and a bad argument exits 2.
	rm -rf -- "$plugin"
	runner --cli-only || fail "$shell: --cli-only failed"
	test ! -e "$plugin" || fail "$shell: --cli-only built the plugin"
	set +e
	runner --bogus
	status=$?
	set -e
	test "$status" -eq 2 || fail "$shell: bad argument exited $status"
	printf 'install.sh passed under %s\n' "$shell"
done
