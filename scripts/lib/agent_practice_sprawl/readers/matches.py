"""Read ast-grep's JSON output into matches."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import relative_posix
from agent_practice_sprawl.jsonshape import is_list, is_object

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path
# Tokens ast-grep includes in a $$$ capture that are not captured names.
# Its JSON output gives no node kind, so comments are recognised by their text.
_PUNCTUATION: Final = frozenset({",", "(", ")"})
_COMMENT_STARTS: Final = ("#", "//", "/*")
_METAVARIABLE: Final = re.compile(r"[A-Z_][A-Z0-9_]*")


@dataclass(frozen=True)
class Match:
    """One ast-grep match.

    ``path`` is repo-relative POSIX and ``line`` is 1-based. ``captures`` maps
    metavariable names, without ``$``, to their text. A ``$$$`` capture holds
    the captured nodes joined with ``,``, with commas, parentheses and
    comments dropped. ``capture_lines`` maps each single-node capture to its
    1-based start line. ``end_line`` is the match's 1-based last line, 0 when
    unknown. ``byte_range`` is the zero-based, half-open byte span when known.
    """

    rule: str
    path: str
    line: int
    captures: dict[str, str]
    capture_lines: dict[str, int] = field(default_factory=dict[str, int])
    end_line: int = 0
    byte_range: tuple[int, int] | None = None


class OutputError(ValueError):
    """ast-grep's output does not have the expected shape."""


def _object(value: object, what: str) -> dict[str, object]:
    if not is_object(value):
        raise OutputError(f"{what} is not an object")
    return value


def _text(node: object, what: str) -> str:
    text = _object(node, what).get("text")
    if not isinstance(text, str):
        raise OutputError(f"{what} has no text")
    return text


def _metavariables(group: object, what: str) -> Iterator[tuple[str, object]]:
    """Yield the real metavariables of one ``metaVariables`` group.

    ast-grep also reports labels such as ``secondary`` here; they are skipped.
    """
    for name, value in _object(group, what).items():
        if _METAVARIABLE.fullmatch(name):
            yield name, value


def _is_name_token(text: str) -> bool:
    """False for the punctuation and comment nodes of a ``$$$`` capture."""
    return text not in _PUNCTUATION and not text.startswith(_COMMENT_STARTS)


def _start_line(node: object, what: str) -> int | None:
    """The 1-based start line of a captured node, or ``None`` when absent."""
    span = _object(node, what).get("range")
    if not is_object(span):
        return None
    start = span.get("start")
    line = start.get("line") if is_object(start) else None
    if not isinstance(line, int) or isinstance(line, bool):
        return None
    return line + 1


def _capture_lines(meta: object) -> dict[str, int]:
    if meta is None:
        return {}
    groups = _object(meta, "metaVariables")
    lines: dict[str, int] = {}
    for name, node in _metavariables(groups.get("single", {}), "single"):
        line = _start_line(node, name)
        if line is not None:
            lines[name] = line
    return lines


def _captures(meta: object) -> dict[str, str]:
    if meta is None:
        return {}
    groups = _object(meta, "metaVariables")
    captures: dict[str, str] = {}
    for name, node in _metavariables(groups.get("single", {}), "single"):
        captures[name] = _text(node, name)
    for name, nodes in _metavariables(groups.get("multi", {}), "multi"):
        if not is_list(nodes):
            raise OutputError(f"{name} is not a list")
        texts = (_text(node, name) for node in nodes)
        captures[name] = ",".join(t for t in texts if _is_name_token(t))
    for name, text in _metavariables(groups.get("transformed", {}), "transformed"):
        if not isinstance(text, str):
            raise OutputError(f"{name} is not text")
        captures[name] = text
    return captures


def _byte_range(offset: object) -> tuple[int, int] | None:
    if not is_object(offset):
        return None
    start, end = offset.get("start"), offset.get("end")
    if (
        isinstance(start, int)
        and not isinstance(start, bool)
        and isinstance(end, int)
        and not isinstance(end, bool)
        and 0 <= start <= end
    ):
        return start, end
    return None


def _match(data: object, root: Path, paths: dict[str, str]) -> Match:
    entry = _object(data, "match")
    rule, file = entry.get("ruleId"), entry.get("file")
    if not isinstance(rule, str) or not isinstance(file, str):
        raise OutputError("match has no rule id or file")
    span = _object(entry.get("range"), "range")
    line = _object(span.get("start"), "start").get("line")
    if not isinstance(line, int) or isinstance(line, bool):
        raise OutputError("match has no line")
    end = span.get("end")
    last = end.get("line") if is_object(end) else None
    path = paths.get(file)
    if path is None:
        path = paths[file] = relative_posix(file, root)
    return Match(
        rule=rule,
        path=path,
        line=line + 1,
        captures=_captures(entry.get("metaVariables")),
        capture_lines=_capture_lines(entry.get("metaVariables")),
        end_line=last + 1
        if isinstance(last, int) and not isinstance(last, bool)
        else 0,
        byte_range=_byte_range(span.get("byteOffset")),
    )


def parse_matches(text: str, root: Path) -> list[Match]:
    """Parse ``ast-grep scan --json=stream`` output, one JSON object per line.

    Raises ``ValueError`` (including ``json.JSONDecodeError``) when a line is
    not a match of the expected shape. Each file's relative path is worked
    out once: a file has many matches.
    """
    paths: dict[str, str] = {}
    # Not splitlines(): source text in the JSON may hold a raw U+2028 or form feed.
    return [
        _match(json.loads(line), root, paths)
        for line in text.split("\n")
        if line.strip()
    ]
