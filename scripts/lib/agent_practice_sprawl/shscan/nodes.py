"""Read the fields of a node in shfmt's JSON tree."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.jsonshape import is_list, is_object

if TYPE_CHECKING:
    from collections.abc import Iterator


def field(node: object, key: str) -> object:
    if not is_object(node):
        raise ValueError(f"expected an object holding {key}")
    return node.get(key)


def position(node: object, key: str, part: str) -> int:
    value = field(field(node, key), part)
    if not isinstance(value, int):
        raise ValueError(f"{key}.{part} is not a number")
    return value


def items(node: object, key: str) -> list[object]:
    value = field(node, key)
    if value is None:
        return []
    if not is_list(value):
        raise ValueError(f"{key} is not a list")
    return value


def objects(node: object) -> Iterator[dict[str, object]]:
    """Yield every JSON object in the tree, parents first, comments left out."""
    if is_object(node):
        yield node
        for key, value in node.items():
            if key != "Comments":
                yield from objects(value)
    elif is_list(node):
        for item in node:
            yield from objects(item)


def literal(word: object) -> str | None:
    """The word's text when it has no expansion in it, else None."""
    pieces: list[str] = []
    for part in items(word, "Parts"):
        kind = field(part, "Type")
        if kind == "DblQuoted":
            piece = literal(part)
        elif kind in {"Lit", "SglQuoted"}:
            value = field(part, "Value")
            piece = value if isinstance(value, str) else None
        else:
            piece = None
        if piece is None:
            return None
        pieces.append(piece)
    return "".join(pieces)
