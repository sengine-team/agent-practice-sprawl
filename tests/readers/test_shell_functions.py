"""Real lizard over shell scripts: no function is lost and no nesting is carried over."""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.readers.functions import FunctionMetric, run_lizard

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not on PATH")

NEXT = "\nnext_one() {\n  if a; then b; fi\n}\n"


def measured(root: Path, **scripts: str) -> dict[tuple[str, str], FunctionMetric]:
    for name, text in scripts.items():
        (root / f"{name}.sh").write_text(text, encoding="utf-8")
    found = run_lizard(root, [f"{name}.sh" for name in scripts])
    assert isinstance(found, list)
    return {(m.path, m.name): m for m in found}


HIDING = {
    "glob": "for f in dir/*; do x; done",
    "url": "{ curl https://example.org; }",
    "comment": "x  # don't\n  # if this isn't it",
    "strip": 'x="${file##*/}${file%%.*}"',
    "count": "[ $# -gt 1 ]",
    "awk": 'awk \'{print "it\\\\" $1}\' "$f"',
    "nested quotes": 'x="$(sed \'s/(\\(a\\)"/b/\' "$f")"',
    "ansi quote": "x=$'it\\'s {'",
    "ansi quote in a command": """x="$(tr $'\\'' '"')" """,
    "heredoc": "cat <<'EOF'\nit's a { and a \" and /* here\nEOF",
    "tab heredoc": "cat <<-EOF\n\tcan't }\n\tEOF",
    "here string": 'read -r a <<<"${b-c d}"',
    "shift": "x=$((1<<2))",
    "dot": "jq -s .",
    "redirect": "x <in >out",
}


@pytest.mark.parametrize("line", HIDING.values(), ids=HIDING.keys())
def test_the_function_after_a_line_c_misreads_is_kept(
    tmp_path: Path, line: str
) -> None:
    found = measured(tmp_path, a=f"first() {{\n  {line}\n}}\n{NEXT}")
    start = line.count("\n") + 5
    assert found[("a.sh", "first")].end_line == start - 2
    assert found[("a.sh", "next_one")].line == start
    assert found[("a.sh", "next_one")].ccn == 2


def test_python_inside_a_script_is_not_read_as_shell(tmp_path: Path) -> None:
    code = "d = 1\nif not isinstance(d, dict):\n  for x in d:\n    if x and d: {\n"
    text = (
        f"quoted() {{\n  python3 -c '{code}'\n}}\n"
        f"fed() {{\n  python3 - <<'PY'\n{code}PY\n  if a; then b; fi\n}}\n"
    )
    found = measured(tmp_path, a=text + NEXT)
    assert {name: (m.ccn, m.nesting) for (_, name), m in found.items()} == {
        "quoted": (1, 0),
        "fed": (2, 1),
        "next_one": (2, 1),
    }


def test_every_way_to_define_a_function(tmp_path: Path) -> None:
    text = (
        "[ x ] || y\n\na() {\n  x\n}\nfunction b {\n  x\n}\n"
        "function c() {\n  x\n}\nd() (\n  case $x in\n  y) z ;;\n  esac\n)\n" + NEXT
    )
    names = [name for _, name in measured(tmp_path, a=text)]
    assert names == ["a", "b", "c", "d", "next_one"]


def test_branches_and_nesting_still_count(tmp_path: Path) -> None:
    text = (
        "deep() {\n  for f in a/*; do\n    if x && y; then\n"
        "      while z; do w; done\n    fi\n  done\n}\n"
    )
    deep = measured(tmp_path, a=text)[("a.sh", "deep")]
    assert (deep.ccn, deep.nesting) == (5, 2)


def test_nesting_is_not_carried_from_one_file_to_the_next(tmp_path: Path) -> None:
    unfinished = (
        "n() {\n  if x; then\n    for f in 1; do\n      while y; do\n        z\n"
    )
    flat = "b() {\n  if x; then y; fi\n}\n"
    found = measured(tmp_path, a=unfinished, b=unfinished, c=flat)
    assert found[("c.sh", "b")].nesting == 1


@pytest.mark.parametrize("version", ["3.9", "3.11"])
def test_the_repo_cannot_pick_a_python_that_breaks_the_measurement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    (tmp_path / ".python-version").write_text(f"{version}\n", encoding="utf-8")
    monkeypatch.setenv("UV_PYTHON", version)
    assert ("a.sh", "next_one") in measured(tmp_path, a=NEXT)


def test_a_script_without_a_suffix_is_read_as_shell_and_c_still_as_c(
    tmp_path: Path,
) -> None:
    text = "f() {\n  ls a/*\n}\n" + NEXT
    (tmp_path / "tool").write_text("#!/usr/bin/env bash\n" + text, encoding="utf-8")
    (tmp_path / "a.cpp").write_text(
        "int f() { /* int g() { */ return 1; }\n", encoding="utf-8"
    )
    found = run_lizard(tmp_path, ["tool", "a.cpp"])
    assert isinstance(found, list)
    assert [m.name for m in found] == ["f", "next_one", "f"]
