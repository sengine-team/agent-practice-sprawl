"""Parameters of interface stubs, found with the stdlib ``ast``.

A stub is a function whose body is only ``...``, ``pass``, a docstring or
``raise NotImplementedError``, one decorated ``@abstractmethod`` or
``@overload``, or a method of a class deriving from ``Protocol``. Vulture
reports their unused parameters, which only name the interface.
"""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from pathlib import Path

STUB_DECORATORS: Final = frozenset({"abstractmethod", "overload"})


def _is_filler(stmt: ast.stmt, index: int) -> bool:
    """``pass``, ``...``, a leading docstring or ``raise NotImplementedError``."""
    if isinstance(stmt, ast.Pass):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant):
        value = stmt.value.value
        return value is Ellipsis or (index == 0 and isinstance(value, str))
    if isinstance(stmt, ast.Raise):
        raised = stmt.exc.func if isinstance(stmt.exc, ast.Call) else stmt.exc
        return isinstance(raised, ast.Name) and raised.id == "NotImplementedError"
    return False


def _is_stub(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """A body of only ``...``, ``pass``, a docstring or ``raise NotImplementedError``."""
    return all(_is_filler(stmt, i) for i, stmt in enumerate(func.body))


def _last_name(node: ast.expr) -> str | None:
    """``name`` for ``name``, ``a.name`` and ``name[...]``, else ``None``."""
    if isinstance(node, ast.Subscript):
        return _last_name(node.value)
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else None


def _declares_stub(
    func: ast.FunctionDef | ast.AsyncFunctionDef, in_protocol: bool
) -> bool:
    decorated = any(_last_name(d) in STUB_DECORATORS for d in func.decorator_list)
    return decorated or in_protocol or _is_stub(func)


def _stub_params(tree: ast.AST) -> set[tuple[int, str]]:
    """Line and name of parameters of interface stubs: stub bodies, abstract, overload, Protocol."""
    found: set[tuple[int, str]] = set()

    def visit(node: ast.AST, in_protocol: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
                if _declares_stub(child, in_protocol):
                    args = child.args
                    every = (*args.posonlyargs, *args.args, *args.kwonlyargs)
                    found.update(
                        (a.lineno, a.arg)
                        for a in (*every, args.vararg, args.kwarg)
                        if a
                    )
                visit(child, False)
            elif isinstance(child, ast.ClassDef):
                bases = {_last_name(b) for b in child.bases}
                visit(child, "Protocol" in bases)
            else:
                visit(child, in_protocol)

    visit(tree, False)
    return found


def stub_params(path: Path) -> set[tuple[int, str]]:
    """Stub parameters of ``path`` as (line, name); none when it cannot be read or parsed."""
    try:
        return _stub_params(ast.parse(path.read_text(encoding="utf-8")))
    except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):
        return set()
