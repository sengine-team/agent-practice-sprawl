#!/usr/bin/env bash
# Behavioral checks for install.sh, with stub uv, claude, codex, grok, agy and agent-ops commands.
# Runs the installer under dash and busybox ash when they are present.
# Host stubs come first on PATH, and the rest of PATH is only /usr/bin:/bin plus
# jq, python3 and just, so a run cannot register a plugin with a real host CLI.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
version="$(tr -d '[:space:]' <"$root/VERSION")"
tmp="$(mktemp -d)"
trap 'rm -rf -- "$tmp"' EXIT

fail() {
	printf 'test_install: %s\n' "$*" >&2
	exit 1
}

# real_bin TOOL: print a TOOL that runs without mise or /usr/bin on PATH.
# A mise shim only works while mise can fall back to /usr/bin, so ask mise
# for its binary first, then take the first TOOL outside the shims dir.
real_bin() {
	local tool="$1" found dir
	if found="$(mise which "$tool" 2>/dev/null)" && [[ -x "$found" ]]; then
		printf '%s\n' "$found"
		return 0
	fi
	local -a dirs
	IFS=: read -ra dirs <<<"$PATH"
	for dir in "${dirs[@]}"; do
		[[ "$dir" == */mise/shims ]] && continue
		if [[ -x "$dir/$tool" ]]; then
			printf '%s\n' "$dir/$tool"
			return 0
		fi
	done
	echo "no $tool outside the mise shims dir" >&2
	return 1
}

# make_stubs DIR: write logging stubs for uv, claude, codex, grok, agy and agent-ops into DIR/stubs.
make_stubs() {
	local dir="$1" stubs="$1/stubs"
	mkdir -p "$stubs" "$dir/uvbin" "$dir/bins"
	local tool
	# Only these real commands are visible. Host CLIs in /usr/bin stay hidden
	# so a missing stub cannot fall through to the machine's own agy or grok.
	for tool in sh bash sha256sum xargs awk mv ln mktemp find sort chmod cp rm cat tr readlink sed grep ls mkdir dirname basename; do
		ln -s "$(command -v "$tool")" "$dir/bins/$tool"
	done
	# The mise shim for jq fails when mise itself is off PATH.
	ln -s /usr/bin/jq "$dir/bins/jq"
	ln -s "$(real_bin python3)" "$dir/bins/python3"
	ln -s "$(real_bin just)" "$dir/bins/just"
	cat >"$stubs/uv" <<EOF
#!/bin/sh
echo "uv \$*" >>"$dir/log"
case "\$1 \$2" in
"tool install") printf '#!/bin/sh\necho "agent-practice-sprawl $version"\n' >"$dir/uvbin/agent-practice-sprawl"
	chmod +x "$dir/uvbin/agent-practice-sprawl" ;;
"tool uninstall") rm -f "$dir/uvbin/agent-practice-sprawl" ;;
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
"plugin list --json")
	if [ -s "$dir/claude-installed" ]; then
		echo '[{"id":"agent-practice-sprawl@agent-practice-sprawl-local"}]'
	else echo '[]'; fi ;;
"plugin install "*) echo 1 >"$dir/claude-installed" ;;
"plugin update "*) echo 1 >"$dir/claude-installed" ;;
"plugin uninstall "*) : >"$dir/claude-installed" ;;
esac
EOF
	cat >"$stubs/codex" <<EOF
#!/bin/sh
echo "codex \$*" >>"$dir/log"
shape=\$(cat "$dir/codex-list-shape" 2>/dev/null || echo installed)
case "\$*" in
"plugin marketplace list --json")
	if [ -s "$dir/codex-path" ]; then
		printf '{"marketplaces":[{"name":"agent-practice-sprawl-local","root":"%s"}]}\n' "\$(cat "$dir/codex-path")"
	else echo '{"marketplaces":[]}'; fi ;;
