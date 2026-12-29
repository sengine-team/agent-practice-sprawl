"""Sections ``write-capability`` and ``write-ownership`` from the write sites.

``write-capability``, keyed ``<module>::<kind>``, counts a module's write sites
of a kind its ``owns_writes`` does not name. A bare kind such as ``fs`` names
the kind and claims nothing. ``attr`` needs no entry: a module may always
write its own attributes.

``write-ownership``, keyed ``<writer> -> <owner>: <kind>:<target>``, counts the
sites where one module writes a target another module's ``owns_writes``
claims, and every write to another module's attributes. When claims of two
modules match one target, the claim with more literal path segments owns it.
``[writes] ignore_targets`` lists ``fs`` globs no module owns.

Test files and the ``tests`` and ``unassigned`` catch-all modules are skipped.
A site whose target is ``?``, or an attribute write whose module is no repo
file, cannot be judged for ownership; each module with such sites gets one
info note with their count.
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.files import matches
from agent_practice_sprawl.lines import module_of

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from agent_practice_sprawl.config import Config, Module
    from agent_practice_sprawl.writes.sites import WriteSite

CAPABILITY: Final = "write-capability"
OWNERSHIP: Final = "write-ownership"
WRITE_SECTIONS: Final = (CAPABILITY, OWNERSHIP)
WRITE_NOTES: Final = "write-notes"
UNRESOLVED: Final = "?"
_GLOB_CHARS: Final = frozenset("*?[")
_TS_SUFFIXES: Final = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")


@dataclass(frozen=True)
class WriteFindings:
    """The two sections' counts and the unresolved-target notes."""

    counts: dict[str, dict[str, int]]
    notes: tuple[str, ...]


@dataclass(frozen=True)
class _Claim:
    owner: str
    kind: str
    target: str

    def covers(self, kind: str, target: str) -> bool:
        if kind != self.kind:
            return False
        if kind == "fs":
            return matches(target, (self.target,))
        if kind == "env" and self.target.endswith("*"):
            return target.startswith(self.target[:-1])
        return target == self.target

    def specificity(self) -> int:
        parts = self.target.split("/")
        return sum(1 for p in parts if not _GLOB_CHARS & set(p))


def _claims(modules: Iterable[Module]) -> list[_Claim]:
    claims: list[_Claim] = []
    for module in modules:
        for entry in module.owns_writes:
            kind, sep, target = entry.partition(":")
            if sep:
                claims.append(_Claim(module.name, kind, target))
    return claims


def _owner(claims: Sequence[_Claim], kind: str, target: str) -> str | None:
    covering = [c for c in claims if c.covers(kind, target)]
    best = max(covering, key=_Claim.specificity, default=None)
    return None if best is None else best.owner


def _python_file(
    target: str, files: Collection[str], roots: Sequence[str]
) -> str | None:
    """The repo file of the longest leading part of a dotted module name."""
    parts = [p for p in target.split(".") if p]
    for end in range(len(parts), 0, -1):
        for base in (*roots, "src", ""):
            stem = posixpath.join(base, *parts[:end])
            for candidate in (f"{stem}.py", f"{stem}/__init__.py"):
                if candidate in files:
                    return candidate
    return None


def _attr_file(
    target: str, writer_path: str, files: Collection[str], roots: Sequence[str]
) -> str | None:
    """The repo file an ``attr`` target names, or ``None`` when no file is known."""
    if "/" in target:
        for suffix in _TS_SUFFIXES:
            for candidate in (f"{target}{suffix}", f"{target}/index{suffix}"):
                if candidate in files:
                    return candidate
        return None
    if "::" in target:
        return None
    if target.startswith("."):
        name = target.lstrip(".")
        folder = posixpath.dirname(writer_path)
        for _ in range(len(target) - len(name) - 1):
            folder = posixpath.dirname(folder)
        return _python_file(name, files, (folder,))
    return _python_file(target, files, (posixpath.dirname(writer_path), *roots))


