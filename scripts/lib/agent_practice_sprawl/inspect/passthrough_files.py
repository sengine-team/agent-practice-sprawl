"""Pass-through functions and middle-man classes.

The ``arch-passthrough-*`` rules find every function whose whole body is one
``return F(args)`` or ``F(args)``, and capture its parameter list and the
call's argument list as text. This module keeps those where the arguments are
exactly the function's own parameters, in order. How the text is compared:

- A leading ``self``, ``cls``, ``this`` or Rust ``self`` parameter is left
  out, and so is one leading argument of the same kind, so ``Base.m(self, a)``
  forwards ``a``.
- Annotations, defaults, ``?`` and ``mut`` are dropped; ``*args``, ``**kw``
  and ``...rest`` must be passed the same way.
- A C++ parameter drops its type, ``const``, ``&``, ``&&`` and default, and
  keeps the declarator name.
- A keyword argument ``a=a`` forwards ``a``. A keyword whose name differs from
  its value, such as ``a=b``, does not.
- An argument ``this->x`` forwards ``x``. ``std::forward<T>(x)`` and
  ``std::move(x)`` forward ``x``, including a leading ``::`` and nested
  template arguments. A bare ``move(x)`` or ``forward<T>(x)`` stays as written.
- Reordered, added, dropped or computed arguments are not a forward.
- A function with no parameters counts only when it calls a method on an
  object (the callee has a ``.`` or ``->``); a bare ``run()`` wrapper is an
  entry point.
- A callee built with arguments or a string of its own is not a forward:
  ``build_opener(HttpsOnly).open(request)`` or ``Path("/x").exists()``.
- Constructors, destructors, operators, ``virtual`` and ``override`` functions,
  and Python functions with a decorator that changes behavior, are left out
  by the rules.

A middle man is a class with at least two methods (``arch-method-*``) where
at least half are pass-throughs. A one-method class is its method's
pass-through finding already.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.inspect.abstractions import strip_generics
from agent_practice_sprawl.inspect.forwards import is_forward
from agent_practice_sprawl.readers.functions import innermost

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.readers.functions import FunctionMetric
    from agent_practice_sprawl.readers.matches import Match

PASSTHROUGH_PREFIX: Final = "arch-passthrough-"
METHOD_PREFIX: Final = "arch-method-"
MIDDLE_MAN_SHARE: Final = 0.5
MIN_METHODS: Final = 2


def _measured(matches: Sequence[Match], funcs: Sequence[FunctionMetric]) -> list[Match]:
    """Keep the matches that sit inside a function lizard measured."""
    by_path: dict[str, list[FunctionMetric]] = defaultdict(list)
    for f in funcs:
        by_path[f.path].append(f)
    return [
        m
        for m in matches
        if innermost(by_path.get(m.path, []), m.path, m.line) is not None
    ]


def _forwards(matches: Sequence[Match], funcs: Sequence[FunctionMetric]) -> list[Match]:
    found = [m for m in matches if m.rule.startswith(PASSTHROUGH_PREFIX)]
    return [m for m in _measured(found, funcs) if is_forward(m)]


def passthroughs(
    matches: Sequence[Match], funcs: Sequence[FunctionMetric]
) -> dict[str, int]:
    """Map each file to the number of its pass-through functions.

    A match counts only when it lies inside a function in ``funcs``, so the
    scan and the function list agree. Files with none are absent.
    """
    return dict(Counter(m.path for m in _forwards(matches, funcs)))


def middle_men(matches: Sequence[Match], funcs: Sequence[FunctionMetric]) -> list[str]:
    """Return ``path::Class`` for each class where at least half the methods forward.

    A class needs at least two methods. The result is sorted.
    """
    forwarding = {(m.path, m.line) for m in _forwards(matches, funcs)}
    methods = [m for m in matches if m.rule.startswith(METHOD_PREFIX)]
    totals: Counter[str] = Counter()
    delegating: Counter[str] = Counter()
    for m in _measured(methods, funcs):
        ident = f"{m.path}{ID_SEP}{strip_generics(m.captures['CLS']).strip()}"
        totals[ident] += 1
        delegating[ident] += (m.path, m.line) in forwarding
    return sorted(
        ident
        for ident, total in totals.items()
        if total >= MIN_METHODS and delegating[ident] >= total * MIDDLE_MAN_SHARE
    )
