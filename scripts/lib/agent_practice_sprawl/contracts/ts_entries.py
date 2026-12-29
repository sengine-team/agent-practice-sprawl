"""The entry points of a TypeScript package, from its package.json."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, NamedTuple

from agent_practice_sprawl.contracts.ts_alternatives import (
    Alternative,
    entry_alternatives,
)
from agent_practice_sprawl.contracts.ts_exports import Exports, file_exports
from agent_practice_sprawl.contracts.ts_layout import Layout, emitted_file
from agent_practice_sprawl.jsonshape import is_object

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


class Entry(NamedTuple):
    """What one labelled entry exports, or ``None`` when it maps to no source."""

    subpath: str
    paths: tuple[str, ...]
    exports: Exports | None


def map_entries(package_dir: Path, out: Path, config: Layout) -> dict[str, Entry] | str:
    """Every entry point in ``package.json``, by its label.

    A built entry such as ``dist/canvas.d.ts`` is mapped to its one source,
    ``src/canvas.ts`` or ``src/canvas/index.ts``, and from there to the file
    ``tsc`` emitted for it. Alternatives with one label must all map. A string
    result says why there is nothing to map.
    """
    try:
        manifest: object = json.loads(
            (package_dir / "package.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return "package.json cannot be read"
    if not is_object(manifest):
        return "package.json cannot be read"
    labelled: dict[str, list[Alternative]] = {}
    for alternative in entry_alternatives(manifest):
        labelled.setdefault(alternative.label, []).append(alternative)
    entries = {
        label: _entry(package_dir, out, config, same)
        for label, same in labelled.items()
    }
    return entries or "package.json names no script entry point"


def _entry(
    package_dir: Path, out: Path, config: Layout, same: Sequence[Alternative]
) -> Entry:
    exports: Exports = {}
    mapped = True
    for alternative in same:
        found = [
            dts
            for path in alternative.paths
            if (dts := emitted_file(package_dir, out, config, path)) is not None
        ]
        mapped = mapped and bool(found)
        for dts in found:
            exports.update(file_exports(dts))
    paths = tuple(path for alternative in same for path in alternative.paths)
    return Entry(same[0].subpath, paths, exports if mapped else None)
