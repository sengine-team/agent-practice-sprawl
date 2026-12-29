"""Shims: modules that only re-export, or whose header carries a compat marker.

A module is a shim when 90% or more of its module-level statements are
re-exports (the ``arch-reexport-*`` and ``arch-import-python`` rules against
``arch-statement-*``), or when a compat marker comment
(``arch-compat-marker-*``) sits before its first statement, or when it calls
``warnings.warn(..., DeprecationWarning)`` at module level. A package's own ``__init__.py``, ``index.ts`` or ``mod.rs``
re-exports its API on purpose, so it is a shim only with a marker, or when its
folder is named compat, legacy or shim.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from agent_practice_sprawl.readers.astgrep import Match
    from agent_practice_sprawl.readers.graph import FileEdge

REEXPORT_SHARE: Final = 0.9
INDEX_NAMES: Final = frozenset(
    {
        "__init__.py",
        "index.ts",
        "index.tsx",
        "index.js",
        "index.mjs",
        "mod.rs",
        "lib.rs",
    }
)
SHIM_FOLDER: Final = re.compile(r"compat|legacy|shim", re.IGNORECASE)
EXPORT_RULE: Final = "surface-export-python"
"""The scan's rule for each name in a Python ``__all__``."""


@dataclass(frozen=True)
class Shim:
    """A re-export or compat module. ``importers`` is ``None`` when the import
    graph does not cover the file's language."""

    path: str
    importers: int | None


@dataclass
class _Module:
    """What the scan found in one file."""

    counts: Counter[str] = field(default_factory=Counter[str])
    lines: dict[str, list[int]] = field(default_factory=dict[str, list[int]])
    imports: list[list[str]] = field(default_factory=list[list[str]])
    exported: set[str] = field(default_factory=set[str])

    def add(self, match: Match) -> None:
        family = match.rule.rsplit("-", 1)[0]
        if match.rule == EXPORT_RULE:
            self.exported.add(match.captures.get("NAME", ""))
            return
        self.counts[family] += 1
        self.lines.setdefault(family, []).append(match.line)
        if family == "arch-import":
            self.imports.append(match.captures.get("NAMES", "").split(","))

    def marked(self) -> bool:
        """A deprecation warning anywhere, or a marker before the first statement."""
        first = min(self.lines.get("arch-statement", []), default=None)
        header = self.lines.get("arch-compat-marker", [])
        return self.counts["arch-deprecation"] > 0 or any(
            first is None or line < first for line in header
        )

    def reexports(self) -> int:
        """``__all__``, ``export ... from`` and ``pub use``, plus the Python
        from-imports that re-export (see ``_reexported``)."""
        loose = self.counts["arch-definition"] == 0
        found = sum(1 for names in self.imports if self._reexported(names, loose=loose))
        return self.counts["arch-reexport"] + found

    def _reexported(self, names: Sequence[str], *, loose: bool) -> bool:
        """A star import; every name aliased to itself or in ``__all__``; or
        any from-import in a module that defines no function or class."""
        if loose or list(names) == ["*"]:
            return True
        for name in names:
            base, _as, alias = (part.strip() for part in name.partition(" as "))
            if base != alias and (alias or base) not in self.exported:
                return False
        return True


def _is_shim(path: str, module: _Module) -> bool:
    posix = PurePosixPath(path)
    marked = module.marked()
    if posix.name in INDEX_NAMES and not SHIM_FOLDER.search(posix.parent.name):
        return marked
    statements = module.counts["arch-statement"]
    reexports = module.reexports()
    share = reexports / statements if statements else 0.0
    return marked or (reexports > 0 and share >= REEXPORT_SHARE)


def shims(
    matches: Sequence[Match],
    edges: Iterable[FileEdge],
    files: Sequence[str],
    *,
    graphed: Collection[str] | None = None,
) -> list[Shim]:
    """Return the shims among ``files``, with their importers among ``files``.

    Importers outside ``files``, such as tests, do not count. ``graphed``
    lists the files the import graph read; the others get ``importers``
    ``None``. Without it, every file is covered.
    """
    wanted = set(files)
    modules: dict[str, _Module] = {}
    for match in matches:
        if match.path in wanted and match.rule.startswith(("arch-", EXPORT_RULE)):
            modules.setdefault(match.path, _Module()).add(match)
    counts = Counter(
        e.imported for e in edges if e.importer in wanted and e.importer != e.imported
    )
    result: list[Shim] = []
    for path in sorted(modules):
        if not _is_shim(path, modules[path]):
            continue
        covered = graphed is None or path in graphed
        result.append(Shim(path, counts[path] if covered else None))
    return result
