"""The Python half of the dead-code gate: vulture and deptry.

- ``vulture --min-confidence 80`` over Python files, source files only:
  ``<path>::<name>``. Past 100000 characters of file names it gets their
  folders instead of the files.
- ``deptry`` when ``pyproject.toml`` has a dependency list or a
  ``requirements*.txt`` exists: unused dependencies (DEP002) only, as
  ``<manifest>::<dependency>`` with the manifest deptry read, for
  ``arch-unused-dependency``. Other codes are import hygiene, not dead code.
  Wrong-shaped JSON is a failure, never zero.
"""

from __future__ import annotations

import json
import re
import tempfile
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.deadcode.dynamic import without_loaded
from agent_practice_sprawl.deadcode.stubs import stub_params
from agent_practice_sprawl.inspect.toolgates import Spec, no_report, run_gate
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.readers.tool_result import ToolResult, parse_text

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

VULTURE: Final[Spec] = ("AGENT_PRACTICE_SPRAWL_VULTURE", ("uvx", "vulture==2.16"))
DEPTRY: Final[Spec] = ("AGENT_PRACTICE_SPRAWL_DEPTRY", ("uvx", "deptry==0.25.1"))
DEPTRY_MARKS: Final = ("[project]", "[tool.poetry.dependencies]", "[tool.pdm]")
ARG_LIMIT: Final = 100_000
VULTURE_LINE: Final = re.compile(r"^(.+?):(\d+): (.+) \(\d+% confidence\)$")
PARAM_KINDS: Final = ("unused variable ", "unused argument ")
VULTURE_NAME: Final = re.compile(r"^unused [\w ]+? '([^']+)'")


def vulture_unused(
    output: str, sources: Collection[str], root: Path | None = None
) -> Counter[str]:
    """Parse vulture lines in ``sources`` into ``<path>::<name>``.

    With ``root``, unused parameters of interface stubs are dropped; a file
    that does not parse keeps every finding vulture gave.
    """
    parsed = [
        (m[1], int(m[2]), m[3])
        for m in filter(None, map(VULTURE_LINE.match, output.splitlines()))
        if m[1] in sources
    ]
    stubs: dict[str, set[tuple[int, str]]] = {}
    if root is not None:
        wanted = {path for path, _, msg in parsed if msg.startswith(PARAM_KINDS)}
        stubs = {path: stub_params(root / path) for path in wanted}
    found: Counter[str] = Counter()
    for path, line, message in parsed:
        name = VULTURE_NAME.match(message)
        if (
            name
            and message.startswith(PARAM_KINDS)
            and (line, name[1]) in stubs.get(path, ())
        ):
            continue
        found[f"{path}{ID_SEP}{name[1] if name else 'unreachable'}"] += 1
    return found


def targets(files: Sequence[str]) -> list[str]:
    """The files, or past ``ARG_LIMIT`` characters their folders (root files stay)."""
    if sum(len(f) + 1 for f in files) <= ARG_LIMIT:
        return list(files)
    folders = {str(PurePosixPath(f).parent) for f in files} - {"."}
    top = {
        d for d in folders if not any(o != d and d.startswith(o + "/") for o in folders)
    }
    return sorted(top | {f for f in files if "/" not in f})


def vulture_run(
    root: Path, sources: Collection[str], tests: Collection[str]
) -> Counter[str] | ToolResult:
    files = sorted(p for p in (*sources, *tests) if p.endswith(".py"))
    done = run_gate(VULTURE, ["--min-confidence", "80", *targets(files)], root, (0, 3))
    return vulture_unused(done.stdout, sources, root) if done.ok else done


def _unused(item: object) -> str | None:
    """``<manifest>::<dependency>`` for a DEP002 item, else ``None``."""
    error = item.get("error") if is_object(item) else None
    if not is_object(item) or not is_object(error):
        raise ValueError("deptry item has the wrong shape")
    if error.get("code") != "DEP002":
        return None
    module, where = item.get("module"), item.get("location")
    manifest = where.get("file") if is_object(where) else None
    if not isinstance(module, str) or not isinstance(manifest, str):
        raise ValueError("deptry DEP002 item has no module or file")
    return f"{manifest.removeprefix('./')}{ID_SEP}{module}"


def deptry_unused(text: str) -> Counter[str]:
    """Parse deptry's JSON report into ``<manifest>::<dependency>`` counts."""
    report = json.loads(text)
    if not is_list(report):
        raise ValueError("deptry report is not a list")
    return Counter(filter(None, map(_unused, report)))


def has_manifest(root: Path) -> bool:
    pyproject = root / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8") if pyproject.is_file() else ""
    return any(m in text for m in DEPTRY_MARKS) or any(root.glob("requirements*.txt"))


def deptry_run(root: Path, files: Collection[str]) -> Counter[str] | ToolResult:
    with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-deptry-") as scratch:
        report = Path(scratch) / "deptry.json"
        done = run_gate(DEPTRY, [".", "--no-ansi", "--json-output", str(report)], root)
        if not done.ok:
            return done
        if not report.is_file():
            return no_report(done, "deptry") if done.returncode else Counter[str]()
        text = report.read_text(encoding="utf-8")
        found = parse_text(text, deptry_unused, "deptry: unparseable output")
    if isinstance(found, ToolResult):
        return found
    return without_loaded(found, root, [p for p in files if p.endswith(".py")])
