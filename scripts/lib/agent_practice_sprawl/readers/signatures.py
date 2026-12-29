"""Which parameters of a Python method its base class fixes."""

from __future__ import annotations

import ast

type Function = ast.FunctionDef | ast.AsyncFunctionDef


def last_name(node: ast.expr) -> str | None:
    """``name`` for ``name``, ``a.name`` and ``name[...]``, else ``None``."""
    if isinstance(node, ast.Subscript):
        return last_name(node.value)
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else None


def parameters(func: Function) -> list[ast.arg]:
    args = func.args
    every = (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg)
    return [arg for arg in every if arg is not None]


def _methods(cls: ast.ClassDef) -> list[Function]:
    return [
        f for f in cls.body if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef)
    ]


def _overridden(
    name: str, cls: ast.ClassDef, classes: dict[str, ast.ClassDef]
) -> Function | None:
    """The method ``name`` that ``cls`` inherits from a class of the same file."""
    others = {key: value for key, value in classes.items() if value is not cls}
    for base in map(last_name, cls.bases):
        parent = others.get(base or "")
        if parent is None:
            continue
        own = next((f for f in _methods(parent) if f.name == name), None)
        if (found := own or _overridden(name, parent, others)) is not None:
            return found
    return None


def inherited_parameters(tree: ast.AST) -> dict[int, set[str]]:
    """Each overriding method's ``def`` line, with the parameters its base fixes.

    The base method says which when its class is in this file. For a method
    marked ``@override`` whose base is elsewhere, all of them are taken as
    fixed. A constructor may take what it likes, so it is never listed.
    """
    classes = {c.name: c for c in ast.walk(tree) if isinstance(c, ast.ClassDef)}
    fixed: dict[int, set[str]] = {}
    for cls in classes.values():
        for method in _methods(cls):
            base = _overridden(method.name, cls, classes)
            marked = "override" in map(last_name, method.decorator_list)
            if method.name != "__init__" and (base is not None or marked):
                fixed[method.lineno] = {p.arg for p in parameters(base or method)}
    return fixed
