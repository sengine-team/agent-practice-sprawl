"""Which module may write a path."""

from __future__ import annotations

import posixpath
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from agent_practice_sprawl.config import Module
_GLOB_CHARS: Final = frozenset("*?[")
_TS_SUFFIXES: Final = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")


@dataclass(frozen=True)
class Claim:
    owner: str
    kind: str
    target: str

    def covers(self, kind: str, target: str) -> bool:
        if kind != self.kind:
            return False
        if kind == "fs":
            return matches(target, (self.target,))
        if kind == "env" and self.target.endswith("*"):
            return target.startswith(self.target[:-1])
        return target == self.target

    def specificity(self) -> int:
        parts = self.target.split("/")
        return sum(1 for p in parts if not _GLOB_CHARS & set(p))


def module_claims(modules: Iterable[Module]) -> list[Claim]:
    claims: list[Claim] = []
    for module in modules:
        for entry in module.owns_writes:
            kind, sep, target = entry.partition(":")
            if sep:
                claims.append(Claim(module.name, kind, target))
    return claims


def claim_owner(claims: Sequence[Claim], kind: str, target: str) -> str | None:
    covering = [c for c in claims if c.covers(kind, target)]
    best = max(covering, key=Claim.specificity, default=None)
    return None if best is None else best.owner


def _python_file(
    target: str, files: Collection[str], roots: Sequence[str]
) -> str | None:
    """The repo file of the longest leading part of a dotted module name."""
    parts = [p for p in target.split(".") if p]
    for end in range(len(parts), 0, -1):
        for base in (*roots, "src", ""):
            stem = posixpath.join(base, *parts[:end])
            for candidate in (f"{stem}.py", f"{stem}/__init__.py"):
                if candidate in files:
                    return candidate
    return None


def attribute_file(
    target: str, writer_path: str, files: Collection[str], roots: Sequence[str]
) -> str | None:
    """The repo file an ``attr`` target names, or ``None`` when no file is known."""
    if "/" in target:
        for suffix in _TS_SUFFIXES:
            for candidate in (f"{target}{suffix}", f"{target}/index{suffix}"):
                if candidate in files:
                    return candidate
        return None
    if "::" in target:
        return None
    if target.startswith("."):
        name = target.lstrip(".")
        folder = posixpath.dirname(writer_path)
        for _ in range(len(target) - len(name) - 1):
            folder = posixpath.dirname(folder)
        return _python_file(name, files, (folder,))
    return _python_file(target, files, (posixpath.dirname(writer_path), *roots))
