"""The oldest Python a repo's files must run on, from its ``pyproject.toml``."""

from __future__ import annotations

import re
import tomllib
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_list, is_object

if TYPE_CHECKING:
    from pathlib import Path

type Version = tuple[int, int]
_MINIMUM: Final = re.compile(r"^\s*(?:>=|~=|==)\s*(3\.\d+)")
_CHECKERS: Final = ("basedpyright", "pyright")


def _pyproject(root: Path) -> dict[str, object]:
    try:
        return tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}


def _requires(data: dict[str, object]) -> str | None:
    project = data.get("project")
    spec = project.get("requires-python") if is_object(project) else None
    clauses = spec.split(",") if isinstance(spec, str) else []
    return next((m[1] for m in map(_MINIMUM.match, clauses) if m), None)


def requires_python(root: Path) -> str | None:
    """Return the ``X.Y`` minimum of ``[project] requires-python``, or ``None``.

    The minimum is the first ``>=``, ``~=`` or ``==`` clause, such as ``3.14``
    from ``>=3.14``. A missing or unreadable ``pyproject.toml``, no such key,
    or no such clause gives ``None``.
    """
    return _requires(_pyproject(root))


def _version(text: object) -> Version | None:
    found = re.fullmatch(r"(\d+)\.(\d+)", text) if isinstance(text, str) else None
    return (int(found[1]), int(found[2])) if found else None


def _environments(data: dict[str, object]) -> list[tuple[PurePosixPath, Version]]:
    """The folders a type checker is told to read as another Python, in order."""
    tools = data.get("tool")
    found: list[tuple[PurePosixPath, Version]] = []
    for name in _CHECKERS:
        checker = tools.get(name) if is_object(tools) else None
        listed = checker.get("executionEnvironments") if is_object(checker) else None
        for item in listed if is_list(listed) else []:
            root = item.get("root") if is_object(item) else None
            version = _version(item.get("pythonVersion")) if is_object(item) else None
            if isinstance(root, str) and version is not None:
                found.append((PurePosixPath(root), version))
    return found


class PythonTargets:
    """The oldest Python each file of one repo must run on."""

    def __init__(self, root: Path) -> None:
        data = _pyproject(root)
        self._minimum: Version | None = _version(_requires(data))
        self._environments: list[tuple[PurePosixPath, Version]] = _environments(data)

    def oldest(self, path: str) -> Version | None:
        """The type checker's version for the folder of ``path``, else the project's."""
        for folder, version in self._environments:
            if PurePosixPath(path).is_relative_to(folder):
                return version
        return self._minimum
