"""Find where a string, a command or a line of a shell script ends."""

from __future__ import annotations

import re
from typing import Final

_LINE: Final = re.compile(r"[^\n]*")
_QUOTED: Final = re.compile(r"'[^']*'")
_ANSI_START: Final = re.compile(r"(?<!\\)\$'")
_ANSI_QUOTED: Final = re.compile(r"'(?:[^'\\]|\\.)*'", re.DOTALL)


def end_of(pattern: re.Pattern[str], text: str, at: int) -> int:
    found = pattern.match(text, at)
    return found.end() if found else len(text)


def line_end(text: str, at: int) -> int:
    return end_of(_LINE, text, at)


def single_quote_end(text: str, at: int) -> int:
    """The end of ``'...'``, or of ``$'...'``, where a backslash escapes a quote."""
    ansi = _ANSI_START.match(text, at - 1)
    return end_of(_ANSI_QUOTED if ansi else _QUOTED, text, at)


def double_quote_end(text: str, at: int) -> int:
    """The end of a double-quoted string, past the strings in its ``$(...)``."""
    while at < len(text):
        if text[at] == '"':
            return at + 1
        at = _past(text, at)
    return len(text)


def command_end(text: str, at: int) -> int:
    """The end of a ``$(...)`` or a ``(...)`` inside one."""
    while at < len(text):
        char = text[at]
        if char == ")":
            return at + 1
        if char == "'":
            at = single_quote_end(text, at)
        elif char == '"':
            at = double_quote_end(text, at + 1)
        else:
            at = command_end(text, at + 1) if char == "(" else _past(text, at)
    return len(text)


def _past(text: str, at: int) -> int:
    """Past one character of a string, an escape or a whole ``$(...)``."""
    if text.startswith("$(", at):
        return command_end(text, at + 2)
    return at + (2 if text[at] == "\\" else 1)
