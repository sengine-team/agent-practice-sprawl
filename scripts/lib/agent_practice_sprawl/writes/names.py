"""The names a Python import or a Rust ``use`` brings into a file."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.readers.capabilities import split_top_level

if TYPE_CHECKING:
    from collections.abc import Iterable

    from agent_practice_sprawl.readers.matches import Match


def python_bindings(imports: Iterable[Match]) -> dict[str, str]:
    """Read plain and from-import names. A separate rule captures import aliases."""
    bound: dict[str, str] = {}
    for match in imports:
        module = match.captures.get("M", "")
        names = match.captures.get("NAMES", "")
        if not names:
            bound[module] = module
            continue
        joiner = "" if module.endswith(".") else "."
        for name in names.split(","):
            original, _, alias = name.strip().partition(" as ")
            if original and original != "*":
                bound[(alias or original).strip()] = (
                    f"{module}{joiner}{original.strip()}"
                )
    return bound


def rust_uses(argument: str) -> dict[str, list[str]]:
    """Resolve nested Rust use trees, including aliases and self, but not globs."""
    bound: dict[str, list[str]] = {}

    def walk(prefix: list[str], tree: str) -> None:
        tree = tree.strip()
        if tree.endswith("}"):
            head, _, body = tree.partition("{")
            base = prefix + [p for p in head.split("::") if p.strip()]
            for item in split_top_level(body[:-1]):
                walk(base, item)
            return
        path, _, alias = tree.partition(" as ")
        segments = prefix + [p.strip() for p in path.split("::") if p.strip()]
        if segments and segments[-1] == "self":
            segments = segments[:-1]
        if not segments or segments[-1] == "*":
            return
        name = alias.strip() or segments[-1]
        if name != "_":
            bound[name] = segments

    walk([], " ".join(argument.split()))
    return bound
