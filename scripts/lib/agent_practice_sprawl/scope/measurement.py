"""Turn the scope signals into section values for the ratchet.

The ``scope`` source fills five sections, all keyed ``<module>::<name>``:

- ``module-cluster``: ``<module>::clusters``, the number of clusters with at
  least 3 files. Every scoped module carries it, even at 0, so a module with
  no entry in the baseline is a new module (Ruling Y).
- ``module-capability`` and ``module-consumer``: one identity per capability
  or consumer, valued 1. Names the module's charter lists are left out.
- ``module-surface``: ``<module>::<kind>``, the count of that kind.
- ``module-prefixes``: ``<module>::<folder>/<prefix>``, valued 1, for each
  folder that holds at least 2 prefix groups.

The ``cochange`` source fills ``module-cochange`` with ``<file_a> <> <file_b>``
identities valued 1, for measured source files only; the shared commit count
goes in an extra.

Cluster and surface values follow the baseline (Ruling M): the measured
value is reported when the spec signal fires, otherwise the lower of the
measured and baseline values. The generic ratchet then flags only real
signals, while values still drop. The built-in ``tests`` and ``unassigned``
modules hold no single job and get no scope sections.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.files import matches as glob_matches
from agent_practice_sprawl.jsonshape import is_map
from agent_practice_sprawl.lines import module_of
from agent_practice_sprawl.readers.capabilities import capabilities_of
from agent_practice_sprawl.readers.duplication import pair_id
from agent_practice_sprawl.scope.clustering import (
    baseline_cluster_signal,
    big_cluster_count,
    cluster_signal,
    clusters,
    trivial_inits,
)
from agent_practice_sprawl.scope.prefixes import classify_prefix_groups
from agent_practice_sprawl.scope.signals import (
    consumers_by_module,
    module_capabilities,
    surface_by_path,
    surface_for_files,
    surface_signal,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.baseline import Baseline, Counts
    from agent_practice_sprawl.config import Config, Module
    from agent_practice_sprawl.readers.graph import FileEdge
    from agent_practice_sprawl.readers.matches import Match
    from agent_practice_sprawl.scope.prefixes import PrefixGroup

CLUSTER_SECTION: Final = "module-cluster"
CAPABILITY_SECTION: Final = "module-capability"
CONSUMER_SECTION: Final = "module-consumer"
SURFACE_SECTION: Final = "module-surface"
PREFIX_SECTION: Final = "module-prefixes"
LINKED_PREFIX_KEY: Final = "linked-prefix-groups"
COCHANGE_SECTION: Final = "module-cochange"
SCOPE_SECTIONS: Final = (
    CLUSTER_SECTION,
    CAPABILITY_SECTION,
    CONSUMER_SECTION,
    SURFACE_SECTION,
    PREFIX_SECTION,
)
CLUSTERS_NAME: Final = "clusters"
PREFIX_MIN_GROUPS: Final = 2
CLUSTER_RATIO_KEY: Final = "scope-cluster-ratio"
"""Extra key: modules whose clusters pass the ratio rule now. Under Ruling M
an unchanged cluster value gives no finding, so scoring reads this list."""
CLUSTER_RATIO_REASON_KEY: Final = "scope-cluster-ratio-reason"
"""Extra key: module -> why the ratio rule fired, for the refactor-due detail."""
COCHANGE_NOTE_KEY: Final = "cochange-note"
COCHANGE_SHARED_KEY: Final = "cochange-shared"
COCHANGE_SKIPPED: Final = (
    "co-change skipped: shallow clone, fewer than 20 commits, or git unavailable"
)


@dataclass(frozen=True)
class ScopeInputs:
    """What the scope signals read. ``files`` are the measured source files."""

    files: Sequence[str]
    edges: Sequence[FileEdge]
    matches: Sequence[Match]
    capability_table: Mapping[str, Mapping[str, Sequence[str]]]
    baseline: Baseline | None
    unpackaged: Sequence[str] = ()
    """Python files no package holds; the import graph cannot read them."""
    root: Path | None = None
    """Repository root; with it, empty ``__init__.py`` files are not clusters."""


def module_id(module: str, name: str) -> str:
    return f"{module}{ID_SEP}{name}"


def _baseline_values(
    baseline: Baseline | None, section: str, module: str
) -> dict[str, int] | None:
    """Return the module's names and values in a baseline section.

    None when there is no baseline or the section was never judged, so the
    caller can tell "nothing recorded" from "recorded as nothing".
    """
    if baseline is None or section not in baseline.sections:
        return None
    prefix = module_id(module, "")
    return {
        ident.removeprefix(prefix): entry.value
        for ident, entry in baseline.sections[section].items()
        if ident.startswith(prefix)
    }


def _held(measured: int, base: int | None, fired: bool) -> int:
    """Ruling M: the measured value when the signal fired, else no higher than base."""
    if fired or base is None:
        return measured
    return min(measured, base)


def _cluster_value(
    module: str, files: list[str], inputs: ScopeInputs, cfg: Config
) -> tuple[int, str | None]:
    """Return the module's held cluster value and the ratio rule's reason.

    The value is held by the baseline rule alone (Rulings M and Z); the ratio
    rule only scores, so the reason is None when it does not fire. Files the
    graph cannot read are left out. A module with fewer than 2 graph files
    is 0.
    """
    skipped = list(inputs.unpackaged)
    if inputs.root is not None:
        skipped.extend(trivial_inits(inputs.root, files))
    cl = clusters(module, files, list(inputs.edges), cfg, skipped)
    recorded = _baseline_values(inputs.baseline, CLUSTER_SECTION, module) or {}
    base = recorded.get(CLUSTERS_NAME)
    grew, _grew_reason = baseline_cluster_signal(cl, base)
    ratio_fired, ratio_reason = cluster_signal(cl, None)
    held = _held(big_cluster_count(cl), base, grew)
    return held, ratio_reason if ratio_fired else None


def _surface_values(
    module: str,
    files: set[str],
    inputs: ScopeInputs,
    surfaces: Mapping[str, Mapping[str, int]],
) -> dict[str, int]:
    now = surface_for_files(files, surfaces)
    base = _baseline_values(inputs.baseline, SURFACE_SECTION, module)
    fired, _reason = surface_signal(now, base)
    known = base or {}
    return {kind: _held(n, known.get(kind), fired) for kind, n in now.items()}


def _prefix_names(groups: Sequence[PrefixGroup]) -> list[str]:
    """Return group names in folders with at least two groups."""
    folders = Counter(PurePosixPath(paths[0]).parent for _name, paths in groups)
    return [
        name
        for name, paths in groups
        if folders[PurePosixPath(paths[0]).parent] >= PREFIX_MIN_GROUPS
    ]


def _scoped_modules(cfg: Config) -> list[Module]:
    return [m for m in cfg.modules if m.name not in CHARTERLESS_MODULES]


def _files_by_module(cfg: Config, files: Sequence[str]) -> dict[str, list[str]]:
    by_module: dict[str, list[str]] = {}
    for path in files:
        if not glob_matches(path, cfg.generated) and not glob_matches(path, cfg.vendor):
            by_module.setdefault(module_of(cfg, path), []).append(path)
    return by_module


def scope_counts(cfg: Config, inputs: ScopeInputs) -> tuple[Counts, dict[str, object]]:
    """Return the five scope sections and the extras used by the report."""
    counts: Counts = {section: {} for section in SCOPE_SECTIONS}
    by_module = _files_by_module(cfg, inputs.files)
    caps = capabilities_of(inputs.matches, inputs.capability_table)
    consumers = consumers_by_module(inputs.edges, cfg)
    surfaces = surface_by_path(inputs.matches)
    ratio: dict[str, str] = {}
    linked_prefixes: list[str] = []
    for module in _scoped_modules(cfg):
        name = module.name
        files = by_module.get(name, [])
        file_set = set(files)
        cluster, ratio_reason = _cluster_value(name, files, inputs, cfg)
        counts[CLUSTER_SECTION][module_id(name, CLUSTERS_NAME)] = cluster
        if ratio_reason is not None:
            ratio[name] = ratio_reason
        listed_caps = set(module.capabilities or ())
        for cap in sorted(module_capabilities(file_set, caps) - listed_caps):
            counts[CAPABILITY_SECTION][module_id(name, cap)] = 1
        listed_users = set(module.consumers or ())
        for user in sorted(consumers.get(name, set()) - listed_users):
            counts[CONSUMER_SECTION][module_id(name, user)] = 1
        for kind, value in _surface_values(name, file_set, inputs, surfaces).items():
            counts[SURFACE_SECTION][module_id(name, kind)] = value
        independent, linked = classify_prefix_groups(
            files, list(inputs.edges), inputs.unpackaged
        )
        for group in _prefix_names(independent):
            counts[PREFIX_SECTION][module_id(name, group)] = 1
        linked_prefixes.extend(module_id(name, group) for group, _paths in linked)
    extra: dict[str, object] = {
        CLUSTER_RATIO_KEY: sorted(ratio),
        CLUSTER_RATIO_REASON_KEY: ratio,
    }
    if linked_prefixes:
        extra[LINKED_PREFIX_KEY] = sorted(linked_prefixes)
    return counts, extra


def cochange_counts(
    pairs: Iterable[tuple[str, str, int, float]], files: Iterable[str], cfg: Config
) -> tuple[Counts, dict[str, object]]:
    """Return ``module-cochange`` for pairs of two measured source files.

    ``files`` are the measured source files; generated and vendored ones are
    left out here. So deleted files, lockfiles, docs and growth's own files
    never pair. Each value is 1 (Ruling O); the shared commit counts go in an
    extra.
    """
    present = {
        path
        for path in files
        if not glob_matches(path, cfg.generated) and not glob_matches(path, cfg.vendor)
    }
    ids: dict[str, int] = {}
    shared: dict[str, int] = {}
    for first, second, count, _coupling in pairs:
        if first in present and second in present:
            ident = pair_id(first, second)
            ids[ident] = 1
            shared[ident] = count
    return {COCHANGE_SECTION: ids}, {COCHANGE_SHARED_KEY: shared}


def scope_detail(
    section: str, ident: str, value: int, was: str, extra: Mapping[str, object]
) -> str | None:
    """Return a finding detail for a scope section, or None for other sections."""
    if section == COCHANGE_SECTION:
        shared = extra.get(COCHANGE_SHARED_KEY)
        count = shared.get(ident) if is_map(shared) else None
        commits = f"{count} shared commits" if isinstance(count, int) else "commits"
        return f"files in two modules change together ({commits})"
    name = ident.partition(ID_SEP)[2]
    details = {
        CAPABILITY_SECTION: f"new capability {name}, not in the charter",
        CONSUMER_SECTION: f"new consumer {name} imports this module",
        SURFACE_SECTION: f"public surface {name} {value} (baseline {was})",
        CLUSTER_SECTION: f"{value} clusters of 3+ files (baseline {was})",
        PREFIX_SECTION: f"new file-name prefix group {name}",
    }
    return details.get(section)
