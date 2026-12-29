"""Files that two charters both claim."""

from __future__ import annotations

from itertools import pairwise
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.files import matches, nested_globs
from agent_practice_sprawl.findings import Finding

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.config import Config, Module

MISMATCH: Final = "charter-mismatch"
ASK_OVERSEER: Final = "ask the accountable overseer to change the charter"


def has_boundary_charter(module: Module) -> bool:
    """True when the module sets any boundary key."""
    unset = (None, None, None, None)
    keys = (module.may_import, module.public, module.external, module.layer)
    return keys != unset or bool(module.exceptions)


def owns_file(module: Module) -> str:
    return f'"{module.owns}"' if module.owns else "no owns sentence yet"


def _shared(cfg: Config, files: Sequence[str]) -> dict[tuple[str, ...], list[str]]:
    """The files of a boundary charter that two modules match, by those modules."""
    charters = [m for m in cfg.modules if has_boundary_charter(m)]
    judged = [m for m in cfg.modules if m.name not in CHARTERLESS_MODULES]
    shared: dict[tuple[str, ...], list[str]] = {}
    for path in files:
        if any(matches(path, m.paths) for m in charters):
            found = [m for m in judged if matches(path, m.paths)]
            if not all(nested_globs(a.paths, b.paths) for a, b in pairwise(found)):
                shared.setdefault(tuple(m.name for m in found), []).append(path)
    return shared


def overlap_findings(cfg: Config, files: Sequence[str]) -> list[Finding]:
    """Return a failing ``charter-mismatch`` per set of modules sharing files.

    It always fails, on purpose, whatever ``[sections.charter-mismatch]``
    says: an overlap is a config error, reported as a finding. Only files in the ``paths`` of a module with a boundary charter are
    scanned. ``tests`` and ``unassigned`` are skipped, and a module listed
    before one whose ``dir/**`` paths hold all of its own is allowed: that is
    ``agent-practice-sprawl init``'s nested layout, where the first match decides (ruling 13).
    """
    findings: list[Finding] = []
    for owners, paths in sorted(_shared(cfg, files).items()):
        quoted = "; ".join(
            f"{m.name} owns {owns_file(m)}" for m in cfg.modules if m.name in owners
        )
        detail = (
            f"{len(paths)} {'file' if len(paths) == 1 else 'files'}, such as "
            f"{paths[0]}, match the paths of "
            f"{', '.join(owners)} ({quoted}); each file belongs to one module, "
            f"so fix the paths or {ASK_OVERSEER}"
        )
        findings.append(
            Finding(MISMATCH, f"overlap {', '.join(owners)}", detail, "fail")
        )
    return findings
