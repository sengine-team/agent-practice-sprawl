"""SPDX license expressions judged against the license table (``license_table``).

``judge`` reads an expression the way the table's rules say:

- ``A OR B`` takes the more permissive side, ``A AND B`` the stricter one.
- ``A WITH exception`` is the base license, relaxed only for an exception the
  table lists.
- A license no rule knows counts as ``none`` and is ``avoid``.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final, final

from agent_practice_sprawl.reuse.license_table import VERDICTS, Judgement

if TYPE_CHECKING:
    from agent_practice_sprawl.reuse.license_table import LicenseTable, Verdict
    from agent_practice_sprawl.reuse_config import Ship

_TOKEN: Final = re.compile(r"\(|\)|[^\s()]+")
_SUFFIXES: Final = ("-only", "-or-later")


def _unknown(token: str) -> Judgement:
    return Judgement("avoid", f"license {token!r} is not known: avoid")


def _family_judgement(family: str, ship: Ship, table: LicenseTable) -> Judgement | None:
    return table.rules.get(family, {}).get(ship)


def _normalize_id(token: str, table: LicenseTable) -> str:
    """Lower-case ``token``, resolve a known alias, drop ``+``, ``-only`` and ``-or-later``."""
    lowered = table.aliases.get(token.lower(), token).lower().rstrip("+")
    for suffix in _SUFFIXES:
        lowered = lowered.removesuffix(suffix)
    return lowered


def _judge_id(token: str, ship: Ship, table: LicenseTable) -> Judgement:
    name = _normalize_id(token, table)
    found = _family_judgement(name, ship, table)
    if found is None:
        found = _family_judgement(table.families.get(name, ""), ship, table)
    return found or _unknown(token)


def _rank(j: Judgement) -> int:
    return VERDICTS.index(j.verdict)


def _with_exception(
    base: Judgement, exception: str, ship: Ship, table: LicenseTable
) -> Judgement:
    """``base`` relaxed by a known ``exception``, else ``base`` as it is."""
    family = table.exceptions.get(exception.lower())
    relaxed = None if family is None else _family_judgement(family, ship, table)
    if relaxed is None or _rank(relaxed) >= _rank(base):
        return base
    return Judgement(
        relaxed.verdict, f"{relaxed.note} (WITH {exception})", relaxed.warn
    )


class _Syntax(ValueError):
    """The text is not an SPDX expression."""


@final
class _Parser:
    """Recursive descent over ``OR`` < ``AND`` < ``WITH``, judging as it reads."""

    def __init__(self, text: str, ship: Ship, table: LicenseTable) -> None:
        self.tokens: list[str] = _TOKEN.findall(text.replace("/", " OR "))
        self.at: int = 0
        self.ship: Ship = ship
        self.table: LicenseTable = table

    def _peek(self) -> str | None:
        return self.tokens[self.at] if self.at < len(self.tokens) else None

    def _take(self) -> str:
        token = self._peek()
        if token is None:
            raise _Syntax("expression ends early")
        self.at += 1
        return token

    def _is(self, word: str) -> bool:
        token = self._peek()
        return token is not None and token.upper() == word

    def parse(self) -> Judgement:
        found = self._or()
        if self._peek() is not None:
            raise _Syntax("text after the expression")
        return found

    def _or(self) -> Judgement:
        found = self._and()
        while self._is("OR"):
            self._take()
            found = min(found, self._and(), key=_rank)
        return found

    def _and(self) -> Judgement:
        found = self._atom()
        while self._is("AND"):
            self._take()
            found = max(found, self._atom(), key=_rank)
        return found

    def _atom(self) -> Judgement:
        token = self._take()
        if token == "(":
            inner = self._or()
            if self._take() != ")":
                raise _Syntax("missing )")
            return inner
        if token == ")" or token.upper() in {"AND", "OR", "WITH"}:
            raise _Syntax(f"unexpected {token}")
        found = _judge_id(token, self.ship, self.table)
        if self._is("WITH"):
            self._take()
            return _with_exception(found, self._take(), self.ship, self.table)
        return found


def _license_parts(expr: str, table: LicenseTable) -> list[str]:
    """The ``;``-separated parts of ``expr`` that name a license.

    A classifier such as ``OSI Approved :: MIT License`` keeps its last part,
    and a qualifier the table lists, such as ``DFSG approved``, is dropped.
    """
    parts = [part.rpartition("::")[2].strip() for part in expr.split(";")]
    return [part for part in parts if part and part.lower() not in table.qualifiers]


def _judge_part(part: str, ship: Ship, table: LicenseTable) -> Judgement:
    """One license name or expression; a comma list of them is judged together.

    ``BSD-3-Clause, Apache-2.0, dependency licenses`` means every license
    applies, so the strictest wins; qualifier phrases are dropped first. A name
    the table knows with a comma in it, such as ``Apache License, Version
    2.0``, is one license.
    """
    alias = table.aliases.get(part.lower())
    if alias is None and "," in part:
        pieces = _license_parts(part.replace(",", ";"), table)
        if not pieces:
            return _unknown(part)
        return max((_judge_part(p, ship, table) for p in pieces), key=_rank)
    try:
        return _Parser(alias or part, ship, table).parse()
    except _Syntax:
        return _unknown(part)


def judge(expr: str, ship: Ship, table: LicenseTable) -> Judgement:
    """Judge an SPDX expression, or a ``;``-separated list of license names.

    pip-licenses joins a package's license classifiers with ``;``. A package
    that lists two licenses lets its users pick one, so the most permissive
    part wins. Qualifier classifiers are not licenses and are dropped first. A
    name the table does not know, text that is not an expression, or a list of
    nothing but qualifiers is ``avoid``.
    """
    parts = _license_parts(expr, table)
    if not parts:
        return _unknown(expr)
    return min((_judge_part(part, ship, table) for part in parts), key=_rank)


def verdict(expr: str, ship: Ship, table: LicenseTable) -> Verdict:
    """The verdict for an SPDX expression when the repo ships as ``ship``."""
    return judge(expr, ship, table).verdict
