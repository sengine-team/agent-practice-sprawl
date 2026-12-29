"""Sections ``arch-dead-code`` and ``arch-unused-dependency``, from four tools.

A ``full`` source; counts per identity. Unused code fails when new or higher;
an unused dependency only warns, because the tools run outside the project's
environment and miss packages it imports under another name. A tool runs only
when its condition holds; one that cannot run makes the source unavailable.

- vulture (code) and deptry (dependencies): see ``deadpython``.
- ``knip`` when the repo root has a ``package.json`` (root only: nested
  package.json folders are not scanned); it runs without
  ``node_modules``, and ``unlisted``/``unresolved`` imports are not counted:
  ``<path>::<name>``, ``<path>::<file>`` for an unused file. Its unused
  ``dependencies`` and ``devDependencies`` are ``package.json::<dependency>``.
- ``cargo machete`` when installed and a ``Cargo.toml`` exists:
  ``<manifest>::<dependency>``. When absent, its stored entries stay.

Wrong-shaped JSON from deptry or knip is a failure, never zero.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.deadcode.python import deptry_run, has_manifest, vulture_run
from agent_practice_sprawl.files import listed_files, matches
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.readers.tool_result import ToolResult, parse_text
from agent_practice_sprawl.readers.tools import Spec, installed, run_gate
from agent_practice_sprawl.records import GateOutput

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Sequence
    from pathlib import Path

DEAD_CODE: Final = "arch-dead-code"
UNUSED_DEPENDENCY: Final = "arch-unused-dependency"
DEAD_SECTIONS: Final = (DEAD_CODE, UNUSED_DEPENDENCY)
KNIP: Final[Spec] = ("AGENT_PRACTICE_SPRAWL_KNIP", ("npx", "--yes", "knip@6.48.0"))
MACHETE: Final[Spec] = ("AGENT_PRACTICE_SPRAWL_MACHETE", ("cargo", "machete"))
KNIP_KINDS: Final = ("files", "dependencies", "devDependencies", "exports", "types")
KNIP_DEPENDENCIES: Final = frozenset({"dependencies", "devDependencies"})
type Found = dict[str, Counter[str]]
"""Section -> identity -> count."""
MACHETE_HEAD: Final = re.compile(r" -- (\S+):$")


def _knip_names(issue: dict[str, object], kind: str) -> list[str]:
    entries = issue.get(kind)
    if not is_list(entries):
        return []
    names = (
        "<file>" if kind == "files" else e.get("name") for e in entries if is_object(e)
    )
    return [str(name) for name in names]


def knip_unused(text: str, *, vendor: Sequence[str] = ()) -> Found:
    """Parse knip's JSON report into ``<path>::<name>`` counts per section."""
    report = json.loads(text)
    issues = report.get("issues") if is_object(report) else None
    if not is_list(issues):
        raise ValueError("knip report has no issues list")
    found: Found = {DEAD_CODE: Counter(), UNUSED_DEPENDENCY: Counter()}
    for issue in issues:
        if not is_object(issue):
            raise ValueError("knip issue is not an object")
        path = str(issue.get("file"))
        vendored = matches(path, vendor)
        for kind in KNIP_KINDS:
            section = UNUSED_DEPENDENCY if kind in KNIP_DEPENDENCIES else DEAD_CODE
            if section == DEAD_CODE and vendored:
                continue
            names = _knip_names(issue, kind)
            found[section].update(f"{path}{ID_SEP}{n}" for n in names)
    return found


def _knip(root: Path, vendor: Sequence[str]) -> Found | ToolResult:
    done = run_gate(KNIP, ["--reporter", "json"], root)
    if not done.ok:
        return done
    return parse_text(
        done.stdout,
        lambda text: knip_unused(text, vendor=vendor),
        "knip: unparseable output",
    )


def machete_unused(output: str) -> Counter[str]:
    """Parse ``cargo machete``: ``<crate> -- <manifest>:`` then tab-indented names."""
    found: Counter[str] = Counter()
    manifest = ""
    for line in output.splitlines():
        head = MACHETE_HEAD.search(line)
        if head:
            manifest = head[1].removeprefix("./")
        elif line.startswith("\t") and manifest:
            found[f"{manifest}{ID_SEP}{line.strip()}"] += 1
    return found


def _machete(root: Path) -> Found | ToolResult:
    done = run_gate(MACHETE, [], root)
    return {UNUSED_DEPENDENCY: machete_unused(done.stdout)} if done.ok else done


def _in(section: str, one: Counter[str] | ToolResult) -> Found | ToolResult:
    return one if isinstance(one, ToolResult) else {section: one}


def dead_code(
    root: Path,
    sources: Collection[str],
    tests: Collection[str],
    *,
    vendor: Sequence[str],
) -> GateOutput | ToolResult:
    py = any(p.endswith(".py") for p in sources)
    manifests = [p for p in listed_files(root) if p.endswith("Cargo.toml")]
    have_machete = installed(MACHETE, "cargo-machete")
    runs: list[tuple[bool, Callable[[], Found | ToolResult]]] = [
        (py, lambda: _in(DEAD_CODE, vulture_run(root, sources, tests))),
        (
            py and has_manifest(root),
            lambda: _in(UNUSED_DEPENDENCY, deptry_run(root, [*sources, *tests])),
        ),
        ((root / "package.json").is_file(), lambda: _knip(root, vendor)),
        (bool(manifests) and have_machete, lambda: _machete(root)),
    ]
    found: Found = {DEAD_CODE: Counter(), UNUSED_DEPENDENCY: Counter()}
    for applies, run in runs:
        one = run() if applies else {}
        if isinstance(one, ToolResult):
            return one
        for section, ids in one.items():
            found[section].update(ids)
    keep = () if have_machete else tuple(f"{m}{ID_SEP}" for m in manifests)
    return GateOutput({s: dict(ids) for s, ids in found.items()}, carry=keep)


def dead_code_detail(section: str, ident: str, value: int, was: str) -> str | None:
    """The finding detail for the section, else ``None``."""
    if section == DEAD_CODE:
        return f"{ident} is unused ({value} found, baseline {was}); delete it"
    if section == UNUSED_DEPENDENCY:
        return f"dependency {ident} looks unused; remove it, or accept it if it is used"
    return None
