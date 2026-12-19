"""Judge import edges against charters: ``may_import``, ``public``, ``external``,
``layer`` and the dated ``exceptions`` (plan 12).

Edges touching no module, ``unassigned`` or ``tests``, and edges inside one
module, are skipped. Charter breaks fail and exception notices warn by
default. ``edge_counts`` feeds the ``boundary-edges`` ratchet.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.boundaries.charters import (
    ASK_OVERSEER,
    exception_applies,
    has_boundary_charter,
)
from agent_practice_sprawl.config import (
    CHARTERLESS_MODULES,
    declares_public_import,
    residual_pair_id,
)
from agent_practice_sprawl.edgecheck.edges import BOUNDARY
from agent_practice_sprawl.edgecheck.rules import judged, owner_of, owns
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.lines import is_declared_import

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence, Set
    from datetime import date

    from agent_practice_sprawl.config import Config, Exception_, Module
    from agent_practice_sprawl.edgecheck.edges import Edge, Lang

EDGE_SECTION: Final = "boundary-edges"
EDGE_SECTION_FULL: Final = "boundary-edges-full"
EXCEPTION_KIND: Final = "boundary-exception"
RUST_PREFIX: Final = "crate::"
STEM_FILES: Final = frozenset({"__init__", "mod"})
"""Files that stand for their folder: ``b/__init__.py`` is ``b``, ``b/mod.rs`` is ``crate::b``."""
ALL_LANGS: Final[frozenset[Lang]] = frozenset({"python", "ts", "rust", "shell", "cpp"})
SUFFIX_LANGS: Final[Mapping[str, Lang]] = {
    ".py": "python",
    ".ts": "ts",
    ".tsx": "ts",
    ".js": "ts",
    ".mjs": "ts",
    ".cjs": "ts",
    ".rs": "rust",
    ".sh": "shell",
    ".bash": "shell",
    **dict.fromkeys((".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx"), "cpp"),
}
PACKAGE_LANGS: Final[frozenset[Lang]] = frozenset({"python", "ts", "rust"})
"""What a bare name such as ``requests`` or ``serde`` may be imported from."""


def module_langs(
    cfg: Config, files: Iterable[str], shell: Iterable[str] = ()
) -> dict[str, set[Lang]]:
    """The languages each module's files are written in; ``shell`` adds scripts with no suffix."""
    owner = owner_of(cfg)
    found: dict[str, set[Lang]] = {}
    for path in files:
        lang = SUFFIX_LANGS.get(PurePosixPath(path).suffix)
        if lang is not None:
            found.setdefault(owner(path), set()).add(lang)
    for path in shell:
        found.setdefault(owner(path), set()).add("shell")
    return found


def _target_langs(target: str) -> frozenset[Lang]:
    """The languages an exception's ``import`` can be written for."""
    if target.startswith(RUST_PREFIX):
        return frozenset({"rust"})
    lang = SUFFIX_LANGS.get(PurePosixPath(target).suffix)
    if lang is not None and "/" in target:
        return frozenset({lang})
    if "/" in target and not target.startswith("@"):
        return frozenset({"ts", "shell"})
    return frozenset({"python"}) if "." in target else PACKAGE_LANGS


def edge_counts(cfg: Config, edges: Iterable[Edge]) -> dict[str, int]:
    """Count crossings that still need baseline credit.

    A pair counts when either module has a boundary charter, so a design can
    set a target for imports into a module as well as out of it. Pairs of
    modules with none of the new keys keep today's behaviour: no count.
    A pair that can exempt imports uses a separate identity even when the
    current graph has zero public imports between those modules.
    """
    modules = {m.name: m for m in cfg.modules if m.name not in CHARTERLESS_MODULES}
    charted = {m.name for m in modules.values() if has_boundary_charter(m)}
    owner = owner_of(cfg)
    pairs: dict[str, set[tuple[str, str]]] = {}
    for edge in edges:
        if edge.external:
            continue
        src, dst = owner(edge.src_file), owner(edge.dst)
        if (
            src == dst
            or src not in modules
            or dst not in modules
            or not {src, dst} & charted
        ):
            continue
        importer, target = modules[src], modules[dst]
        if is_declared_import(cfg, importer, target, edge.dst):
            continue
        pair = (
            residual_pair_id(src, dst)
            if declares_public_import(cfg, importer, target)
            else f"{src}->{dst}"
        )
        pairs.setdefault(pair, set()).add((edge.src_file, edge.dst))
    return {pair: len(files) for pair, files in sorted(pairs.items())}


