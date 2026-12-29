"""Follow every way through an exception handler, and what becomes of its error."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from agent_practice_sprawl.smells.error_flow import bound, carries, hands_on

if TYPE_CHECKING:
    from collections.abc import Sequence


class _Silent(NamedTuple):
    """The ways through a block on which nobody has learned of the error."""

    onward: bool
    """One goes on to the next statement."""
    away: bool
    """One leaves the handler, by ``return``, ``break`` or ``continue``."""


_REPORTED = _Silent(onward=False, away=False)
_NOTHING = _Silent(onward=True, away=False)


def _either(ways: Sequence[_Silent]) -> _Silent:
    return _Silent(any(w.onward for w in ways), any(w.away for w in ways))


@dataclass
class HandlerPaths:
    """One handler, with the names now bound to its error."""

    names: set[str]
    read_later: frozenset[str]
    """Names read outside the handler, so an error stored in one is seen."""

    def report(self, body: Sequence[ast.stmt]) -> bool:
        """Whether every way through ``body`` tells someone of the error."""
        return self.block(body) == _REPORTED

    def block(self, body: Sequence[ast.stmt]) -> _Silent:
        away = False
        for statement in body:
            way = self.statement(statement)
            away = away or way.away
            if not way.onward:
                return _Silent(onward=False, away=away)
        return _Silent(onward=True, away=away)

    def _branches(self, bodies: Sequence[Sequence[ast.stmt]]) -> _Silent:
        before, after, ways = set(self.names), set[str](), list[_Silent]()
        for body in bodies:
            self.names = set(before)
            ways.append(self.block(body))
            after |= self.names
        self.names = after
        return _either(ways)

    def statement(self, node: ast.stmt) -> _Silent:
        match node:
            case ast.Raise():
                way = _REPORTED
            case ast.Return(value=value):
                told = value is not None and carries(value, self.names)
                way = _Silent(onward=False, away=not told)
            case ast.Break() | ast.Continue():
                way = _Silent(onward=False, away=True)
            case (
                ast.Expr(value=value)
                | ast.Assign(targets=[ast.Name(id="_")], value=ast.Call() as value)
            ):
                # ``_ = write(...)`` only tells a type checker the result is unused.
                way = _REPORTED if hands_on(value, self.names) else _NOTHING
            case ast.Assign(value=value):
                way = self._store(node.targets, value)
            case ast.AnnAssign(value=ast.expr() as value):
                way = self._store([node.target], value)
            case ast.AugAssign(value=value) if carries(value, self.names):
                way = self._store([node.target], value)
            case ast.Try() | ast.TryStar():
                # What an inner handler reports is the inner error.
                way = self.block([*node.body, *node.orelse])
                last = self.block(node.finalbody)
                way = way if last.onward else last
            case _:
                way = self._branches(self._ways(node))
        return way

    def _ways(self, node: ast.stmt) -> list[list[ast.stmt]]:
        """The blocks of which ``node`` runs one; an empty one runs nothing."""
        ways: list[list[ast.stmt]] = [[]]
        match node:
            case ast.If(test=ast.Constant(value=value)):
                ways = [node.body if value else node.orelse]
            case ast.If():
                ways = [node.body, node.orelse]
            case ast.Match(cases=cases):
                ways = [[], *(case.body for case in cases)]
            case ast.With() | ast.AsyncWith():
                ways = [node.body]
            case ast.For(iter=over) if carries(over, self.names):
                self.names |= bound(node.target)
                ways = [node.body]
            case ast.For() | ast.AsyncFor() | ast.While():
                ways = [[], node.body]
            case _:
                pass
        return ways

    def _store(self, targets: Sequence[ast.expr], value: ast.expr) -> _Silent:
        """An error put in an object is seen; one in a name only if that is read."""
        held = carries(value, self.names)
        places = [part for target in targets for part in _places(target)]
        local = {place.id for place in places if isinstance(place, ast.Name)}
        self.names = self.names | local if held else self.names - local
        seen = len(local) < len(places) or not local.isdisjoint(self.read_later)
        return _REPORTED if held and seen else _NOTHING


def _places(target: ast.expr) -> list[ast.expr]:
    """What an assignment fills: names, or parts of an object."""
    if isinstance(target, ast.Tuple | ast.List):
        return [place for part in target.elts for place in _places(part)]
    return [target.value if isinstance(target, ast.Starred) else target]
