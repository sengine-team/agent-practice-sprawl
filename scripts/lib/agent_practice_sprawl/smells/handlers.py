"""Which Python exception handlers pass the error on to someone.

Ruff's BLE001 reports every broad ``except`` that does not raise. One that logs
the error, returns it or stores it where it is read hides nothing, so it is not
swallowed. That must hold on every way through the handler: a report behind
``if verbose:`` leaves a silent way, and so does an early ``return``.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from agent_practice_sprawl.smells.handler_paths import HandlerPaths

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


type _Scope = ast.Module | ast.FunctionDef | ast.AsyncFunctionDef


def _reads(node: ast.AST, skip: ast.AST | None = None) -> Iterator[str]:
    """Every name ``node`` reads, leaving out what is under ``skip``."""
    if node is skip:
        return
    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
        yield node.id
    for child in ast.iter_child_nodes(node):
        yield from _reads(child, skip)


def _handlers(
    node: ast.AST, scope: _Scope
) -> Iterator[tuple[ast.ExceptHandler, _Scope]]:
    """Every handler under ``node``, with the function or module it runs in."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.ExceptHandler):
            yield child, scope
        is_scope = isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef)
        yield from _handlers(child, child if is_scope else scope)


def _shared(scope: _Scope) -> set[str]:
    """The names a function writes for others, by ``global`` or ``nonlocal``."""
    declared = (n for n in ast.walk(scope) if isinstance(n, ast.Global | ast.Nonlocal))
    return {name for node in declared for name in node.names}


def _reports(handler: ast.ExceptHandler, scope: _Scope, tree: ast.Module) -> bool:
    outside = _shared(scope) & set(_reads(tree, handler))
    read_later = frozenset(outside | set(_reads(scope, handler)))
    names = {handler.name} if handler.name else set[str]()
    return HandlerPaths(names, read_later).report(handler.body)


def reporting_handlers(path: Path) -> set[int]:
    """The lines of each ``except`` clause in ``path`` whose body reports the error.

    None when the file cannot be read or parsed, so every finding there stays.
    """
    try:
        tree = ast.parse(path.read_bytes())
    except (OSError, SyntaxError, ValueError, RecursionError):
        return set()
    lines: set[int] = set()
    for handler, scope in _handlers(tree, tree):
        if _reports(handler, scope, tree):
            end = handler.type.end_lineno if handler.type else None
            lines.update(range(handler.lineno, (end or handler.lineno) + 1))
    return lines