def _stem(path: str) -> str:
    pure = PurePosixPath(path).with_suffix("")
    return (pure.parent if pure.name in STEM_FILES else pure).as_posix()


def target_matches(target: str, edge: Edge) -> bool:
    """True when an exception's ``import`` names the edge's target.

    A package name, and a TypeScript, shell or C++ path, must be equal. A dotted
    Python module or a ``crate::`` path matches the end of the file's path.
    """
    if edge.external or edge.lang in ("ts", "shell", "cpp"):
        return edge.dst == target
    if edge.lang == "rust":
        if not target.startswith(RUST_PREFIX):
            return False
        tail = target.removeprefix(RUST_PREFIX).replace("::", "/")
    else:
        tail = target.replace(".", "/")
    stem = _stem(edge.dst)
    return stem == tail or stem.endswith(f"/{tail}")


def _excuse(importer: Module, edge: Edge) -> Exception_ | None:
    for exception in importer.exceptions:
        if exception_applies(exception, edge.src_file) and target_matches(
            exception.import_, edge
        ):
            return exception
    return None


def _exception_finding(
    cfg: Config, module: Module, exception: Exception_, why: str
) -> Finding:
    detail = (
        f"{module.name} (owns {owns(module)}): the exception for {exception.import_} "
        f"{why}; remove it from exceptions, or {ASK_OVERSEER}"
    )
    severity = cfg.section_severity.get(EXCEPTION_KIND, "warn")
    return Finding(
        EXCEPTION_KIND, f"{module.name}: {exception.import_}", detail, severity
    )


def _unmatched(
    cfg: Config,
    used: set[tuple[str, Exception_]],
    scanned: Set[Lang],
    present: Mapping[str, Set[Lang]] | None,
) -> list[Finding]:
    """Exceptions that excuse no import, judged only when this run read every
    language the exception could be about: its target's form, narrowed to
    the languages of its module's files when ``present`` gives them."""
    found: list[Finding] = []
    for module in cfg.modules:
        for exception in module.exceptions:
            langs = _target_langs(exception.import_)
            if present is not None:
                langs &= present.get(module.name, set())
            if not langs or not langs <= scanned or (module.name, exception) in used:
                continue
            why = "matches no import that breaks the charter"
            found.append(_exception_finding(cfg, module, exception, why))
    return found


def boundary_findings(
    cfg: Config,
    edges: Sequence[Edge],
    today: date,
    *,
    scanned: Set[Lang] = ALL_LANGS,
    present: Mapping[str, Set[Lang]] | None = None,
) -> list[Finding]:
    """Return one ``boundary`` finding per import that breaks its charter, and a
    ``boundary-exception`` per exception that has expired or matches nothing.

    An edge an exception covers passes until the exception's ``expires`` date.
    ``scanned`` names the languages this run read, and ``present`` the
    languages of each module's files (``module_langs``); "matches nothing"
    is judged only for exceptions whose languages were all read.
    """
    modules = {m.name: m for m in cfg.modules}
    owner = owner_of(cfg)
    severity = cfg.section_severity.get(BOUNDARY, "fail")
    found: dict[tuple[str, str], Finding] = {}
    used: set[tuple[str, Exception_]] = set()
    for edge in sorted(edges):
        verdict = judged(cfg, modules, edge, owner)
        if verdict is None:
            continue
        importer, detail = verdict
        excuse = _excuse(importer, edge)
        if excuse is None:
            ident = f"{edge.src_file} -> {edge.dst}"
            found.setdefault(
                (BOUNDARY, ident), Finding(BOUNDARY, ident, detail, severity)
            )
            continue
        used.add((importer.name, excuse))
        if excuse.expires < today:
            why = f"expired on {excuse.expires.isoformat()}"
            late = _exception_finding(cfg, importer, excuse, why)
            found.setdefault((late.kind, late.identity), late)
    for late in _unmatched(cfg, used, scanned, present):
        found.setdefault((late.kind, late.identity), late)
    return [found[key] for key in sorted(found)]