"plugin marketplace add "*) printf '%s' "\$4" >"$dir/codex-path" ;;
"plugin marketplace remove "*) : >"$dir/codex-path" ;;
"plugin list --json")
	item='{"pluginId":"agent-practice-sprawl@agent-practice-sprawl-local","name":"agent-practice-sprawl"}'
	if [ -s "$dir/codex-installed" ]; then
		case "\$shape" in
		installed) printf '{"installed":[%s],"available":[]}\n' "\$item" ;;
		plugins) printf '{"plugins":[%s]}\n' "\$item" ;;
		array) printf '[%s]\n' "\$item" ;;
		available-only) printf '{"installed":[],"available":[%s]}\n' "\$item" ;;
		esac
	else echo '{"installed":[],"available":[]}'; fi ;;
"plugin add "*) echo 1 >"$dir/codex-installed" ;;
"plugin remove "*) : >"$dir/codex-installed" ;;
esac
EOF
	cat >"$stubs/grok" <<EOF
#!/bin/sh
echo "grok \$*" >>"$dir/log"
plugins="$dir/grok-plugins.json"
[ -f "\$plugins" ] || echo '[]' >"\$plugins"
case "\$1 \$2" in
"plugin list") cat "\$plugins" ;;
"plugin uninstall")
	jq -e --arg n "\$4" 'any(.[]; .name == \$n)' "\$plugins" >/dev/null ||
		{ printf 'Error: Plugin "%s" not found.\n' "\$4" >&2; exit 1; }
	jq --arg n "\$4" 'map(select(.name != \$n))' "\$plugins" >"\$plugins.tmp"
	mv "\$plugins.tmp" "\$plugins" ;;
"plugin install")
	jq --arg p "\$3" '. + [{"name":"agent-practice-sprawl","repo_key":"plugin-new","path":\$p}]' "\$plugins" >"\$plugins.tmp"
	mv "\$plugins.tmp" "\$plugins" ;;
esac
EOF
	cat >"$stubs/agy" <<EOF
#!/bin/sh
echo "agy \$*" >>"$dir/log"
case "\$1 \$2" in
"plugin install") printf '%s' "\$3" >"$dir/agy-path" ;;
"plugin uninstall") : >"$dir/agy-path" ;;
esac
EOF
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
	cat >"$dir/grok-plugins.json" <<'EOF'
[
  {"name":"agent-practice-sprawl","repo_key":"plugin-aaa","path":"/old/a"},
  {"name":"agent-practice-sprawl","repo_key":"plugin-bbb","path":"/old/b"},
  {"name":"other-plugin","repo_key":"plugin-ccc","path":"/old/c"}
]
EOF
}

# run_install DIR SHELL [ARGS...]: run install.sh with DIR as HOME and the stubs first on PATH.
# SHELL may be two words, such as "busybox ash".
run_install() {
	local dir="$1" shell
	read -r -a shell <<<"$2"
	shift 2
	HOME="$dir/home" XDG_DATA_HOME="$dir/data" GROK_HOME="$dir/grok" \
		PATH="$dir/stubs:$dir/uvbin:$dir/bins" \
		"${shell[@]}" "$root/install.sh" "$@" >"$dir/out" 2>&1
}

# host_log_empty DIR: fail when a stub host or uv recorded a command.
host_log_empty() {
	if grep -Eq '^(uv|claude|codex|grok|agy|agent-ops) ' "$1/log"; then
		fail "$2: dry-run invoked a command: $(cat "$1/log")"
	fi
}

sprawl_plugins() {
	jq '[.[] | select(.name == "agent-practice-sprawl")] | length' "$1/grok-plugins.json"
}

# grok_uninstalled_by_name DIR SHELL WHEN: fail unless uninstall used the plugin name.
grok_uninstalled_by_name() {
	grep -qx 'grok plugin uninstall --confirm agent-practice-sprawl' "$1/log" ||
		fail "$2: $3 Grok uninstall did not use the plugin name"
	grep -Eq 'grok plugin uninstall --confirm plugin-' "$1/log" &&
		fail "$2: $3 Grok uninstall used a repo_key"
	return 0
}

