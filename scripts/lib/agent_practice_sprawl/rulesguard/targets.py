"""Which generated rule files a tool call writes, for Claude, Codex and Grok."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_list
from agent_practice_sprawl.names import MARKER, STATE

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

SHELL_TOOLS: Final = frozenset({"Bash", "run_terminal_command", "run_command"})
PATCH_TOOLS: Final = frozenset({"apply_patch"})
EDIT_TOOLS: Final = frozenset(
    {
        "Write",
        "Edit",
        "MultiEdit",
        "NotebookEdit",
        "write",
        "search_replace",
        "write_file",
        "edit_file",
    }
)
PATH_KEYS: Final = ("file_path", "notebook_path", "target_file", "path", "Path")
REDIRECTS: Final = frozenset({">", ">>", ">|", "&>", "&>>"})
RAW_TARGET: Final = re.compile(
    r"(?:>>?\|?|&>>?|\btee(?:\s+-\S+)*)\s*['\"]?([^\s'\";|&<>()]+)"
)
PATCH_FILE: Final = re.compile(
    r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+?)\s*$", re.MULTILINE
)


def first(data: Mapping[str, object], *keys: str) -> object:
    """The value of the first of ``keys`` in ``data``; Grok sends camelCase twins."""
    for key in keys:
        if key in data:
            return data[key]
    return None


def _shell_targets(command: str) -> Iterator[str]:
    """The files a shell command redirects into or hands to ``tee``."""
    import shlex

    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    try:
        tokens = list(lexer)
    except ValueError:  # Unbalanced quotes, as in a heredoc body: scan the raw text.
        yield from RAW_TARGET.findall(command)
        return
    teeing = False
    for previous, token in zip(["", *tokens], tokens, strict=False):
        punctuation = bool(token) and token[0] in lexer.punctuation_chars
        if (previous in REDIRECTS and not punctuation) or (
            teeing and not punctuation and not token.startswith("-")
        ):
            yield token
        teeing = (teeing and not punctuation) or Path(token).name == "tee"


def _strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif is_list(value):
        yield from (item for item in value if isinstance(item, str))


def written(tool: str, tool_input: Mapping[str, object]) -> Iterator[str]:
    """The paths a tool call writes, as the call names them."""
    if tool in SHELL_TOOLS:
        for command in _strings(first(tool_input, "command", "CommandLine")):
            yield from _shell_targets(command)
    elif tool in PATCH_TOOLS:
        for value in tool_input.values():
            for text in _strings(value):
                yield from PATCH_FILE.findall(text)
    elif tool in EDIT_TOOLS:
        path = first(tool_input, *PATH_KEYS)
        if isinstance(path, str) and path:
            yield path


def _rule_path(path: Path) -> str | None:
    """``path`` from its repo root when it is under an opted-in ``.agent-practice-sprawl/rules``."""
    parts = path.parts
    if STATE not in parts:
        return None
    from agent_practice_sprawl.rulegen.charter import RULES_DIR

    rule_parts = tuple(RULES_DIR.split("/"))
    size = len(rule_parts)
    for start in range(len(parts) - size):
        if parts[start : start + size] == rule_parts:
            root = Path(*parts[:start])
            if (root / MARKER).is_file():
                return "/".join(parts[start:])
    return None


def generated(cwd: Path, given: str) -> str | None:
    """``given``'s path from its repo root when it is a generated rule file there.

    Both the path as written and the path with symlinks followed are checked.
    A file counts only when the folder holding ``.agent-practice-sprawl/rules`` has the
    opt-in marker.
    """
    path = cwd / given
    found = _rule_path(Path(os.path.normpath(path)))
    if found is not None:
        return found
    try:
        real = path.resolve(strict=False)
    except (OSError, RuntimeError):  # A link loop or unreadable folder: allow.
        return None
    return _rule_path(real)
