"""Which Python exception handlers pass the error on to someone.

Ruff's BLE001 reports every broad ``except`` that does not raise. One that logs
the error, returns it or stores it hides nothing, so it is not swallowed. Asking
what kind of error it is, with ``isinstance``, passes nothing on.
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


def _uses(node: ast.AST, name: str | None) -> bool:
    """Whether ``node`` hands on the error bound to ``name``, or logs the current one."""
    if isinstance(node, ast.Name):
        return node.id == name and isinstance(node.ctx, ast.Load)
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id == "isinstance":
            return False
        if _logs_current(node):
            return True
    if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name):
        targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
        if targets == ["_"]:
            return False
    return any(_uses(child, name) for child in ast.iter_child_nodes(node))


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
