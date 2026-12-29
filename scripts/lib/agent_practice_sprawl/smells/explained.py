"""Leave out an ignored failure whose reason is written beside it.

Whether a comment says why a failure does not matter cannot be read from its
words: "remove the file" does not, and "the file may be gone" does. So the
reason carries a marker, ``# may fail: <reason>``, after the command or in the
comment block directly above it.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.readers.matches import Match

RULE: Final = "smell-or-true"
MIN_WORDS: Final = 3
_TRAILING: Final = re.compile(
    r"(?:[)\"'`};\s]|\b(?:fi|done|esac)\b)*(?<=\s)#(?P<text>.*)"
)
"""What may close a command before its comment starts."""
_MARKED: Final = re.compile(r"[#\s]*may fail:(?P<why>.*)", re.IGNORECASE)
_LATER: Final = re.compile(r"\s*(?:TODO|FIXME|XXX|HACK)\b", re.IGNORECASE)
_WORD: Final = re.compile(r"[A-Za-z0-9]+")


def _reason(comment: str) -> bool:
    """Whether a comment is marked and says something, more than a promise to look."""
    marked = _MARKED.match(comment)
    if marked is None or _LATER.match(marked["why"]):
        return False
    return len(_WORD.findall(marked["why"])) >= MIN_WORDS


def _reason_above(lines: Sequence[str], line: int) -> bool:
    """Whether a reason starts in the whole-line comments just above 1-based ``line``."""
    block: list[str] = []
    for text in reversed(lines[: line - 1]):
        if not text.lstrip().startswith("#"):
            break
        block.insert(0, text.strip().lstrip("#"))
        if _MARKED.match(block[0]):
            return _reason(" ".join(block))
    return False


def _explained(source: bytes, match: Match) -> bool:
    if match.byte_range is None:
        return False
    rest = source[match.byte_range[1] :].split(b"\n", 1)[0].decode(errors="replace")
    trailing = _TRAILING.match(rest)
    if trailing is not None and _reason(trailing["text"]):
        return True
    lines = source.decode(errors="replace").split("\n")
    return _reason_above(lines, match.line)


def without_explained(root: Path | None, matches: Sequence[Match]) -> Sequence[Match]:
    """``matches`` less each ``|| true`` whose reason is in a comment beside it.

    Without ``root`` the source cannot be read, so every match stays.
    """
    if root is None:
        return matches
    sources: dict[str, bytes] = {}
    kept: list[Match] = []
    for match in matches:
        if match.rule.startswith(RULE):
            if match.path not in sources:
                sources[match.path] = (root / match.path).read_bytes()
            if _explained(sources[match.path], match):
                continue
        kept.append(match)
    return kept
