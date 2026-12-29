#!/usr/bin/env bash
# Behavioral checks for scripts/build-plugin.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
build="$root/scripts/build-plugin"
version="$(tr -d '[:space:]' <"$root/VERSION")"
tmp="$(mktemp -d)"
cleanup() {
	if ! chmod -R u+rwx "$tmp"; then
		echo "could not make every file under $tmp writable before deleting it" >&2
	fi
	rm -rf -- "$tmp"
}
trap cleanup EXIT

run_status() {
	set +e
	"$build" "$@"
	status=$?
	set -e
}

test "$(jq -r .version "$root/.claude-plugin/plugin.json")" = "$version"
test "$(jq -r .version "$root/.codex-plugin/plugin.json")" = "$version"

"$build" --out "$tmp/out"
test -f "$tmp/out/.agent-practice-sprawl-build"
test "$(jq -r .version "$tmp/out/claude/plugins/agent-practice-sprawl/.claude-plugin/plugin.json")" = "$version"
test "$(jq -r .version "$tmp/out/codex/plugins/agent-practice-sprawl/.codex-plugin/plugin.json")" = "$version"
agy_plugin="$tmp/out/agy/plugins/agent-practice-sprawl"
test "$(jq -r .version "$agy_plugin/.antigravity-plugin/plugin.json")" = "$version"
test -f "$agy_plugin/hooks.json"
test ! -e "$agy_plugin/hooks/hooks.json"
test -f "$tmp/out/claude/plugins/agent-practice-sprawl/hooks/hooks.json"
python3 - "$agy_plugin/skills/agent-practice-sprawl/SKILL.md" <<'PY'
import pathlib
import sys

text = pathlib.Path(sys.argv[1]).read_text(encoding="utf-8")
end = text.find("\n---\n", 4)
body = text[end + len("\n---\n") :]
if len(body.encode()) > 24000:
    sys.exit(f"agy skill body is {len(body.encode())} bytes")
PY
if command -v agy >/dev/null 2>&1; then
	agy plugin validate --strict "$agy_plugin" >/dev/null
fi
test -x "$tmp/out/claude/plugins/agent-practice-sprawl/scripts/agent-practice-sprawl"

mkdir -p "$tmp/full"
echo keep >"$tmp/full/keep"
run_status --out "$tmp/full"
test "$status" -eq 1
test "$(cat "$tmp/full/keep")" = keep

ln -s "$tmp/out" "$tmp/link"
run_status --out "$tmp/link"
test "$status" -eq 1
test -L "$tmp/link"

mkdir -p "$tmp/hid/secret"
echo hid >"$tmp/hid/secret/x"
chmod 000 "$tmp/hid"
run_status --out "$tmp/hid"
test "$status" -eq 1
chmod 755 "$tmp/hid"
test "$(cat "$tmp/hid/secret/x")" = hid

"$build" --out "$tmp/out"

# jq exits 5 on bad input. The ERR trap must turn that into 1 inside with_version.
mkdir -p "$tmp/jqbin"
cat >"$tmp/jqbin/jq" <<'EOF'
#!/usr/bin/env bash
exit 5
EOF
chmod 0755 "$tmp/jqbin/jq"
marker_before="$(cat "$tmp/out/.agent-practice-sprawl-build")"
set +e
PATH="$tmp/jqbin:$PATH" "$build" --out "$tmp/out"
jq_status=$?
set -e
test "$jq_status" -eq 1
test "$(cat "$tmp/out/.agent-practice-sprawl-build")" = "$marker_before"

mkdir -p "$tmp/bin"
cat >"$tmp/bin/mv" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
if [ "${1:-}" = "--" ]; then
	shift
fi
src="${1:-}"
dest="${2:-}"
case "$src" in
*.build-plugin.*)
	if [ "$dest" = "$FAIL_DEST" ]; then
		echo "forced mv failure" >&2
		exit 1
	fi
	;;
esac
exec /usr/bin/mv -- "$src" "$dest"
EOF
chmod 0755 "$tmp/bin/mv"
marker="$(cat "$tmp/out/.agent-practice-sprawl-build")"
run_status() {
	set +e
	PATH="$tmp/bin:$PATH" FAIL_DEST="$tmp/out" "$build" --out "$tmp/out"
	status=$?
	set -e
}
run_status
test "$status" -eq 1
test "$(cat "$tmp/out/.agent-practice-sprawl-build")" = "$marker"
test ! -e "$tmp/out/.build-plugin."*

echo "build-plugin tests passed"