def _bump(counts: dict[str, int], key: str) -> None:
    counts[key] = counts.get(key, 0) + 1


@dataclass
class _Judge:
    cfg: Config
    files: frozenset[str]
    modules: dict[str, Module]
    claims: list[_Claim]
    ignored: tuple[str, ...]
    capability: dict[str, int] = field(default_factory=dict[str, int])
    ownership: dict[str, int] = field(default_factory=dict[str, int])
    unresolved: dict[str, int] = field(default_factory=dict[str, int])
    module_names: dict[str, str] = field(default_factory=dict[str, str])

    def module_name(self, path: str) -> str:
        """The module of ``path``, looked up once per path."""
        found = self.module_names.get(path)
        if found is None:
            found = module_of(self.cfg, path)
            self.module_names[path] = found
        return found

    def owner(self, site: WriteSite, writer: str) -> str | None:
        """The module owning the site's target; ``""`` when it is ignored."""
        if site.kind == "attr":
            roots = tuple(self.cfg.python_roots)
            found = site.defined or _attr_file(
                site.target, site.path, self.files, roots
            )
            return None if found is None else self.module_name(found)
        if site.target == UNRESOLVED:
            return None
        if site.kind == "fs" and matches(site.target, self.ignored):
            return ""
        return _owner(self.claims, site.kind, site.target) or writer

    def judge(self, site: WriteSite, writer: str) -> None:
        kinds = {e.partition(":")[0] for e in self.modules[writer].owns_writes}
        if site.kind != "attr" and site.kind not in kinds:
            _bump(self.capability, f"{writer}::{site.kind}")
        owner = self.owner(site, writer)
        if owner is None:
            _bump(self.unresolved, writer)
        elif owner not in {"", writer, *CHARTERLESS_MODULES}:
            _bump(self.ownership, f"{writer} -> {owner}: {site.kind}:{site.target}")


def write_findings(
    cfg: Config,
    sites: Iterable[WriteSite],
    repo_files: Iterable[str],
    skip: Collection[str] = (),
) -> WriteFindings:
    """Judge each write site against the charters' ``owns_writes``.

    ``repo_files`` lists the repo's files, so an attribute write can be traced
    to the module that defines it; files in ``skip``, such as tests, are not
    judged.
    """
    ignored = tuple(e.partition(":")[2] for e in cfg.writes.ignore_targets)
    modules = {m.name: m for m in cfg.modules}
    judge = _Judge(cfg, frozenset(repo_files), modules, _claims(cfg.modules), ignored)
    for site in sites:
        writer = judge.module_name(site.path)
        if (
            site.path not in skip
            and writer in modules
            and writer not in CHARTERLESS_MODULES
        ):
            judge.judge(site, writer)
    notes = tuple(
        f"{name}: {count} write sites with a target Sprawl cannot read, "
        "so write-ownership does not judge them"
        for name, count in sorted(judge.unresolved.items())
    )
    counts = {
        CAPABILITY: dict(sorted(judge.capability.items())),
        OWNERSHIP: dict(sorted(judge.ownership.items())),
    }
    return WriteFindings(counts, notes)


def write_detail(
    section: str, ident: str, value: int, was: str, cfg: Config
) -> str | None:
    """The finding detail for the two write sections, else ``None``."""
    if section == CAPABILITY:
        module, _, kind = ident.rpartition("::")
        return (
            f"{value} {kind} write sites in {module} (baseline {was}); its charter's "
            f'owns_writes does not name "{kind}". Ask the overseer to add it, or move the writes'
        )
    if section != OWNERSHIP:
        return None
    pair, _, target = ident.partition(": ")
    owner = pair.partition(" -> ")[2]
    owns = next((m.owns for m in cfg.modules if m.name == owner and m.owns), None)
    what = f" ({owns})" if owns else ""
    return (
        f"{value} writes to {target}, owned by {owner}{what} (baseline {was}); "
        "call the owner's public function instead"
    )
