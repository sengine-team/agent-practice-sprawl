"""What a file's text says about ``module-cohesion``: how it starts, what it defines."""

from __future__ import annotations

import ast
import posixpath
import re
import tomllib
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Sequence

_NAMED: Final = re.compile(
    r"(__main__|conftest|setup|manage|noxfile|asgi|wsgi)\.py"
    r"|.+\.config\.[cm]?[jt]s|.+\.d\.[cm]?ts"
)
_STARTS: Final = re.compile(
    r"""\A\#!|^if\s+(__name__\s*==\s*(["'])__main__\2|(["'])__main__\3\s*==\s*__name__)""",
    re.MULTILINE,
)
# A test runner's setup file, named in its config rather than imported.
_TEST_SETUP: Final = re.compile(
    r"(.*/)?((tests?|__tests__)/setup|setupTests)\.[cm]?[jt]sx?"
)
_DEFINITIONS: Final = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def started_by_name(path: str, read: Callable[[str], str]) -> bool:
    """A known file name, a ``#!`` line or a ``__main__`` guard."""
    if _NAMED.fullmatch(PurePosixPath(path).name) or _TEST_SETUP.fullmatch(path):
        return True
    return _STARTS.search(read(path)) is not None


def _table(value: object) -> dict[str, object]:
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def script_files(pyproject: str, roots: Sequence[str]) -> frozenset[str]:
    """The files that ``[project.scripts]`` and ``gui-scripts`` may start."""
    try:
        data = tomllib.loads(pyproject)
    except tomllib.TOMLDecodeError:
        return frozenset()
    project = _table(data.get("project"))
    tables = (project.get("scripts"), project.get("gui-scripts"))
    targets = [v for t in tables for v in _table(t).values()]
    stems = [
        posixpath.join(root, *v.partition(":")[0].strip().split("."))
        for v in targets
        if isinstance(v, str)
        for root in (*roots, "src", "")
    ]
    endings = (".py", "/__init__.py", "/__main__.py")
    return frozenset(f"{stem}{end}" for stem in stems for end in endings)


def without_started(
    files: Collection[str],
    linked: Collection[str],
    read: Callable[[str], str],
    roots: Sequence[str],
) -> list[str]:
    """``files`` without those that nothing links to a module and that are started by name."""
    scripts = script_files(read("pyproject.toml"), roots)
    return [
        p
        for p in files
        if p in linked or not (p in scripts or started_by_name(p, read))
    ]


def has_own_code(text: str) -> bool:
    """Whether Python ``text`` defines a function or class, also inside ``if`` or ``try``.

    A dunder function, such as a lazy re-export's ``__getattr__``, is not one.
    Text that does not parse shows nothing.
    """
    try:
        todo: list[ast.AST] = [ast.parse(text)]
    except SyntaxError:
        return False
    while todo:
        node = todo.pop()
        if isinstance(node, _DEFINITIONS):
            if not node.name.startswith("__"):
                return True
        else:
            todo.extend(ast.iter_child_nodes(node))
    return False
