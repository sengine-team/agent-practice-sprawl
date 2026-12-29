"""How many packages a dependency drags in: ``uv tree``, ``cargo tree`` or ``npm ls``.

Each tool runs read-only in the repo being checked, from its lockfile and
without the network. A repo with no lockfile, a dependency the tool does not
know, or a tool that fails gives ``None``, never an exception.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.readers.tools import run_tool
from agent_practice_sprawl.reuse.manifests import normal_name

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

TREE_TIMEOUT: Final = 20.0
TREE_DEPTH: Final = "99"
_TREE_NAME: Final = re.compile(r"^[\s│├└─|+`\\-]*([A-Za-z0-9_.@/\-]+)")


def _tree_names(text: str) -> list[str]:
    """The package name at the start of each line of a tree print."""
    names: list[str] = []
    for line in text.splitlines():
        found = _TREE_NAME.match(line)
        if found is not None:
            names.append(found.group(1).split("[", 1)[0])
    return names


def count_tree(text: str, dep: str) -> int | None:
    """Unique entries below ``dep`` in a ``uv tree`` or ``cargo tree`` print.

    ``None`` when ``dep`` is not the first line, so the print is not its tree.
    """
    names = _tree_names(text)
    if not names or normal_name(names[0]) != normal_name(dep):
        return None
    return len({normal_name(n) for n in names[1:]} - {normal_name(dep)})


def _npm_names(node: object, found: set[str]) -> None:
    if not is_object(node):
        return
    deps = node.get("dependencies")
    if not is_object(deps):
        return
    for name, child in deps.items():
        found.add(name)
        _npm_names(child, found)


def count_npm(text: str, dep: str) -> int | None:
    """Unique packages below ``dep`` in ``npm ls <dep> --all --json`` output."""
    try:
        data: object = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not is_object(data):
        return None
    top = data.get("dependencies")
    if not is_object(top) or dep not in top:
        return None
    found: set[str] = set()
    _npm_names(top[dep], found)
    return len(found - {dep})


def _uv(root: Path, dep: str) -> int | None:
    result = run_tool(
        "AGENT_PRACTICE_SPRAWL_UV",
        ("uv",),
        ["tree", "--package", dep, "--depth", TREE_DEPTH, "--frozen", "--offline"],
        root,
        TREE_TIMEOUT,
    )
    return count_tree(result.stdout, dep) if result.ok else None


def _cargo(root: Path, dep: str) -> int | None:
    """Dependency names come from Python imports today, so this runs only in mixed repos."""
    result = run_tool(
        "AGENT_PRACTICE_SPRAWL_CARGO",
        ("cargo",),
        ["tree", "-p", dep, "--prefix", "none", "--frozen"],
        root,
        TREE_TIMEOUT,
    )
    return count_tree(result.stdout, dep) if result.ok else None


def _npm(root: Path, dep: str) -> int | None:
    """Dependency names come from Python imports today, so this runs only in mixed repos."""
    result = run_tool(
        "AGENT_PRACTICE_SPRAWL_NPM",
        ("npm",),
        ["ls", dep, "--all", "--json", "--offline"],
        root,
        TREE_TIMEOUT,
        ok_codes=(0, 1),
    )
    return count_npm(result.stdout, dep) if result.ok else None


LOCKFILES: Final[tuple[tuple[str, Callable[[Path, str], int | None]], ...]] = (
    ("uv.lock", _uv),
    ("Cargo.lock", _cargo),
    ("package-lock.json", _npm),
)


def transitive_count(root: Path, dep: str) -> int | None:
    """How many unique packages ``dep`` brings in, or ``None`` when unknown.

    Each lockfile in ``root`` is tried in turn: ``uv.lock`` runs ``uv tree
    --package``, ``Cargo.lock`` runs ``cargo tree -p`` and
    ``package-lock.json`` runs ``npm ls``. The first that knows ``dep`` wins.
    """
    for lockfile, count in LOCKFILES:
        if (root / lockfile).is_file():
            found = count(root, dep)
            if found is not None:
                return found
    return None
