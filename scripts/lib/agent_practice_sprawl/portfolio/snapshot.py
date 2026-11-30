"""Write and read the weekly portfolio snapshots.

``state`` is the portfolio state folder
(``$XDG_STATE_HOME/agent-practice-sprawl/portfolio``). Each snapshot is
``<YYYY-MM-DD>.json`` in it, and ``latest.json`` links to the newest written.
The Markdown report sits beside it as ``<YYYY-MM-DD>.md``, with ``latest.md``.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_object

if TYPE_CHECKING:
    from datetime import date

SNAPSHOT_NAME: Final = re.compile(r"\d{4}-\d{2}-\d{2}\.json")
FILE_MODE: Final = 0o644


def write_snapshot(state: Path, date: str, data: dict[str, object]) -> Path:
    """Store ``data`` as ``<date>.json`` and point ``latest.json`` at it."""
    text = json.dumps(data, indent=2, sort_keys=True) + "\n"
    return _write_dated(state, date, ".json", text)


def write_report(state: Path, date: str, text: str) -> Path:
    """Store the Markdown report as ``<date>.md`` and point ``latest.md`` at it."""
    return _write_dated(state, date, ".md", text)


def _write_dated(state: Path, date: str, suffix: str, text: str) -> Path:
    """Write ``<date><suffix>`` atomically and link ``latest<suffix>`` to it."""
    if not SNAPSHOT_NAME.fullmatch(f"{date}.json"):
        raise ValueError(f"snapshot date must be YYYY-MM-DD, got {date!r}")
    target = state / f"{date}{suffix}"
    state.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=state, suffix=".tmp")
    temp = Path(temp_name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        temp.chmod(FILE_MODE)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    _link_latest(state, target, f"latest{suffix}")
    return target


def _link_latest(state: Path, target: Path, name: str) -> None:
    link = state / name
    staged = state / f".{name}.tmp"
    staged.unlink(missing_ok=True)
    staged.symlink_to(target.name)
    staged.replace(link)


def _snapshot_names(state: Path) -> list[str]:
    """Snapshot file names in ``state``, newest first."""
    if not state.is_dir():
        return []
    return sorted(
        (p.name for p in state.iterdir() if SNAPSHOT_NAME.fullmatch(p.name)),
        reverse=True,
    )


def _read(state: Path, names: list[str]) -> list[dict[str, object]]:
    """Parse each named snapshot; a file that is not a JSON object is skipped.

    A half-written or hand-edited snapshot must not stop the scan.
    """
    loaded: list[dict[str, object]] = []
    for name in names:
        try:
            parsed: object = json.loads((state / name).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if is_object(parsed):
            loaded.append(parsed)
    return loaded


def load_snapshots(state: Path, weeks: int) -> list[dict[str, object]]:
    """Return up to ``weeks`` snapshots, newest first."""
    return _read(state, _snapshot_names(state)[: max(weeks, 0)])


def load_snapshots_since(state: Path, since: date) -> list[dict[str, object]]:
    """Return every snapshot dated on or after ``since``, newest first.

    A window in days, not a count of files, so several runs in one week
    cannot push older weeks out of it.
    """
    first = since.isoformat()
    return _read(state, [n for n in _snapshot_names(state) if n[:10] >= first])
