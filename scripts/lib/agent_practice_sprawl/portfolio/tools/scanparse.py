"""Read a ScanCode ``--json-pp`` report into what it found in each file."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.portfolio.tools.scancache import Seen

if TYPE_CHECKING:
    from pathlib import Path


def _strings(item: dict[str, object], key: str, field: str) -> list[str]:
    """The ``field`` text of each entry of ``item[key]``."""
    entries = item.get(key)
    if not is_list(entries):
        return []
    texts = [e.get(field) for e in entries if is_object(e)]
    return [t.strip() for t in texts if isinstance(t, str) and t.strip()]


def _relative(path: str, folder: Path) -> str:
    """``path`` without the folder name ScanCode puts in front of it."""
    prefix = f"{folder.name}/"
    return path.removeprefix(prefix)


def _seen(entry: dict[str, object]) -> Seen:
    holders = tuple(dict.fromkeys(_strings(entry, "holders", "holder")))
    detected = entry.get("detected_license_expression_spdx")
    licenses = (detected,) if isinstance(detected, str) and detected else ()
    return Seen(holders, licenses)


def _clean(entry: dict[str, object]) -> bool:
    """True for a file entry ScanCode read without a per-file ``scan_errors`` entry."""
    errors = entry.get("scan_errors")
    return entry.get("type") == "file" and not (is_list(errors) and errors)


def parse_scancode(text: str, folder: Path) -> dict[str, Seen]:
    """What one ScanCode ``--json-pp`` report found, by file path, without files it could not scan cleanly. Raises ``ValueError`` for another shape."""
    data: object = json.loads(text)
    entries = data.get("files") if is_object(data) else None
    if not is_list(entries):
        raise ValueError("scancode output has no file list")
    found: dict[str, Seen] = {}
    for entry in entries:
        path = entry.get("path") if is_object(entry) else None
        if is_object(entry) and _clean(entry) and isinstance(path, str):
            found[_relative(path, folder)] = _seen(entry)
    return found
