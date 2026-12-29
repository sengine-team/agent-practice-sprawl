"""Tell a shell keyword from the same word used as a name, an argument or a pattern."""

from __future__ import annotations

import re
from typing import Final

WORD: Final = re.compile(r"\w+")
OPENS: Final = frozenset({"if", "elif", "else", "while", "for", "do", "case"})
"""Shell keywords that C or lizard counts as well."""
FOREIGN: Final = frozenset(
    {"catch", "class", "except", "finally", "foreach", "namespace"}
    | {"struct", "switch", "template", "try", "typedef", "union", "with"}
)
"""Words that open something in another language and are plain words in shell."""
_LEADS: Final = OPENS - {"for", "case"} | {"then", "until", "time", "coproc"}
"""Words a command may follow, so another keyword may too."""
_STARTS: Final = frozenset("\n;&|(){`!")
"""Characters a command may follow. A ``}`` is no end of a command in ``${x} for``."""
_GAP: Final = re.compile(r"(?:[ \t]|\\\n)*\Z")
_LAST_WORD: Final = re.compile(r"[^\s;&|(){}`!]+\Z")
_AFTER: Final = re.compile(r"[\s(\\;]|\Z")


def _starts_command(before: str) -> bool:
    """Whether a command, and so a keyword, may stand behind this text."""
    while True:
        before = _GAP.sub("", before)
        if not before or before[-1] in _STARTS:
            return True
        last = _LAST_WORD.search(before)
        if last is None or last[0] not in _LEADS | {"-p"}:
            return False
        before = before[: last.start()]


def _is_keyword(text: str, start: int, end: int) -> bool:
    if _AFTER.match(text, end) is None:
        return False
    line = text.rfind("\n", 0, start)
    while line > 0 and text[line - 1] == "\\":
        line = text.rfind("\n", 0, line)
    before = text[max(line, 0) : start]
    closes = text[start:end] in {"elif", "else", "do"}
    return _starts_command(before) or (closes and before.rstrip(" \t").endswith("}"))


def plain(text: str, start: int, end: int) -> str:
    """The word at ``start``, changed when C would wrongly read it as a keyword."""
    word = text[start:end]
    if word in FOREIGN or (word in OPENS and not _is_keyword(text, start, end)):
        return "_" + word[1:]
    return word
