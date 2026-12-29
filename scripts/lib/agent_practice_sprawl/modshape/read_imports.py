"""The imports a Python file reads, annotations written as strings included."""

from __future__ import annotations

import ast
import posixpath
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator


@dataclass(frozen=True)
class FromImport:
    """One ``from module import name as bound``."""

    level: int
    module: str
    name: str
    bound: str

    def module_is(self, target: PurePosixPath, importer: str) -> bool:
        """Whether the ``from`` part names ``target``, a module's path less its suffix."""
        parts = tuple(self.module.split(".")) if self.module else ()
        if self.level:
            above = str(PurePosixPath(importer).joinpath(*[".."] * self.level, *parts))
            return posixpath.normpath(above) == str(target)
        return target.parts[-len(parts) :] == parts


def imports_of(text: str) -> list[ast.Import | ast.ImportFrom]:
    """Every import in Python ``text``; none when it does not parse."""
    try:
        nodes = ast.walk(ast.parse(text))
    except SyntaxError:
        return []
    return [node for node in nodes if isinstance(node, ast.Import | ast.ImportFrom)]


def from_imports(text: str) -> list[FromImport]:
    """Each name that a ``from`` import in ``text`` binds."""
    return [
        FromImport(node.level, node.module or "", item.name, item.asname or item.name)
        for node in imports_of(text)
        if isinstance(node, ast.ImportFrom)
        for item in node.names
    ]


def _loaded(nodes: Iterable[ast.AST]) -> set[str]:
    return {
        n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
    }


def _annotation(node: ast.AST) -> ast.expr | None:
    if isinstance(node, ast.arg | ast.AnnAssign):
        return node.annotation
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return node.returns
    return None


def _quoted(annotation: ast.expr | None) -> Iterator[ast.expr]:
    """The expressions that an annotation writes as strings.

    The strings of ``Literal`` and the extra values of ``Annotated`` are data.
    """
    todo: list[ast.AST] = [] if annotation is None else [annotation]
    while todo:
        node = todo.pop()
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            try:
                yield ast.parse(node.value, mode="eval").body
            except SyntaxError:
                continue
        elif isinstance(node, ast.Subscript):
            todo.extend(_typed_parts(node))
        else:
            todo.extend(ast.iter_child_nodes(node))


def _typed_parts(node: ast.Subscript) -> list[ast.expr]:
    """The parts of a subscripted annotation that are types."""
    name = ast.unparse(node.value).rpartition(".")[2]
    if name == "Literal":
        return []
    if name == "Annotated" and isinstance(node.slice, ast.Tuple):
        return node.slice.elts[:1]
    return [node.value, node.slice]


def _names_read(node: ast.Import | ast.ImportFrom, loaded: set[str]) -> Iterator[str]:
    """The parts of the module and member names one import binds and ``loaded`` holds."""
    source = (node.module or "") if isinstance(node, ast.ImportFrom) else ""
    for alias in node.names:
        bound = alias.asname or alias.name.partition(".")[0]
        if alias.name == "*" or bound in loaded:
            yield from alias.name.split(".")
            yield from source.split(".")


def used_imports(text: str) -> frozenset[str]:
    """The module and member names of the imports that Python ``text`` reads.

    A star import binds names that cannot be told apart, so it gives ``*``.
    Text that does not parse reads nothing.
    """
    try:
        nodes = list(ast.walk(ast.parse(text)))
    except SyntaxError:
        return frozenset()
    loaded = _loaded(nodes)
    for node in nodes:
        for quoted in _quoted(_annotation(node)):
            loaded |= _loaded(ast.walk(quoted))
    imports = [n for n in nodes if isinstance(n, ast.Import | ast.ImportFrom)]
    return frozenset(name for n in imports for name in _names_read(n, loaded) if name)
