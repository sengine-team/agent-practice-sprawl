"""Which Python exception handlers pass the error on to someone.

Ruff's BLE001 reports every broad ``except`` that does not raise. One that logs
the error, returns it or stores it hides nothing, so it is not swallowed. Asking
what kind of error it is, in a test, a comparison or ``isinstance``, passes
nothing on.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


def _is_false(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and not node.value


def _logs_current(call: ast.Call) -> bool:
    """``logger.exception(...)`` or ``exc_info=True``, which find the error themselves."""
    method = call.func.attr if isinstance(call.func, ast.Attribute) else ""
    given = [k.value for k in call.keywords if k.arg == "exc_info"]
    return method == "exception" or any(not _is_false(value) for value in given)


def _given(node: ast.Call, name: str | None) -> list[ast.AST]:
    """What a call on its own line passes on; ``exc.close()`` passes nothing."""
    owner = node.func
    while isinstance(owner, ast.Attribute):
        owner = owner.value
    of_error = isinstance(owner, ast.Name) and owner.id == name
    return [
        *([] if of_error else [node.func]),
        *node.args,
        *(k.value for k in node.keywords),
    ]


def _only_asks(node: ast.AST) -> bool:
    """Whether ``node`` looks at the error and drops it, or only asks about it."""
    match node:
        case (
            ast.Compare()
            | ast.Expr(value=ast.Name() | ast.Attribute())
            | ast.Call(func=ast.Name(id="isinstance" | "issubclass" | "hasattr"))
            | ast.Assign(targets=[ast.Name(id="_")], value=ast.Name())
        ):
            return True
        case _:
            return False


def _parts(node: ast.AST, name: str | None) -> list[ast.AST]:
    """The parts of ``node`` that can hand the error on; a test only asks about it."""
    parts = [*ast.iter_child_nodes(node)]
    if isinstance(node, ast.If | ast.While | ast.IfExp):
        parts.remove(node.test)
    elif isinstance(node, ast.Match):
        parts.remove(node.subject)
    elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
        parts = _given(node.value, name)
    return [] if _only_asks(node) else parts


def _uses(node: ast.AST, name: str | None) -> bool:
    """Whether ``node`` hands on the error bound to ``name``, or logs the current one."""
    if isinstance(node, ast.Name):
        return node.id == name and isinstance(node.ctx, ast.Load)
    call = node.value if isinstance(node, ast.Expr) else node
    if isinstance(call, ast.Call) and _logs_current(call):
        return True
    return any(_uses(part, name) for part in _parts(node, name))


def _handlers(tree: ast.AST) -> Iterator[ast.ExceptHandler]:
    return (node for node in ast.walk(tree) if isinstance(node, ast.ExceptHandler))


def reporting_handlers(path: Path) -> set[int]:
    """The lines of each ``except`` clause in ``path`` whose body reports the error.

    None when the file cannot be read or parsed, so every finding there stays.
    """
    try:
        tree = ast.parse(path.read_bytes())
    except (OSError, SyntaxError, ValueError, RecursionError):
        return set()
    lines: set[int] = set()
    for handler in _handlers(tree):
        if any(_uses(statement, handler.name) for statement in handler.body):
            end = handler.type.end_lineno if handler.type else None
            lines.update(range(handler.lineno, (end or handler.lineno) + 1))
    return lines
