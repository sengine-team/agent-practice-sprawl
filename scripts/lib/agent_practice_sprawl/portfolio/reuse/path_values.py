"""What a path expression evaluates to, from the source alone."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from typing import Final

PATH_CALLS: Final = frozenset(
    {"Path", "pathlib.Path", "PurePath", "pathlib.PurePath", "os.path.join"}
    | {"str", "os.fspath", "os.path.abspath", "os.path.realpath", "os.path.normpath"}
    | {"os.path.expanduser"}
)


PATH_METHODS: Final = frozenset({"resolve", "absolute", "expanduser"})


HOME_CALLS: Final = frozenset({"Path.home", "pathlib.Path.home"})


@dataclass(frozen=True)
class Scope:
    """What a path expression can name: ``__file__`` and the names assigned so far."""

    here: Path
    env: dict[str, Path]


def _dotted(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return None if base is None else f"{base}.{node.attr}"
    return None


def evaluate(node: ast.expr, scope: Scope) -> Path | None:
    """The path an expression names, or ``None`` when it cannot be read from the source.

    Understood: string literals, ``__file__``, names assigned earlier,
    ``.parent``, ``.parents[n]``, ``/``, ``Path(...)``, ``Path.home()``,
    ``str(...)``, ``os.fspath``, ``os.path.join/dirname/abspath/realpath/
    normpath/expanduser`` and ``.resolve()``, ``.absolute()``, ``.expanduser()``.
    Nothing is executed.
    """
    match node:
        case ast.Constant(value=str() as text):
            named = Path(text)
        case ast.Name(id=name):
            named = scope.here if name == "__file__" else scope.env.get(name)
        case ast.Attribute(value=value, attr="parent"):
            base = evaluate(value, scope)
            named = None if base is None else base.parent
        case ast.Subscript():
            named = _parents(node, scope)
        case ast.BinOp(left=left, op=ast.Div(), right=right):
            named = _joined(evaluate(left, scope), evaluate(right, scope))
        case ast.Call():
            named = _evaluate_call(node, scope)
        case _:
            named = None
    return named


def _joined(left: Path | None, right: Path | None) -> Path | None:
    """``left / right``, or ``None`` when either side could not be read."""
    return None if left is None or right is None else left / right


def _parents(node: ast.Subscript, scope: Scope) -> Path | None:
    """``X.parents[n]`` with a literal integer ``n``."""
    source, index = node.value, node.slice
    if not (isinstance(source, ast.Attribute) and source.attr == "parents"):
        return None
    if not (isinstance(index, ast.Constant) and isinstance(index.value, int)):
        return None
    base = evaluate(source.value, scope)
    if base is None:
        return None
    try:
        return base.parents[index.value]
    except IndexError:
        return None


def _evaluate_call(node: ast.Call, scope: Scope) -> Path | None:
    if node.keywords:
        return None
    if isinstance(node.func, ast.Attribute) and node.func.attr in PATH_METHODS:
        return None if node.args else evaluate(node.func.value, scope)
    name = _dotted(node.func)
    if name in HOME_CALLS and not node.args:
        return Path.home()
    parts = [evaluate(arg, scope) for arg in node.args]
    paths = [p for p in parts if p is not None]
    if not paths or len(paths) != len(parts):
        return None
    if name == "os.path.dirname" and len(paths) == 1:
        return paths[0].parent
    return Path(*paths) if name in PATH_CALLS else None
