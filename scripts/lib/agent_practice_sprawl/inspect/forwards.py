"""Whether a function only hands its parameters on."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.inspect.cpp_parameters import (
    CLOSERS,
    OPENERS,
    SELF,
    cpp_parameter,
)

if TYPE_CHECKING:
    from agent_practice_sprawl.readers.matches import Match
_ARROW: Final = re.compile(r"->|=>")
_FORWARDED: Final = re.compile(
    r"^(?:::)?std::(?:forward\s*<.*>|move)\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)$"
)

_CHOSEN: Final = re.compile(r"""[\w\])>]\s*\(\s*[^\s)]|["']""")
"""A call with arguments, or a string, inside a callee: ``open_with(X).send``."""
_CAST: Final = re.compile(
    r"\b(?:static|dynamic|const|reinterpret)_cast\s*<[^()]*>\s*\(|"
    r"(?<![\w.])(?:\w+\.)?cast\((?:[^()\[\],]|\[[^()]*?\])+,"
)
"""The start of a cast up to its value: it renames a type and chooses nothing."""


def split_list(text: str) -> list[str]:
    """Split a parameter or argument list on its top-level commas.

    The outer parentheses are removed. ``<`` ``>`` nest too, for Rust and
    TypeScript generics; a list that nests wrongly just fails to match.
    """
    body = text.strip()
    if body.startswith("(") and body.endswith(")"):
        body = body[1:-1]
    parts: list[str] = []
    depth, start = 0, 0
    flat = _ARROW.sub("  ", body)
    for index, char in enumerate(flat):
        if char in OPENERS:
            depth += 1
        elif char in CLOSERS:
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(body[start:index].strip())
            start = index + 1
    parts.append(body[start:].strip())
    return [p for p in parts if p]


def _bare(text: str) -> str:
    """Cut an annotation or default: ``a: int = 3`` becomes ``a``.

    A C++ ``::`` qualifier is not an annotation, so it stays for ``cpp_parameter``.
    """
    return re.split(r"\s*(?:(?<!:):(?!:)|=(?!=))", text, maxsplit=1)[0].strip()


def _argument_text(part: str) -> str:
    """Drop ``this->`` and treat ``std::forward`` or ``std::move`` as the inner name."""
    text = part.strip()
    forwarded = _FORWARDED.fullmatch(text)
    if forwarded is not None:
        return forwarded.group(1)
    return re.sub(r"^this\s*->\s*", "", text)


def _calls_on_object(callee: str) -> bool:
    return "." in callee or "->" in callee


def parameter_names(text: str) -> list[str]:
    """The comparable name of each parameter, without self, markers or types."""
    names: list[str] = []
    for part in split_list(text):
        if part in {"*", "/"}:
            continue
        name = _bare(part).removesuffix("?")
        name = re.sub(r"^(mut|readonly)\s+", "", name)
        name = cpp_parameter(name)
        if name:
            names.append(name)
    return names[1:] if names and names[0] in SELF else names


def argument_names(text: str) -> list[str]:
    """The comparable name of each argument; ``a=a`` is ``a``, ``a=b`` is ``a=b``."""
    names: list[str] = []
    for part in split_list(text):
        part = _argument_text(part)
        keyword, equals, value = part.partition("=")
        same = equals and not value.startswith("=") and keyword.strip() == value.strip()
        names.append(keyword.strip() if same else part)
    return names[1:] if names and names[0] in SELF else names


def is_forward(match: Match) -> bool:
    """True when the call passes exactly the function's own parameters in order.

    A function that builds what it calls, as ``Path("/x").exists()`` does,
    adds a choice of its own, so it is not a forward.
    """
    callee = match.captures.get("CALLEE", "")
    if _CHOSEN.search(_CAST.sub("(", callee)):
        return False
    params = parameter_names(match.captures.get("PARAMS", ""))
    args = argument_names(match.captures.get("ARGS", ""))
    if params != args:
        return False
    return bool(params) or _calls_on_object(callee)
