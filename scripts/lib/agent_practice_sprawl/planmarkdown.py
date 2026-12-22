"""Read Markdown plans: sections outside code fences and small tables."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence

NUMBER: Final = re.compile(r"\d[\d,]*")
INLINE_CODE: Final = re.compile(r"`[^`]*`")
HEADING: Final = re.compile(r"^##\s+(.*?)\s*#*\s*$")
ALIGNMENT: Final = re.compile(r"^:?-{1,}:?$")
FENCES: Final = ("```", "~~~")


@dataclass(frozen=True)
class Section:
    title: str
    lines: tuple[str, ...]


def _fence_marker(line: str) -> str | None:
    stripped = line.lstrip()
    for marker in FENCES:
        if stripped.startswith(marker):
            return marker
    return None


def _fenced_indexes(
    lines: Sequence[str], *, strict: bool = False
) -> tuple[set[int], bool]:
    """Return the indexes inside closed fences and whether a fence remains open.

    A fence closes on the same marker that opened it. An unclosed fence is
    treated as no fence at all, so a stray marker never hides the rest of the
    plan. Raw comparisons require the full opening marker and an otherwise
    blank closing line.
    """
    hidden: set[int] = set()
    opened: tuple[int, str] | None = None
    for index, line in enumerate(lines):
        marker = _fence_marker(line)
        if marker is None:
            continue
        if opened is None:
            if strict:
                stripped = line.lstrip()
                marker = stripped[: len(stripped) - len(stripped.lstrip(marker[0]))]
            opened = (index, marker)
        elif _closes_fence(line, marker, opened[1], strict=strict):
            hidden.update(range(opened[0], index + 1))
            opened = None
    return hidden, opened is not None


def _closes_fence(line: str, marker: str, opening: str, *, strict: bool) -> bool:
    if not strict:
        return marker == opening
    stripped = line.lstrip()
    return stripped.startswith(opening) and not stripped.lstrip(marker[0]).strip()


def unfenced(text: str) -> list[tuple[int, str]]:
    """Return ``(line number, line)`` for each line outside a code fence."""
    lines = text.splitlines()
    hidden, _ = _fenced_indexes(lines)
    return [(i + 1, line) for i, line in enumerate(lines) if i not in hidden]


def raw_sections(text: str, prefixes: Sequence[str]) -> dict[str, str] | None:
    """Keep complete source slices, or reject ambiguous sections and open fences."""
    lines = text.splitlines()
    hidden, opened = _fenced_indexes(lines, strict=True)
    if opened:
        return None
    headings = [
        (index, match.group(1).casefold())
        for index, line in enumerate(lines)
        if index not in hidden and (match := HEADING.match(line))
    ]
    raw = text.splitlines(keepends=True)
    sections: dict[str, str] = {}
    end = len(raw)
    for start, title in reversed(headings):
        for prefix in prefixes:
            if title.startswith(prefix.casefold()):
                if prefix in sections:
                    return None
                sections[prefix] = "".join(raw[start:end])
        end = start
    return sections


def split_sections(text: str) -> list[Section]:
    """Split the text at each ``## `` heading, ignoring code fences."""
    found: list[tuple[str, list[str]]] = []
    for _, line in unfenced(text):
        heading = HEADING.match(line)
        if heading:
            found.append((heading.group(1), []))
        elif found:
            found[-1][1].append(line)
    return [Section(title, tuple(lines)) for title, lines in found]


def find_section(sections: Sequence[Section], title: str) -> Section | None:
    wanted = title.casefold()
    for section in sections:
        if section.title.casefold().startswith(wanted):
            return section
    return None


def _scan_cells(line: str) -> list[str]:
    """Split at pipes that are not escaped and not inside a backtick span."""
    cells: list[str] = []
    current: list[str] = []
    in_code = False
    skip = False
    for index, char in enumerate(line):
        if skip:
            skip = False
        elif char == "\\" and line[index + 1 : index + 2] == "|":
            current.append("|")
            skip = True
        elif char == "`":
            in_code = not in_code
            current.append(char)
        elif char == "|" and not in_code:
            cells.append("".join(current))
            current = []
        else:
            current.append(char)
    cells.append("".join(current))
    return [cell.strip() for cell in cells]


def split_cells(line: str) -> list[str]:
    """Return a table row's cells without the outer pipes."""
    stripped = line.strip()
    cells = _scan_cells(stripped)
    if stripped.startswith("|"):
        cells = cells[1:]
    if stripped.endswith("|") and cells and not cells[-1]:
        cells = cells[:-1]
    return cells


def table_rows(lines: Sequence[str]) -> list[list[str]]:
    """Return the first Markdown table's rows, header first, without alignment rows."""
    rows: list[list[str]] = []
    for line in lines:
        if line.strip().startswith("|"):
            row = split_cells(line)
            if not all(ALIGNMENT.match(cell) for cell in row):
                rows.append(row)
        elif rows:
            break
    return rows


def clean(cell: str) -> str:
    return cell.replace("`", "").replace("*", "").strip()


def words(text: str) -> int:
    return len(text.split())


def strip_inline_code(line: str) -> str:
    return INLINE_CODE.sub("", line)


def number(cell: str) -> int | None:
    """Return the cell's number: commas dropped, the largest of a range, a leading sign kept."""
    tokens = [int(t.replace(",", "")) for t in NUMBER.findall(cell)]
    if not tokens:
        return None
    if len(tokens) == 1 and cell.lstrip().startswith("-"):
        return -tokens[0]
    return max(tokens)
