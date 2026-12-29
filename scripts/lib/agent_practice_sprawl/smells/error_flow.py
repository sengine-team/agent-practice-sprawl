"""Whether a value carries a caught error, and whether a statement hands it on.

These are the plain cases. What cannot be told from the code counts as not
handed on, so the finding stays.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.smells.log_calls import is_quiet, logs_current

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

type Names = Collection[str]

ONLY_ASK: Final = frozenset(
    {"isinstance", "issubclass", "hasattr", "callable", "bool", "len", "id", "hash"}
)
"""Calls whose result no longer holds the error."""
NO_EFFECT: Final = ONLY_ASK | {"str", "repr", "type", "format", "getattr", "vars", "dir"}  # fmt: skip
"""Calls that do nothing with what they are given but return a value."""
_COMPREHENSIONS: Final = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)


def _arguments(call: ast.Call) -> list[ast.expr]:
    return [*call.args, *(keyword.value for keyword in call.keywords)]


def bound(target: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}


def _any(nodes: Iterable[ast.expr], names: Names) -> bool:
    return any(carries(node, names) for node in nodes)


def _built_from(
    node: ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp, names: Names
) -> bool:
    """A comprehension's own loop variables hide outer names of the same spelling."""
    inner = set(names)
    for loop in node.generators:
        if carries(loop.iter, inner):
            inner |= bound(loop.target)
        else:
            inner -= bound(loop.target)
    if isinstance(node, ast.DictComp):
        return _any((node.key, node.value), inner)
    return carries(node.elt, inner)


def carries(node: ast.expr, names: Names) -> bool:
    """Whether the value of ``node`` holds an error that one of ``names`` is bound to."""
    match node:
        case ast.Name(id=name):
            return name in names
        case ast.Compare() | ast.Lambda() | ast.UnaryOp(op=ast.Not()):
            return False
        case ast.IfExp(body=body, orelse=orelse):
            return carries(body, names) and carries(orelse, names)
        case ast.Call(func=ast.Name(id=name)) if name in ONLY_ASK:
            return False
        case _ if isinstance(node, _COMPREHENSIONS):
            return _built_from(node, names)
        case _:
            parts = [*ast.iter_child_nodes(node)]
            parts += [part.value for part in parts if isinstance(part, ast.keyword)]
            return _any((part for part in parts if isinstance(part, ast.expr)), names)


def hands_on(node: ast.expr, names: Names) -> bool:
    """Whether a value on a line of its own gives the error to someone.

    ``print(exc)`` and ``log.bind(error=exc).warning("no")`` do. ``str(exc)``,
    ``exc.close()`` and a debug log do not.
    """
    if isinstance(node, ast.Await):
        return hands_on(node.value, names)
    if isinstance(node, ast.Yield | ast.YieldFrom):
        return node.value is not None and carries(node.value, names)
    if not isinstance(node, ast.Call):
        return False
    if is_quiet(node) or (
        isinstance(node.func, ast.Name) and node.func.id in NO_EFFECT
    ):
        return False
    if logs_current(node) or _any(_arguments(node), names):
        return True
    func = node.func
    return isinstance(func, ast.Attribute) and hands_on(func.value, names)
