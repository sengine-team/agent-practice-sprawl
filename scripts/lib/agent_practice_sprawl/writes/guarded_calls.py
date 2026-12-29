"""Read what a write call does, and to which path."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from agent_practice_sprawl.readers.matches import Match
_MKDIR: Final = frozenset(
    {
        "mkdir",
        "makedirs",
        "mkdirSync",
        "create_dir",
        "create_dir_all",
        "create_directory",
        "create_directories",
    }
)
_DELETE: Final = frozenset(
    {
        "remove",
        "removedirs",
        "unlink",
        "unlinkSync",
        "rmdir",
        "rmdirSync",
        "rmtree",
        "rm",
        "rmSync",
        "remove_file",
        "remove_dir",
        "remove_dir_all",
        "remove_all",
    }
)
_CALLEE_SPLIT: Final = re.compile(r"\.|::|->")
_WRAPPED: Final = re.compile(
    r"^(?:(?:pathlib\.)?(?:Pure)?Path|(?:std::path::)?Path(?:Buf)?::(?:new|from))\((?P<arg>.*)\)$",
    re.DOTALL,
)
_SPACE: Final = re.compile(r"\s+")


def normalize(text: str) -> str:
    """A path expression without spaces, a leading ``&`` or a ``Path`` wrapper."""
    text = _SPACE.sub("", text).removeprefix("&")
    while (wrapped := _WRAPPED.match(text)) is not None:
        text = wrapped["arg"].removeprefix("&")
    return text


def operation(callee: str) -> str:
    """``mkdir``, ``delete`` or ``write`` for a write's callee or command name."""
    name = _CALLEE_SPLIT.split(callee)[-1]
    if name in _MKDIR:
        return "mkdir"
    return "delete" if name in _DELETE else "write"


def rule_for(state: str, op: str) -> str | None:
    """The race a write of kind ``op`` makes under a guard of ``state``, if any."""
    if state == "access":
        return "toctou-access"
    if state == "absent":
        return {"mkdir": "toctou-mkdir", "write": "toctou-create"}.get(op)
    return {"delete": "toctou-delete", "write": "toctou-replace"}.get(op)


def written(match: Match) -> frozenset[str]:
    """The normalized path expressions a ``write-fs-*`` match writes."""
    captures = match.captures
    texts = [captures.get("T", ""), captures.get("U", "")]
    command = captures.get("CMD", "")
    if command:
        texts.extend(command.split()[1:])
    return frozenset(normalize(t) for t in texts if t)
