"""Read the name of a C++ parameter."""

from __future__ import annotations

import re
from typing import Final

SELF: Final = frozenset({"self", "cls", "this", "&self", "&mut self", "mut self"})
OPENERS: Final = "([{<"
CLOSERS: Final = ")]}>"
_IDENT: Final = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_CPP_TYPE_WORDS: Final = frozenset(
    {
        "auto",
        "bool",
        "char",
        "char8_t",
        "char16_t",
        "char32_t",
        "class",
        "const",
        "consteval",
        "constexpr",
        "constinit",
        "double",
        "enum",
        "float",
        "int",
        "long",
        "short",
        "signed",
        "struct",
        "typename",
        "unsigned",
        "void",
        "volatile",
        "wchar_t",
    }
)
_TWO_WORDS: Final = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\s+[A-Za-z_][A-Za-z0-9_]*")


def _looks_cpp(name: str) -> bool:
    """True when ``name`` has a C++ type, qualifier, reference, pointer, or two words."""
    if re.search(r"[&*]|::", name):
        return True
    words = _IDENT.findall(name)
    if any(word in _CPP_TYPE_WORDS for word in words):
        return True
    return _TWO_WORDS.fullmatch(name) is not None


def _depth0_idents(text: str) -> list[tuple[str, int, int]]:
    """Identifiers that are outside ``()``, ``[]``, ``{}`` and ``<>``."""
    depth = 0
    found: list[tuple[str, int, int]] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char in OPENERS:
            depth += 1
            index += 1
            continue
        if char in CLOSERS:
            depth = max(depth - 1, 0)
            index += 1
            continue
        ident = _IDENT.match(text, index)
        if ident is None:
            index += 1
            continue
        if depth == 0:
            found.append((ident.group(), ident.start(), ident.end()))
        index = ident.end()
    return found


def _declarator_name(text: str) -> str:
    """The last depth-0 identifier that is not a type word or a ``::`` qualifier."""
    chosen = ""
    for word, start, end in _depth0_idents(text):
        if word in _CPP_TYPE_WORDS:
            continue
        if text.startswith("::", end) or text.endswith("::", 0, start):
            continue
        chosen = word
    return chosen


def cpp_parameter(name: str) -> str:
    """Keep the declarator name of a C++ parameter. Other languages stay as they are.

    An unnamed parameter such as ``const int&`` stays whole, so it cannot
    disappear and match a call with no arguments. Rust ``ref mut x`` and a
    brace pattern have no C++ type, qualifier, or pointer, so they stay too.
    """
    if name in SELF or name.startswith(("*", "**", "...")) or not _looks_cpp(name):
        return name
    return _declarator_name(name) or name
