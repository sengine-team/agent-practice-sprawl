"""What a repo's manifests declare: package ids, its own name, direct dependencies.

A dependency's id is ``<ecosystem>:<package>``, with Python and Rust names in
one spelling. The manifests are ``pyproject.toml``, ``Cargo.toml`` and
``package.json``; each one that is missing or unreadable declares nothing.

Only what ships counts as a direct dependency: ``[dependency-groups]``, the
extras in ``DEV_EXTRAS``, Cargo's ``dev-dependencies`` and npm's
``devDependencies`` are left out.
"""

from __future__ import annotations

import json
import re
import tomllib
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_list, is_object

if TYPE_CHECKING:
    from pathlib import Path

ECOSYSTEMS: Final = ("python", "rust", "npm")
DEV_EXTRAS: Final = frozenset(
    {"dev", "test", "tests", "testing", "lint", "docs", "typing"}
)
"""``[project.optional-dependencies]`` names that hold tools, not shipped code."""
_NORMALIZE: Final = re.compile(r"[-_.]+")
_REQUIREMENT: Final = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")


def normal_name(name: str) -> str:
    """A Python or Rust package name in one spelling: lower case, ``-`` for ``_`` and ``.``."""
    return _NORMALIZE.sub("-", name).lower()


def ident(ecosystem: str, name: str) -> str:
    """``<ecosystem>:<package>``, with Python and Rust names in one spelling."""
    if ecosystem == "npm":
        return f"npm:{name}"
    return f"{ecosystem}:{normal_name(name)}"


def _table_of(value: object) -> dict[str, object]:
    return value if is_object(value) else {}


def _pyproject(root: Path) -> dict[str, object]:
    try:
        return tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def own_python(root: Path) -> str:
    """The repo's own package name from ``[project] name``, or an empty string."""
    name = _table_of(_pyproject(root).get("project")).get("name")
    return ident("python", name) if isinstance(name, str) else ""


def dev_extras(root: Path) -> list[str]:
    """The extras ``pyproject.toml`` declares whose names are in ``DEV_EXTRAS``."""
    project = _table_of(_pyproject(root).get("project"))
    extras = _table_of(project.get("optional-dependencies"))
    return sorted(name for name in extras if name.lower() in DEV_EXTRAS)


def package_name(root: Path) -> str:
    try:
        data: object = json.loads((root / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    name = data.get("name") if is_object(data) else None
    return name if isinstance(name, str) else ""


def _requirement_names(values: object) -> set[str]:
    if not is_list(values):
        return set()
    names: set[str] = set()
    for value in values:
        found = _REQUIREMENT.match(value) if isinstance(value, str) else None
        if found is not None:
            names.add(found.group(1))
    return names


def python_runtime(root: Path) -> frozenset[str]:
    """``[project] dependencies`` and the extras outside ``DEV_EXTRAS``, as ids."""
    project = _table_of(_pyproject(root).get("project"))
    names = _requirement_names(project.get("dependencies"))
    for name, group in _table_of(project.get("optional-dependencies")).items():
        if name.lower() not in DEV_EXTRAS:
            names |= _requirement_names(group)
    return frozenset(ident("python", name) for name in names)


def _cargo_names(table: dict[str, object]) -> set[str]:
    names: set[str] = set()
    for key, value in table.items():
        renamed = _table_of(value).get("package")
        names.add(renamed if isinstance(renamed, str) else key)
    return names


def _rust_direct(root: Path) -> set[str]:
    try:
        data = tomllib.loads((root / "Cargo.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    tables = [
        _table_of(data.get(key)) for key in ("dependencies", "build-dependencies")
    ]
    tables.append(_table_of(_table_of(data.get("workspace")).get("dependencies")))
    return {ident("rust", name) for table in tables for name in _cargo_names(table)}


def npm_runtime(root: Path) -> set[str]:
    """``dependencies`` and ``optionalDependencies`` of ``package.json``, as ids."""
    try:
        data: object = json.loads((root / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    table = _table_of(data)
    return {
        ident("npm", name)
        for key in ("dependencies", "optionalDependencies")
        for name in _table_of(table.get(key))
    }


def direct_dependencies(root: Path) -> frozenset[str]:
    """The ``<ecosystem>:<package>`` ids the repo's manifests declare themselves."""
    return frozenset(python_runtime(root) | _rust_direct(root) | npm_runtime(root))
