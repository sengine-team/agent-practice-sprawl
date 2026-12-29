"""Leave out an ignored failure whose reason is written beside it.

The ``or-true`` smell asks for the reason in a comment. A comment after the
command is about that command, so any sentence counts. A comment on the lines
directly above usually says what the command does, so it counts only when it
also speaks of failing.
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
_DIRECTIVE: Final = re.compile(r"[#\s]*(?:shellcheck|shfmt)\b", re.IGNORECASE)
_WORD: Final = re.compile(r"[A-Za-z0-9]+")
_FAILING: Final = re.compile(
    r"\|\| true|\b(?:errexit|set -e|non-?zero|best.effort|no match\w*|fails|"
    r"exit(?:s|ed)? (?:status|code|with|non|[1-9])|"
    r"(?:a|any|if|when|may|might|can|could|must|should|will|would|not|to|on) fail\w*|"
    r"(?:may|might|can|could|will|if|when|is|are|be) (?:\w+ ){0,2}?"
    r"(?:missing|absent|gone|empty|optional|ignored|already)|"
    r"ignore (?:\w+ ){0,2}?(?:errors?|failures?)|"
    r"not (?:block|exist|found|installed|present|running|there))\b",
    re.IGNORECASE,
)
"""Words for a command that may fail, not for one that lists failures or a status."""


def _reason(comment: str) -> bool:
    return not _DIRECTIVE.match(comment) and len(_WORD.findall(comment)) >= MIN_WORDS


def _comment_above(lines: Sequence[str], line: int) -> str:
    """The block of whole-line comments that ends just above 1-based ``line``."""
    first = line - 1
    while first > 0 and lines[first - 1].lstrip().startswith("#"):
        first -= 1
    block = [text.strip() for text in lines[first : line - 1]]
    return " ".join(text for text in block if not _DIRECTIVE.match(text))


def _explained(source: bytes, match: Match) -> bool:
    if match.byte_range is None:
        return False
    rest = source[match.byte_range[1] :].split(b"\n", 1)[0].decode(errors="replace")
    trailing = _TRAILING.match(rest)
    if trailing is not None and _reason(trailing["text"]):
        return True
    lines = source.decode(errors="replace").split("\n")
    above = _comment_above(lines, match.line)
    return _reason(above) and _FAILING.search(above) is not None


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
