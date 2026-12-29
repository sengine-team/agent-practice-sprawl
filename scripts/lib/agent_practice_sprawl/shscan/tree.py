"""Read shfmt's JSON syntax tree of one shell script into an ``ShFile``.

Only the node types ``FuncDecl`` and ``CallExpr`` matter, with ``source`` and
``.`` calls as the sourced files. Positions are ``Pos`` and ``End`` byte offsets.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.shscan.nodes import field, items, literal, objects, position

if TYPE_CHECKING:
    from collections.abc import Callable

SOURCE_COMMANDS: Final = frozenset({"source", "."})
CONDITIONALS: Final = frozenset({"IfClause", "WhileClause"})
DIRECTIVE: Final = re.compile(r"^\s*shellcheck\s.*?\bsource=(\S+)")


@dataclass(frozen=True)
class ShFunction:
    """A function definition; ``start`` and ``end`` are byte offsets that cover
    the whole definition and the comment lines directly above it."""

    name: str
    start: int
    end: int


@dataclass(frozen=True)
class ShFile:
    """One script: resolved sources, unresolved ``(line, text)`` sources,
    functions and ``(name, line)`` calls, in document order. ``error`` is
    shfmt's message for a script it cannot parse, or why the path could not be
    read; its tuples are then empty, and a consumer must report it."""

    path: str
    sources: tuple[str, ...]
    unresolved: tuple[tuple[int, str], ...]
    functions: tuple[ShFunction, ...]
    calls: tuple[tuple[str, int], ...]
    error: str = ""


@dataclass
class _Collected:
    sources: list[str]
    unresolved: list[tuple[int, str]]
    functions: list[ShFunction]
    calls: list[tuple[str, int]]


def _leading_comments(stmt: object) -> list[object]:
    """The comments on the lines directly above ``stmt``, shebang left out."""
    line = position(stmt, "Pos", "Line")
    above: list[object] = []
    for comment in reversed(items(stmt, "Comments")):
        if position(comment, "Pos", "Line") != line - len(above) - 1:
            continue
        text = field(comment, "Text")
        if position(comment, "Pos", "Offset") == 0 and str(text).startswith("!"):
            break
        above.insert(0, comment)
    return above


def _directive(stmt: object) -> str | None:
    """The path of a ``# shellcheck source=`` directive above ``stmt``."""
    found = None
    for comment in _leading_comments(stmt):
        text = field(comment, "Text")
        match = DIRECTIVE.match(text) if isinstance(text, str) else None
        if match is not None:
            found = match.group(1)
    return found


def _source(
    stmt: object, args: list[object], resolve: Callable[[str], str | None]
) -> str | int:
    """The resolved path of a ``source`` call, or its line when it does not resolve."""
    target = _directive(stmt) or literal(args[1])
    resolved = None if target is None else resolve(target)
    return position(stmt, "Pos", "Line") if resolved is None else resolved


def _call(
    data: bytes, stmt: object, into: _Collected, resolve: Callable[[str], str | None]
) -> None:
    args = items(field(stmt, "Cmd"), "Args")
    name = literal(args[0]) if args else None
    if name is None:
        return
    line = position(stmt, "Pos", "Line")
    into.calls.append((name, line))
    if name not in SOURCE_COMMANDS or len(args) < 2:
        return
    found = _source(stmt, args, resolve)
    if isinstance(found, str):
        into.sources.append(found)
        return
    start = position(args[1], "Pos", "Offset")
    end = position(args[-1], "End", "Offset")
    into.unresolved.append((found, data[start:end].decode(errors="replace")))


def _function(stmt: object) -> ShFunction:
    cmd = field(stmt, "Cmd")
    label = field(cmd, "Name")
    name = label.get("Value") if is_object(label) else None
    if not isinstance(name, str):
        raise ValueError("FuncDecl has no Name.Value")
    comments = _leading_comments(stmt)
    start = position(comments[0] if comments else cmd, "Pos", "Offset")
    return ShFunction(name, start, position(cmd, "End", "Offset"))


def _first_command(cmd: object, kind: object) -> object:
    """The statement a compound command runs first, on the line it starts on.

    shfmt attaches a directive to the whole command, but it speaks of the first
    ``source`` in it: the left side of a chain, or the condition of an ``if``,
    ``while`` or ``until``.
    """
    if kind == "BinaryCmd":
        return field(cmd, "X")
    if kind in CONDITIONALS:
        return next(iter(items(cmd, "Cond")), None)
    return None


def read_tree(
    path: str, data: bytes, tree: object, resolve: Callable[[str], str | None]
) -> ShFile:
    """Read ``tree``, shfmt's JSON for ``data``. ``resolve`` turns a sourced
    path into a repo-relative one, or None when it names no file in the repo.
    Raises ``ValueError`` when the tree is not shaped as shfmt writes it.
    """
    found = _Collected([], [], [], [])
    hints: dict[int, list[object]] = {}
    for node in objects(tree):
        cmd = node.get("Cmd")
        kind = cmd.get("Type") if is_object(cmd) else None
        first = _first_command(cmd, kind)
        if is_object(first):
            comments = hints.pop(id(node), None) or _leading_comments(node)
            if comments:
                hints[id(first)] = comments
        elif kind == "FuncDecl":
            found.functions.append(_function(node))
        elif kind == "CallExpr":
            if id(node) in hints:
                node = {**node, "Comments": hints.pop(id(node))}
            _call(data, node, found, resolve)
    return ShFile(
        path=path,
        sources=tuple(found.sources),
        unresolved=tuple(found.unresolved),
        functions=tuple(found.functions),
        calls=tuple(found.calls),
    )