shells=()
for candidate in dash "busybox ash"; do
	bin=$(command -v "${candidate%% *}" 2>/dev/null) || bin=
	if [ -n "$bin" ]; then
		if [ "$candidate" = dash ]; then shells+=("$bin"); else shells+=("$bin ash"); fi
	fi
done
[ "${#shells[@]}" -gt 0 ] || fail 'neither dash nor busybox is installed'

for shell in "${shells[@]}"; do
	name=$(basename "${shell%% *}")
	if [ "$name" = busybox ]; then name=busybox-ash; fi
	dir="$tmp/$name"
	make_stubs "$dir"
	plugin="$dir/data/agent-practices/agent-practice-sprawl/current"
	runner() { run_install "$dir" "$shell" "$@"; }

	# An earlier install registered another path and legacy Grok hook: the first run replaces them.
	printf '%s' /old/claude >"$dir/claude-path"
	printf '%s' /old/codex >"$dir/codex-path"
	mkdir -p "$dir/grok/hooks"
	printf '{"hooks":{}}\n' >"$dir/grok/hooks/sprawl-gate.json"
	printf '{"hooks":{}}\n' >"$dir/grok/hooks/other-hook.json"
	runner || fail "$shell: first install failed: $(cat "$dir/out")"
	if grep -q 'update-shell' "$dir/out"; then fail "$shell: PATH warning for a bin folder already on PATH"; fi
	test -L "$plugin" || fail "$shell: current plugin link missing"
	test -f "$plugin/claude/plugins/agent-practice-sprawl/.claude-plugin/plugin.json" ||
		fail "$shell: no Claude plugin copy"
	test -f "$plugin/codex/.agents/plugins/marketplace.json" || fail "$shell: no Codex marketplace"
	test -f "$plugin/agy/plugins/agent-practice-sprawl/.antigravity-plugin/plugin.json" ||
		fail "$shell: no Antigravity plugin"
	test ! -e "$plugin/agy/plugins/agent-practice-sprawl/hooks/hooks.json" ||
		fail "$shell: Antigravity tree still has hooks/hooks.json"
	test "$(cat "$dir/claude-path")" = "$plugin/claude" || fail "$shell: Claude path not updated"
	test "$(cat "$dir/codex-path")" = "$plugin/codex" || fail "$shell: Codex path not updated"
	test "$(cat "$dir/agy-path")" = "$plugin/agy/plugins/agent-practice-sprawl" ||
		fail "$shell: Antigravity path not recorded"
	grep -qx 'claude plugin marketplace remove agent-practice-sprawl-local' "$dir/log" ||
		fail "$shell: old Claude marketplace kept"
	grep -qx 'claude plugin marketplace add '"$plugin/claude"' --scope user' "$dir/log" ||
		fail "$shell: Claude marketplace add missing --scope user"
	grep -qx 'claude plugin install agent-practice-sprawl@agent-practice-sprawl-local --scope user' "$dir/log" ||
		fail "$shell: Claude plugin not installed"
	grep -qx 'claude plugin list --json' "$dir/log" || fail "$shell: Claude plugin list not checked"
	grep -qx 'codex plugin add agent-practice-sprawl@agent-practice-sprawl-local' "$dir/log" ||
		fail "$shell: Codex plugin not installed"
	grep -qx 'codex plugin list --json' "$dir/log" || fail "$shell: Codex plugin list not checked"
	grep -qx 'agent-ops trust-codex-hooks --plugin agent-practice-sprawl@agent-practice-sprawl-local' "$dir/log" ||
		fail "$shell: Codex hooks not trusted"
	grok_uninstalled_by_name "$dir" "$shell" first-install
	grep -qx "grok plugin install $plugin/claude/plugins/agent-practice-sprawl --trust" "$dir/log" ||
		fail "$shell: Grok plugin not installed from the staged copy"
	test "$(sprawl_plugins "$dir")" = 1 || fail "$shell: Grok still has duplicate entries"
	test "$(jq '[.[] | select(.name == "other-plugin")] | length' "$dir/grok-plugins.json")" = 1 ||
		fail "$shell: uninstall removed another Grok plugin"
	grep -q "$plugin/claude/plugins/agent-practice-sprawl/hooks/common/stop_hook.py" \
		"$dir/grok/hooks/agent-practice-sprawl-gate.json" || fail "$shell: Grok hooks do not use the copy"
	test ! -e "$dir/grok/hooks/sprawl-gate.json" || fail "$shell: legacy sprawl-gate.json kept"
	test -f "$dir/grok/hooks/other-hook.json" || fail "$shell: install removed another Grok hook"
	if grep -rq -- "$root" "$dir/grok/hooks"; then fail "$shell: Grok hooks point at the checkout"; fi

	# A rerun keeps the same registration and only refreshes it.
	: >"$dir/log"
	runner || fail "$shell: rerun failed: $(cat "$dir/out")"
	grep -qx 'claude plugin marketplace update agent-practice-sprawl-local' "$dir/log" ||
		fail "$shell: rerun did not refresh the Claude marketplace"
	if grep -q 'marketplace remove\|marketplace add' "$dir/log"; then
		fail "$shell: rerun re-registered a marketplace"
	fi
	grok_uninstalled_by_name "$dir" "$shell" rerun
	test "$(sprawl_plugins "$dir")" = 1 || fail "$shell: rerun duplicated the Grok plugin"

	# codex plugin list --json may return .installed, .plugins or a bare array, never .available alone.
	for shape in plugins array; do
		echo "$shape" >"$dir/codex-list-shape"
		runner --skip-cli --host codex || fail "$shell: codex list shape $shape failed: $(cat "$dir/out")"
	done
	echo available-only >"$dir/codex-list-shape"
	set +e
	runner --skip-cli --host codex
	status=$?
	set -e
	test "$status" -eq 1 || fail "$shell: available-only codex list exited $status"
	grep -q 'codex plugin list is missing' "$dir/out" || fail "$shell: no error for available-only codex list"
	rm -f -- "$dir/codex-list-shape"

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
	if grep -Eq '^(claude|codex|grok|agy|agent-ops) ' "$dir/log"; then
		fail "$shell: --no-register touched an agent"
	fi

	# --cli-only is --host none: stage the plugin, do not register a host.
	: >"$dir/log"
	runner --cli-only || fail "$shell: --cli-only failed"
	test -f "$plugin/.agent-practice-sprawl-build" || fail "$shell: --cli-only did not stage the plugin"
	if grep -Eq '^(claude|codex|grok|agy|agent-ops) ' "$dir/log"; then
		fail "$shell: --cli-only touched an agent"
	fi

	# --host none matches --cli-only.
	: >"$dir/log"
	runner --host none || fail "$shell: --host none failed: $(cat "$dir/out")"
	if grep -Eq '^(claude|codex|grok|agy|agent-ops) ' "$dir/log"; then
		fail "$shell: --host none touched an agent"
	fi

	# A symlinked PATH entry (such as macOS /var -> /private/var) matches the physical bin dir;
	# an absent bin dir still prints the update-shell hint.
	ln -sfn "$dir/uvbin" "$dir/uvbin-link"
	read -r -a sh_argv <<<"$shell"
	HOME="$dir/home" XDG_DATA_HOME="$dir/data" GROK_HOME="$dir/grok" \
		PATH="$dir/stubs:$dir/uvbin-link:$dir/bins" \
		"${sh_argv[@]}" "$root/install.sh" --host none >"$dir/out" 2>&1 ||
		fail "$shell: symlinked PATH install failed: $(cat "$dir/out")"
	if grep -q 'update-shell' "$dir/out"; then
		fail "$shell: PATH warning for a symlinked bin folder already on PATH"
	fi
	HOME="$dir/home" XDG_DATA_HOME="$dir/data" GROK_HOME="$dir/grok" \
		PATH="$dir/stubs:$dir/bins" \
		"${sh_argv[@]}" "$root/install.sh" --host none >"$dir/out" 2>&1 ||
		fail "$shell: off-PATH install failed: $(cat "$dir/out")"
	grep -q 'update-shell' "$dir/out" || fail "$shell: missing PATH warning when bin folder is off PATH"

	# --host all fails before uv when a host command is absent.
	mv "$dir/stubs/agy" "$dir/stubs/agy.off"
	: >"$dir/log"
	cp "$dir/claude-path" "$dir/claude-path.snap"
	set +e
	runner --host all
	status=$?
	set -e
	test "$status" -eq 1 || fail "$shell: --host all with agy missing exited $status"
	grep -q 'missing host commands: agy' "$dir/out" || fail "$shell: --host all did not name agy"
	if grep -q '^uv ' "$dir/log"; then fail "$shell: --host all changed the machine"; fi
	cmp -s "$dir/claude-path" "$dir/claude-path.snap" || fail "$shell: --host all rewrote Claude"
	mv "$dir/stubs/agy.off" "$dir/stubs/agy"

	# --host auto registers only the hosts that are present.
	mv "$dir/stubs/codex" "$dir/stubs/codex.off"
	mv "$dir/stubs/agy" "$dir/stubs/agy.off"
	: >"$dir/log"
	runner --host auto || fail "$shell: --host auto failed: $(cat "$dir/out")"
	grep -q '^Skipped Codex: codex is not on PATH\.$' "$dir/out" || fail "$shell: no Codex skip notice"
	grep -q '^Skipped Antigravity (agy): agy is not on PATH\.$' "$dir/out" ||
		fail "$shell: no Antigravity skip notice"
	grep -q '^claude ' "$dir/log" || fail "$shell: --host auto skipped Claude"
	grep -q '^grok ' "$dir/log" || fail "$shell: --host auto skipped Grok"
	if grep -Eq '^(codex|agy) ' "$dir/log"; then fail "$shell: --host auto called a missing host"; fi
	mv "$dir/stubs/codex.off" "$dir/stubs/codex"
	mv "$dir/stubs/agy.off" "$dir/stubs/agy"

	# --dry-run prints the plan and leaves the registrations untouched.
	cp "$dir/claude-path" "$dir/claude-path.snap"
	cp "$dir/grok-plugins.json" "$dir/grok-plugins.snap"
	: >"$dir/log"
	runner --dry-run || fail "$shell: --dry-run failed: $(cat "$dir/out")"
	host_log_empty "$dir" "$shell"
	cmp -s "$dir/claude-path" "$dir/claude-path.snap" || fail "$shell: --dry-run rewrote Claude"
	cmp -s "$dir/grok-plugins.json" "$dir/grok-plugins.snap" || fail "$shell: --dry-run rewrote Grok"
	grep -q '^dry-run: uv tool install --reinstall --python 3.13 ' "$dir/out" ||
		fail "$shell: --dry-run did not plan the CLI install"
	grep -q '^dry-run: agy plugin install ' "$dir/out" || fail "$shell: --dry-run omitted agy"

	# A rebuild keeps the previous content hash so an old hook path still exists.
	base="$dir/data/agent-practices/agent-practice-sprawl"
	tree_hash=$(basename "$(readlink "$base/current")")
	mkdir -p "$base/builds/previous" "$base/builds/stale"
	echo kept >"$base/builds/previous/kept"
	echo stale >"$base/builds/stale/x"
	ln -sfn builds/previous "$base/current"
	runner || fail "$shell: rebuild failed: $(cat "$dir/out")"
	test -f "$base/builds/previous/kept" || fail "$shell: rebuild removed the previous plugin"
	test ! -e "$base/builds/stale" || fail "$shell: rebuild kept an unrelated hash"
	test "$(readlink "$base/current")" = "builds/$tree_hash" || fail "$shell: current does not follow the new hash"

	# --skip-cli registers hosts and does not reinstall the command.
	rm -f "$dir/uvbin/agent-practice-sprawl"
	: >"$dir/log"
	runner --skip-cli || fail "$shell: --skip-cli failed: $(cat "$dir/out")"
	if grep -q 'uv tool install' "$dir/log"; then fail "$shell: --skip-cli installed the CLI"; fi
	test ! -e "$dir/uvbin/agent-practice-sprawl" || fail "$shell: --skip-cli recreated the command"
	grep -q '^claude ' "$dir/log" || fail "$shell: --skip-cli did not register Claude"
	grep -q 'Skipped the CLI install\.' "$dir/out" || fail "$shell: --skip-cli gave no notice"

	# --uninstall removes this repo's registrations and leaves other data alone.
	runner || fail "$shell: reinstall before uninstall failed: $(cat "$dir/out")"
	mkdir -p "$dir/data/agent-practices/other-repo" "$dir/home/.local/state/agent-practice-sprawl"
	echo keep >"$dir/data/agent-practices/other-repo/keep"
	echo report >"$dir/home/.local/state/agent-practice-sprawl/report"
	runner --uninstall || fail "$shell: --uninstall failed: $(cat "$dir/out")"
	test ! -e "$base" || fail "$shell: --uninstall left the staged plugin"
	test ! -e "$dir/uvbin/agent-practice-sprawl" || fail "$shell: --uninstall left the command"
	test ! -e "$dir/grok/hooks/agent-practice-sprawl-gate.json" || fail "$shell: --uninstall left Grok hooks"
	test ! -s "$dir/claude-path" || fail "$shell: --uninstall left the Claude marketplace"
	test ! -s "$dir/codex-path" || fail "$shell: --uninstall left the Codex marketplace"
	test ! -s "$dir/agy-path" || fail "$shell: --uninstall left the Antigravity plugin"
	grok_uninstalled_by_name "$dir" "$shell" --uninstall
	test "$(sprawl_plugins "$dir")" = 0 || fail "$shell: --uninstall left a Grok entry"
	test "$(jq '[.[] | select(.name == "other-plugin")] | length' "$dir/grok-plugins.json")" = 1 ||
		fail "$shell: --uninstall removed another Grok plugin"
	test "$(cat "$dir/data/agent-practices/other-repo/keep")" = keep ||
		fail "$shell: --uninstall removed another product"
	test "$(cat "$dir/home/.local/state/agent-practice-sprawl/report")" = report ||
		fail "$shell: --uninstall removed Stop-hook reports"

	# A second uninstall is a no-op success.
	runner --uninstall || fail "$shell: second --uninstall failed: $(cat "$dir/out")"

	# just install forwards arguments to install.sh.
	: >"$dir/log"
	HOME="$dir/home" XDG_DATA_HOME="$dir/data" GROK_HOME="$dir/grok" \
		PATH="$dir/stubs:$dir/uvbin:$dir/bins" \
		just --justfile "$root/justfile" --working-directory "$root" install --dry-run \
		>"$dir/out" 2>&1 || fail "$shell: just install --dry-run failed: $(cat "$dir/out")"
	host_log_empty "$dir" "$shell just"
	grep -q '^dry-run: uv tool install --reinstall --python 3.13 ' "$dir/out" ||
		fail "$shell: just install did not delegate to install.sh"

	# Bad arguments exit 2.
	set +e
	runner --bogus
	status=$?
	set -e
	test "$status" -eq 2 || fail "$shell: bad argument exited $status"
	set +e
	runner --host
	status=$?
	set -e
	test "$status" -eq 2 || fail "$shell: --host without a value exited $status"
	set +e
	runner --host bogon
	status=$?
	set -e
	test "$status" -eq 2 || fail "$shell: unknown host exited $status"
	set +e
	runner --cli-only --host claude
	status=$?
	set -e
	test "$status" -eq 2 || fail "$shell: conflicting host flags exited $status"
	printf 'install.sh passed under %s\n' "$shell"
done
