"""Sections ``fork-or-upstream`` and ``vendor-or-clean-room``: reliance on a dependency.

``internals-monkeypatch`` and ``internals-private`` (``rules/internals``) match
an assignment or ``setattr`` on an object, and a read of ``obj._name``. Each is
credited to a third-party dependency when the object's name was imported from
one in the same file, read from the ``import-python`` matches. Third-party
means not one of the repo's own packages and not in ``sys.stdlib_module_names``.
Test, vendored and generated files do not count.

A dependency with more than ``FORK_SITES`` such sites is a ``fork-or-upstream``
proposal. A dependency of at most ``VENDOR_NAMES`` imported names that brings
``VENDOR_TRANSITIVE`` or more packages is a ``vendor-or-clean-room`` proposal,
unless it is a large framework (``DEFAULT_FRAMEWORKS`` or ``[reuse]
frameworks``), which nobody vendors.
Both are warnings keyed by the dependency's top-level module. The fork count
reads only the shared scan, so it runs in the fast tier; the vendor count runs a
lockfile tool per dependency, so it runs only in ``check --full``."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches as path_matches
from agent_practice_sprawl.reuse.dependencies import transitive_count
from agent_practice_sprawl.reuse.licenses import license_hook
from agent_practice_sprawl.reuse.manifests import normal_name
from agent_practice_sprawl.reuse.third_party import (
    ALIAS_RULE,
    own_packages,
    third_party_imports,
    third_party_locals,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.matches import Match

FORK_OR_UPSTREAM: Final = "fork-or-upstream"
VENDOR_OR_CLEAN_ROOM: Final = "vendor-or-clean-room"
INTERNALS_PREFIX: Final = "internals-"
FORK_SITES: Final = 3
"""A dependency is proposed for a fork above this many internals sites."""
VENDOR_NAMES: Final = 2
VENDOR_TRANSITIVE: Final = 20
DEFAULT_FRAMEWORKS: Final = (
    "torch",
    "tensorflow",
    "jax",
    "transformers",
    "huggingface_hub",
    "modal",
    "numpy",
    "scipy",
    "pandas",
    "pyarrow",
    "polars",
    "opencv-python",
    "cv2",
    "scikit-learn",
    "sklearn",
    "django",
    "flask",
    "fastapi",
    "react",
    "next",
    "vue",
    "angular",
    "electron",
)
"""Large frameworks never proposed for vendoring, by distribution or import name."""


def _exempt(path: str, cfg: Config) -> bool:
    return (
        path_matches(path, cfg.tests)
        or path_matches(path, cfg.vendor)
        or path_matches(path, cfg.generated)
    )


def _kept_matches(matches: Sequence[Match], cfg: Config) -> list[Match]:
    exempt: dict[str, bool] = {}
    kept: list[Match] = []
    for match in matches:
        skip = exempt.get(match.path)
        if skip is None:
            skip = _exempt(match.path, cfg)
            exempt[match.path] = skip
        if not skip:
            kept.append(match)
    return kept


def dependency_use(
    matches: Sequence[Match], cfg: Config, own: Collection[str] = ()
) -> dict[str, set[str]]:
    """Map each third-party top-level package to the names imported from it.

    Reads ``$NAMES`` of the ``import-python`` matches. A bare ``import x``
    counts as the one name ``x``. Test, vendored and generated files are left
    out.
    """
    kept = _kept_matches(matches, cfg)
    uses: dict[str, set[str]] = {}
    for names in third_party_imports(kept, own).values():
        for top, imported in names.items():
            uses.setdefault(top, set()).update(imported)
    return uses


def internals_by_dependency(
    matches: Sequence[Match], cfg: Config, own: Collection[str] = ()
) -> dict[str, int]:
    """Map each third-party dependency to its count of internals sites.

    A site is a line that assigns to, or reads a private name of, an object
    imported from the dependency. Test files are excluded.
    """
    kept = _kept_matches(matches, cfg)
    bound = third_party_locals(kept, own)
    sites: dict[str, set[tuple[str, int]]] = {}
    for found in kept:
        if not found.rule.startswith(INTERNALS_PREFIX) or found.rule == ALIAS_RULE:
            continue
        target = found.captures.get("OBJ") or found.captures.get("MOD", "")
        dep = bound.get(found.path, {}).get(target.split(".", 1)[0])
        if dep is not None:
            sites.setdefault(dep, set()).add((found.path, found.line))
    return {dep: len(places) for dep, places in sites.items()}


def fork_candidates(sites: dict[str, int]) -> dict[str, int]:
    """The dependencies with more than ``FORK_SITES`` internals sites."""
    return {dep: n for dep, n in sites.items() if n > FORK_SITES}


def vendor_candidates(
    root: Path, uses: dict[str, set[str]], frameworks: Collection[str] = ()
) -> dict[str, int]:
    """Dependencies of few imported names that bring many packages, with the count.

    ``transitive_count`` runs only for a dependency of ``VENDOR_NAMES`` names
    or fewer; one with no lockfile answer is skipped. A dependency with no
    imported name at all (``from x import *``) is skipped too: its use cannot
    be told from none. So is a framework in ``DEFAULT_FRAMEWORKS`` or
    ``frameworks``, compared by normalized name.
    """
    skip = {normal_name(name) for name in (*DEFAULT_FRAMEWORKS, *frameworks)}
    found: dict[str, int] = {}
    for dep, names in uses.items():
        if not names or len(names) > VENDOR_NAMES or normal_name(dep) in skip:
            continue
        count = transitive_count(root, dep)
        if count is not None and count >= VENDOR_TRANSITIVE:
            found[dep] = count
    return found


def fork_counts(
    root: Path, cfg: Config, files: Sequence[str], matches: Sequence[Match]
) -> dict[str, int]:
    """Section ``fork-or-upstream``: dependencies with many internals sites."""
    own = own_packages(root, cfg, files)
    return fork_candidates(internals_by_dependency(matches, cfg, own))


def vendor_counts(
    root: Path, cfg: Config, files: Sequence[str], matches: Sequence[Match]
) -> dict[str, int]:
    """Section ``vendor-or-clean-room``: dependencies used for little that bring a lot."""
    own = own_packages(root, cfg, files)
    uses = dependency_use(matches, cfg, own)
    return vendor_candidates(root, uses, cfg.reuse.frameworks)


def internals_detail(
    section: str, ident: str, value: int, extra: Mapping[str, object] | None = None
) -> str | None:
    """The finding text for a dependency of these sections, else ``None``.

    ``extra`` is the measurement's extras, which hold the license reports.
    """
    if section == FORK_OR_UPSTREAM:
        return (
            f"{value} places reach into {ident}'s internals. Propose a fork, "
            "or ask upstream for a public way to do it."
        )
    if section == VENDOR_OR_CLEAN_ROOM:
        return (
            f"{ident} is used for at most {VENDOR_NAMES} names but brings "
            f"{value} packages. Propose vendoring the part used or a clean-room "
            f"rewrite; {license_hook(ident, extra or {})}."
        )
    return None
