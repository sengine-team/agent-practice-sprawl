"""What a file's text says about ``module-cohesion``: how it starts, what it defines."""

from __future__ import annotations

import ast
import re
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Callable

_NAMED: Final = re.compile(
    r"(__main__|conftest|setup|manage|noxfile|asgi|wsgi)\.py"
    r"|.+\.config\.[cm]?[jt]s|.+\.d\.[cm]?ts"
)
_STARTS: Final = re.compile(
    r"""\A\#!|^if\s+(__name__\s*==\s*(["'])__main__\2|(["'])__main__\3\s*==\s*__name__)""",
    re.MULTILINE,
)
_DEFINITIONS: Final = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def started_by_name(path: str, read: Callable[[str], str]) -> bool:
    """A known file name, a ``#!`` line or a ``__main__`` guard."""
    if _NAMED.fullmatch(PurePosixPath(path).name):
        return True
    return _STARTS.search(read(path)) is not None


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
