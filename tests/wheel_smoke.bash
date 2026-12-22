#!/usr/bin/env bash
# Build the wheel, install it into a scratch dir, and run agent-practice-sprawl check there.
# The scratch dir is removed on exit. Nothing is installed for the user.
# Bash 5.3 is what this machine has (the same floor as tests/test_build_plugin.bash).
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
version="$(tr -d '[:space:]' <"$root/VERSION")"
scratch="$(mktemp -d)"
: >"$scratch/.nobackup"
cleanup() {
	if [[ -d $scratch ]]; then
		chmod -R u+rwx "$scratch" 2>/dev/null || rm -rf -- "$scratch"
		rm -rf -- "$scratch"
	fi
}
trap cleanup EXIT

uv build --wheel --out-dir "$scratch/wheel" --project "$root"
shopt -s nullglob
wheels=("$scratch/wheel"/*.whl)
if [ "${#wheels[@]}" -ne 1 ]; then
	printf 'wheel-smoke: expected one wheel, found %s\n' "${#wheels[@]}" >&2
	exit 1
fi
wheel="${wheels[0]}"

python3 - "$wheel" <<'PY'
import sys
import zipfile

names = set(zipfile.ZipFile(sys.argv[1]).namelist())
required = (
    "agent_practice_sprawl/rules/licenses.toml",
    "agent_practice_sprawl/rules/smells/catalogue.toml",
    "agent_practice_sprawl/rules/sgconfig.yml",
    "agent_practice_sprawl/tools/grimp_dump.py",
    "agent_practice_sprawl/tools/symbols_dump.py",
)
missing = [name for name in required if name not in names]
tools = sorted(name for name in names if name.startswith("agent_practice_sprawl/tools/") and name.endswith(".py"))
if missing or not tools:
    sys.stderr.write(f"wheel-smoke: missing {missing or 'agent_practice_sprawl/tools/*.py'}\n")
    sys.exit(1)
print(f"wheel lists {len(tools)} tool modules")
PY

export UV_TOOL_DIR="$scratch/tools"
export UV_TOOL_BIN_DIR="$scratch/bin"
uv tool install --python 3.13 "$wheel"
installed="$scratch/bin/agent-practice-sprawl"
if [[ ! -x $installed ]]; then
	printf 'wheel-smoke: %s is not executable\n' "$installed" >&2
	exit 1
fi
if [[ $("$installed" --version) != "agent-practice-sprawl $version" ]]; then
	printf 'wheel-smoke: version %s, expected agent-practice-sprawl %s\n' "$("$installed" --version)" "$version" >&2
	exit 1
fi

py="$(find "$UV_TOOL_DIR" \( -type f -o -type l \) -path '*/bin/python' -print -quit)"
if [[ -z $py ]]; then
	printf 'wheel-smoke: no python in %s\n' "$UV_TOOL_DIR" >&2
	exit 1
fi
export WHEEL_SMOKE_SOURCE="$root"
"$py" -c 'import os
from pathlib import Path
from agent_practice_sprawl.root import TOOL_ROOT
root = TOOL_ROOT
source = Path(os.environ["WHEEL_SMOKE_SOURCE"]).resolve()
assert root.resolve() != source, root
assert (root / "rules" / "licenses.toml").is_file(), root
assert (root / "rules" / "smells" / "catalogue.toml").is_file(), root
assert (root / "rules" / "sgconfig.yml").is_file(), root
names = {path.name for path in (root / "tools").glob("*.py")}
assert {"grimp_dump.py", "symbols_dump.py"} <= names, names
'

repo="$scratch/fixture"
mkdir -p "$repo/src/pkg"
cat >"$repo/src/pkg/__init__.py" <<'EOF'
"""Fixture package for the wheel smoke check."""
EOF
cat >"$repo/src/pkg/util.py" <<'EOF'
def double(value: int) -> int:
    return value * 2
EOF
cat >"$repo/src/pkg/app.py" <<'EOF'
from pkg.util import double


def run(value: int) -> int:
    return double(value)
EOF
git -C "$repo" init -q -b master
git -C "$repo" config user.name "wheel-smoke"
git -C "$repo" config user.email "wheel-smoke@example.invalid"
git -C "$repo" config commit.gpgsign false
git -C "$repo" add src
git -C "$repo" commit -q -m "fixture"
"$installed" init --root "$repo"
if ! "$installed" check --root "$repo" --no-update --strict --verbose \
	>"$scratch/check.out" 2>"$scratch/check.err"; then
	printf 'wheel-smoke: check failed\n' >&2
	cat "$scratch/check.err" >&2
	exit 1
fi
for source in graph astgrep smells-astgrep smells-python architecture; do
	grep -E "^source ${source}: .* \\(ok\\)\$" "$scratch/check.out" >/dev/null ||
		{
			printf 'wheel-smoke: %s did not run from the installed wheel\n' "$source" >&2
			cat "$scratch/check.err" >&2
			exit 1
		}
done

printf 'wheel-smoke passed (%s)\n' "$version"
