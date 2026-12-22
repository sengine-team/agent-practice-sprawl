"""Check the charters themselves: ``charter-mismatch``, ``charter-empty`` and overlaps.

Only modules that set a boundary key (``config.BOUNDARY_KEYS``) are judged,
so a charter with none of them keeps today's behaviour. Both findings start
in observe mode: they warn unless ``[sections.<kind>]`` makes them fail. A
file in the ``paths`` of two modules, one of them with a boundary charter,
is a ``charter-mismatch`` that always fails: a config error reported as a
finding, so ``check`` and the Stop hook show it like any other.
"""

from __future__ import annotations

from itertools import pairwise
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import APP_CONSUMER, CHARTERLESS_MODULES
from agent_practice_sprawl.files import matches, nested_globs
from agent_practice_sprawl.findings import Finding

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agent_practice_sprawl.config import Config, Exception_, Module, Severity

MISMATCH: Final = "charter-mismatch"
EMPTY: Final = "charter-empty"
ASK_OVERSEER: Final = "ask the accountable overseer to change the charter"


def exception_applies(exception: Exception_, path: str) -> bool:
    """True when ``exception`` covers an import made from ``path``."""
    return exception.from_ is None or matches(path, (exception.from_,))


def has_boundary_charter(module: Module) -> bool:
    """True when the module sets any boundary key."""
    unset = (None, None, None, None)
    keys = (module.may_import, module.public, module.external, module.layer)
    return keys != unset or bool(module.exceptions)


def _owns(module: Module) -> str:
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
            f"{m.name} owns {_owns(m)}" for m in cfg.modules if m.name in owners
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


def _unlisted_importers(
    importer: Module, charted: Mapping[str, Module]
) -> dict[tuple[str, str], str]:
    """``may_import`` targets whose ``consumers`` leave ``importer`` out."""
    found: dict[tuple[str, str], str] = {}
    for name in importer.may_import or ():
        consumers = charted[name].consumers if name in charted else None
        if consumers is not None and importer.name not in consumers:
            found[importer.name, name] = (
                f"{importer.name} lists {name} in may_import, "
                f"but {name}'s consumers do not list {importer.name}"
            )
    return found


def _unlisted_targets(
    target: Module, charted: Mapping[str, Module]
) -> dict[tuple[str, str], str]:
    """``consumers`` whose ``may_import`` leaves ``target`` out."""
    found: dict[tuple[str, str], str] = {}
    for name in target.consumers or ():
        allowed = charted[name].may_import if name in charted else None
        if name != APP_CONSUMER and allowed is not None and target.name not in allowed:
            found[name, target.name] = (
                f"{target.name} lists {name} in consumers, "
                f"but {name}'s may_import does not list {target.name}"
            )
    return found


def _mismatches(charted: Mapping[str, Module]) -> dict[tuple[str, str], str]:
    """Map ``(importer, target)`` to why the two charters disagree.

    A target that sets no ``consumers``, and an importer that sets no
    ``may_import``, are not compared.
    """
    found: dict[tuple[str, str], str] = {}
    for module in charted.values():
        found |= _unlisted_importers(module, charted)
        found |= _unlisted_targets(module, charted)
    return found


def _severity(cfg: Config, kind: str) -> Severity:
    return cfg.section_severity.get(kind, "warn")


def charter_findings(cfg: Config, files: Sequence[str]) -> list[Finding]:
    """Return ``charter-mismatch`` and ``charter-empty`` findings.

    ``files`` is every listed file, source and tests. Overlapping ``paths``
    come first (``overlap_findings``).
    """
    charted = {m.name: m for m in cfg.modules if m.name not in CHARTERLESS_MODULES}
    findings = overlap_findings(cfg, files)
    for (importer, target), why in sorted(_mismatches(charted).items()):
        detail = (
            f"{target} (owns {_owns(charted[target])}): {why}; "
            f"{ASK_OVERSEER} so consumers mirrors may_import"
        )
        findings.append(
            Finding(
                MISMATCH, f"{importer} -> {target}", detail, _severity(cfg, MISMATCH)
            )
        )
    for module in filter(has_boundary_charter, charted.values()):
        # A test-only module has no source paths. Tests must never hide missing source.
        patterns = module.paths or module.tests
        if not any(matches(path, patterns) for path in files):
            field = "tests" if not module.paths and module.tests else "paths"
            detail = (
                f"{module.name} (owns {_owns(module)}): {field} "
                f"{', '.join(patterns) or '(none)'} match no file; "
                f"fix the paths or {ASK_OVERSEER}"
            )
            findings.append(Finding(EMPTY, module.name, detail, _severity(cfg, EMPTY)))
    return findings
