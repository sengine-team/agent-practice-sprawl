"""What the Python smell tools share when their output cannot be read."""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection


@dataclass
class UnparsedFiles:
    """Files a parser left out, keyed by the tool that could not read them."""

    by_tool: dict[str, set[str]] = field(default_factory=dict)
    _lock: threading.Lock = field(
        default_factory=threading.Lock, repr=False, compare=False
    )

    def add(self, tool: str, paths: Collection[str]) -> None:
        if paths:
            with self._lock:
                self.by_tool.setdefault(tool, set()).update(paths)

    def note_lines(self) -> list[str]:
        """One warning per file, naming the tool and the path."""
        return [
            f"{tool} left out {path}: cannot parse it"
            for tool, paths in sorted(self.by_tool.items())
            for path in sorted(paths)
        ]


class OutputError(ValueError):
    """A tool's output does not have the expected shape."""
