"""Read the path a Python expression names, from the source alone.

Nothing is executed: the expression is parsed with ``ast`` and only a small
set of path-building forms is understood. An undeclared-link scan uses it on
``sys.path`` entries and ``importlib`` file loads.
"""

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


def _evaluate(node: ast.expr, scope: Scope) -> Path | None:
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
            base = _evaluate(value, scope)
            named = None if base is None else base.parent
        case ast.Subscript():
            named = _parents(node, scope)
        case ast.BinOp(left=left, op=ast.Div(), right=right):
            named = _joined(_evaluate(left, scope), _evaluate(right, scope))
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
    base = _evaluate(source.value, scope)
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
        return None if node.args else _evaluate(node.func.value, scope)
    name = _dotted(node.func)
    if name in HOME_CALLS and not node.args:
        return Path.home()
    parts = [_evaluate(arg, scope) for arg in node.args]
    paths = [p for p in parts if p is not None]
    if not paths or len(paths) != len(parts):
        return None
    if name == "os.path.dirname" and len(paths) == 1:
        return paths[0].parent
    return Path(*paths) if name in PATH_CALLS else None


def _safe_evaluate(node: ast.expr, scope: Scope) -> Path | None:
    """``_evaluate``, but an expression nested too deeply to read gives ``None``."""
    try:
        return _evaluate(node, scope)
    except RecursionError:
        return None


def module_env(source: str, here: Path) -> dict[str, Path]:
    """Resolve the module-level ``NAME = <path expression>`` assignments, in order."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return {}
    scope = Scope(here, {})
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target, value = statement.targets[0], statement.value
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            target, value = statement.target, statement.value
        else:
            continue
        if not isinstance(target, ast.Name):
            continue
        named = _safe_evaluate(value, scope)
        if named is None:
            scope.env.pop(target.id, None)
        else:
            scope.env[target.id] = named
    return scope.env


def expression_path(expression: str, scope: Scope, root: Path) -> Path | None:
    """The absolute location a captured path expression names.

    A plain relative path is relative to the repo's root, where scripts run.
    An expression built on ``__file__`` is already absolute.
    """
    try:
        tree = ast.parse(f"({expression.strip()})", mode="eval")
    except (SyntaxError, ValueError, RecursionError):
        return None
    named = _safe_evaluate(tree.body, scope)
    if named is None:
        return None
    try:
        named = named.expanduser()
    except RuntimeError:
        return None  # no home folder to expand ~ against
    return named if named.is_absolute() else root / named
