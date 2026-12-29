"""Read the cells of a small Markdown table."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Sequence

NUMBER: Final = re.compile(r"\d[\d,]*")
INLINE_CODE: Final = re.compile(r"`[^`]*`")
ALIGNMENT: Final = re.compile(r"^:?-{1,}:?$")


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
