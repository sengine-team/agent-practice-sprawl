"""Read the import graph between files from grimp and dependency-cruiser."""

from __future__ import annotations

import ast
import json
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.files import matches, tracked_files
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.lines import is_declared_import, module_of
from agent_practice_sprawl.readers.tools import (
    ToolResult,
    failed,
    parse_output,
    run_tool,
)
from agent_practice_sprawl.root import TOOL_ROOT

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence, Set

    from agent_practice_sprawl.config import Config

    type Scan = Callable[[str, str, list[str]], list[str]]

GRIMP_DUMP: Final = TOOL_ROOT / "tools" / "grimp_dump.py"
GRIMP_ENV: Final = "AGENT_PRACTICE_SPRAWL_GRIMP"
GRIMP_DEFAULT: Final = (
    "uv",
    "run",
    "--no-project",
    "--with",
    "grimp==3.20",
    "python",
    str(GRIMP_DUMP),
)
GRAPH_TIMEOUT: Final = 15
GRIMP_UNPARSEABLE: Final = "grimp: unparseable output"
GRAPH_NOTES: Final = "graph-notes"
"""Extra key. Info notes about Python packages left out of the graph: a name
under more than one import root, a name the standard library uses, or a
``[graph] python_roots`` entry that holds no package."""
GRAPH_RULE: Final = 1
"""Version of the rule that decides which Python packages the graph reads.
Bump it whenever that rule changes, so ``seed_baseline`` re-seeds the
graph-derived sections of an older baseline instead of failing on every
import that became visible. 1: packages anywhere under the source globs."""

DEPCRUISE_ENV: Final = "AGENT_PRACTICE_SPRAWL_DEPCRUISE"
DEPCRUISE_DEFAULT: Final = (
    "npx",
    "--yes",
    "-p",
    "dependency-cruiser@18.9.0",
    "-p",
    "typescript@6",
    "depcruise",
)
DEPCRUISE_UNPARSEABLE: Final = "dependency-cruiser: unparseable output"
TS_COMPILER_MISSING: Final = (
    "dependency-cruiser: TypeScript compiler not found (0 modules reported)"
)
TS_SUFFIXES: Final = (".ts", ".tsx")
TSCONFIG_NAMES: Final = ("tsconfig.app.json", "tsconfig.json")
NODE_MODULES: Final = "node_modules"
EDGE_SEP: Final = " : "
"""Separates an edge id's modules from the imported path."""
EDGE_ARROW: Final = " -> "
"""Separates an edge id's importer module from its imported module."""
EDGE_IMPORTERS: Final = "edge_importers"
"""Extra key. Each ``edges`` id with the files that import its path, so
``compare.follow_moves`` can trace an edge to its id before a move."""


@dataclass(frozen=True, order=True)
class FileEdge:
    """One file importing another. Both are repo-relative POSIX paths."""

    importer: str
    imported: str


class OutputError(ValueError):
    """A tool's JSON output does not have the expected shape."""


def _keep(edges: Iterable[FileEdge], allowed: set[str]) -> list[FileEdge]:
    """Return the sorted unique edges whose two ends are both ``allowed``."""
    return sorted(
        {
            edge
            for edge in edges
            if edge.importer in allowed
            and edge.imported in allowed
            and edge.importer != edge.imported
        }
    )


def _under(path: str, folder: str) -> bool:
    return folder == "." or path.startswith(f"{folder}/")


class Package(NamedTuple):
    """A top-level Python package: its import root and its name."""

    source_root: str
    name: str


@dataclass(frozen=True)
class PythonPackages:
    """The packages grimp reads and the ``.py`` files they were found from.

    ``files`` are the Python files looked at. ``held`` maps each file a
    package holds to that package. ``notes`` are info notes about packages
    left out; their files are not held.
    """

    packages: tuple[Package, ...]
    files: frozenset[str]
    held: dict[str, Package]
    notes: tuple[str, ...]

    def unpackaged(self) -> list[str]:
        """Return the sorted files no package holds."""
        return sorted(self.files - set(self.held))


class _InitCache:
    """Answers whether a repo folder is a Python package folder, with caching."""

    def __init__(self, root: Path) -> None:
        self._root: Path = root
        self._seen: dict[tuple[str, ...], bool] = {}

    def is_package(self, parts: tuple[str, ...]) -> bool:
        """True when the folder has an ``__init__.py`` and an importable name."""
        found = self._seen.get(parts)
        if found is None:
            found = (
                bool(parts)
                and parts[-1].isidentifier()
                and (self._root.joinpath(*parts, "__init__.py")).is_file()
            )
            self._seen[parts] = found
        return found


def _detected(folder: tuple[str, ...], inits: _InitCache) -> Package | None:
    """Return the top-level package holding a file in ``folder``, if any.

    Walking up from the file's folder while each folder is a package, the
    last one is the top-level package and its parent is the import root. The
    repo root itself is never a package.
    """
    top = len(folder)
    while top > 0 and inits.is_package(folder[:top]):
        top -= 1
    if top == len(folder):
        return None
    return Package(PurePosixPath(*folder[:top]).as_posix(), folder[top])


def _configured(
    folder: tuple[str, ...], root_parts: tuple[str, ...], inits: _InitCache
) -> Package | None:
    """Return the package a file in ``folder`` belongs to under a configured root."""
    depth = len(root_parts)
    if len(folder) <= depth or folder[:depth] != root_parts:
        return None
    inside = range(depth + 1, len(folder) + 1)
    if not all(inits.is_package(folder[:end]) for end in inside):
        return None
    return Package(PurePosixPath(*root_parts).as_posix(), folder[depth])


def graph_python_files(files: Iterable[str], cfg: Config) -> list[str]:
    """Return the ``.py`` files the graph reads: generated and vendored ones left out."""
    return [
        path
        for path in files
        if path.endswith(".py")
        and not matches(path, cfg.generated)
        and not matches(path, cfg.vendor)
    ]


def _skipped_names(
    found: Iterable[Package], roots_by_name: dict[str, set[str]]
) -> tuple[set[str], list[str]]:
    """Return the names to leave out of the graph, and a note for each."""
    names = sorted({package.name for package in found})
    skipped: set[str] = set()
    notes: list[str] = []
    for name in names:
        where = ", ".join(sorted(roots_by_name[name]))
        if name in sys.stdlib_module_names:
            skipped.add(name)
            notes.append(
                f"Python package {name} ({where}) has the name of a standard "
                "library module; its imports are not read"
            )
        elif len(roots_by_name[name]) > 1:
            skipped.add(name)
            notes.append(
                f"Python package {name} is under several import roots "
                f"({where}); its imports are not read"
            )
    return skipped, notes


def _relative_level(path: Path) -> int:
    """Return the deepest relative import level in a Python file, 0 if unreadable."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
        return 0
    return max(
        (node.level for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)),
        default=0,
    )


def _overdeep_names(
    root: Path, owners: Mapping[str, Sequence[Package]], skipped: Collection[str]
) -> tuple[set[str], list[str]]:
    """Return packages with a relative import that climbs above them, and notes.

    grimp 3.20 panics on such an import instead of reporting it, so the
    package is left out. A file ``n`` folders below the import root may use
    at most ``n`` dots.
    """
    levels: dict[str, int] = {}
    bad: dict[str, str] = {}
    for path, found in owners.items():
        for package in found:
            if package.name in skipped or package.name in bad:
                continue
            if path not in levels:
                levels[path] = _relative_level(root / path)
            depth = len(PurePosixPath(path).parent.parts) - len(
                PurePosixPath(package.source_root).parts
            )
            if levels[path] > depth:
                bad[package.name] = path
    notes = [
        f"Python package {name} has a relative import above its top in "
        f"{bad[name]}; its imports are not read"
        for name in sorted(bad)
    ]
    return set(bad), notes


def _owners(
    root: Path, python: Iterable[str], configured: Sequence[str]
) -> tuple[dict[str, list[Package]], set[str]]:
    """Map each Python file to the packages that could own it.

    Also return the ``python_roots`` entries that matched at least one file.
    """
    inits = _InitCache(root)
    roots = [(r, tuple(PurePosixPath(r).parts)) for r in configured]
    owners: dict[str, list[Package]] = {}
    used_roots: set[str] = set()
    for path in sorted(python):
        folder = PurePosixPath(path).parent.parts
        found = {_detected(folder, inits)}
        for name, parts in roots:
            package = _configured(folder, parts, inits)
            if package is not None:
                used_roots.add(name)
                found.add(package)
        owners[path] = sorted(package for package in found if package is not None)
    return owners, used_roots


def _held(
    owners: Mapping[str, Sequence[Package]], skipped: Collection[str]
) -> dict[str, Package]:
    """Pick the first kept package for each file that has one."""
    held: dict[str, Package] = {}
    for path, found in owners.items():
        kept = [package for package in found if package.name not in skipped]
        if kept:
            held[path] = kept[0]
    return held


def python_packages(
    root: Path, files: Iterable[str], python_roots: Iterable[str] = ()
) -> PythonPackages:
    """Find the top-level packages that hold the ``.py`` files in ``files``.

    A top-level package is a folder with ``__init__.py`` whose parent has
    none; its parent is the import root. That covers ``src/<pkg>``,
    ``<pkg>`` at the repo root and ``<plugin>/scripts/<pkg>`` alike. Each
    folder in ``python_roots`` adds its child packages as top-level packages
    too, even when the root folder has an ``__init__.py`` of its own. A file
    counts as held only when every folder from its package down to it has an
    ``__init__.py``, since grimp skips other folders. A package counts only
    when it holds one of ``files``, so test packages appear only when test
    files are passed.

    Some packages are left out with a note: a name under more than one
    import root, since one interpreter imports only one of them, and a name
    the standard library uses, since the interpreter imports that module
    instead, and a package with a relative import that climbs above it,
    since grimp panics on one. A ``python_roots`` entry that holds no package gets a note too.
    """
    configured = list(dict.fromkeys(python_roots))
    python = frozenset(path for path in files if path.endswith(".py"))
    owners, used_roots = _owners(root, python, configured)
    every = {package for found in owners.values() for package in found}
    roots_by_name: dict[str, set[str]] = {}
    for package in every:
        roots_by_name.setdefault(package.name, set()).add(package.source_root)
    skipped, notes = _skipped_names(every, roots_by_name)
    overdeep, overdeep_notes = _overdeep_names(root, owners, skipped)
    skipped |= overdeep
    notes += overdeep_notes
    notes += [
        f"[graph] python_roots entry {name} holds no Python package"
        for name in configured
        if name not in used_roots
    ]
    held = _held(owners, skipped)
    packages = tuple(sorted(p for p in every if p.name not in skipped))
    return PythonPackages(packages, python, held, tuple(notes))


def parse_grimp_edges(text: str) -> list[FileEdge]:
    """Map grimp_dump.py's JSON to edges. Raises ``ValueError`` on bad shape."""
    data: object = json.loads(text)
    if not is_object(data):
        raise OutputError("output is not an object")
    raw = data.get("edges")
    if not is_list(raw):
        raise OutputError("output has no edges list")
    edges: list[FileEdge] = []
    for pair in raw:
        if not is_list(pair) or len(pair) != 2:
            raise OutputError("edge is not a pair")
        importer, imported = pair
        if not isinstance(importer, str) or not isinstance(imported, str):
            raise OutputError("edge path is not a string")
        edges.append(FileEdge(importer=importer, imported=imported))
    return edges


def python_file_edges(
    root: Path,
    cfg: Config,
    include_tests: bool = False,
    *,
    found: PythonPackages | None = None,
) -> list[FileEdge] | ToolResult:
    """Return import edges between tracked Python files, read from grimp.

    Only edges whose two files are among the packages' ``files`` count. By
    default those are the measured source files, minus generated and vendored
    ones, and with ``include_tests`` the test files as well. A caller that
    already ran ``python_packages`` passes its result as ``found``. grimp_dump.py
    puts every import root on ``sys.path`` at once, so an import from one
    root's package into another's becomes an edge. With no Python packages,
    returns ``[]`` without running grimp.
    """
    if found is None:
        listed = set(tracked_files(root, cfg))
        if include_tests:
            listed |= set(tracked_files(root, cfg, include_tests=True))
        found = python_packages(root, graph_python_files(listed, cfg), cfg.python_roots)
    if not found.packages:
        return []
    args: list[str] = []
    for source_root, name in found.packages:
        args += ["--package", source_root, name]
    timeout = cfg.graph_timeout_seconds or GRAPH_TIMEOUT
    result = run_tool(GRIMP_ENV, GRIMP_DEFAULT, args, root, timeout)
    edges = parse_output(result, parse_grimp_edges, GRIMP_UNPARSEABLE)
    if isinstance(edges, ToolResult):
        return edges
    return _keep(edges, set(found.files))


def _tsconfig_folder(root: Path, path: str) -> tuple[str, str] | None:
    """Return ``(folder, tsconfig path)`` of the nearest tsconfig above ``path``."""
    for parent in PurePosixPath(path).parents:
        for name in TSCONFIG_NAMES:
            if (root / parent / name).is_file():
                return parent.as_posix(), (parent / name).as_posix()
    return None


def ts_scan_args(folder: str, tsconfig: str, files: list[str]) -> list[str]:
    """Build depcruise arguments for one tsconfig folder.

    The scanned folder is ``<folder>/src`` when it holds the tracked files.
    Otherwise it is the folder itself, with ``node_modules`` excluded, since
    dependency-cruiser would otherwise read every installed package.
    """
    src = PurePosixPath(folder, "src").as_posix()
    base = ["--no-config", "--ts-config", tsconfig, "--output-type", "json"]
    if any(_under(path, src) for path in files):
        return [*base, src]
    return [*base, "--exclude", NODE_MODULES, folder]


def _str_list(value: object) -> list[str]:
    if not is_list(value) or not all(isinstance(item, str) for item in value):
        raise OutputError("expected a list of strings")
    return [str(item) for item in value]


def parse_depcruise(text: str) -> tuple[int, list[FileEdge]]:
    """Return the module count and the local, non-``node_modules`` edges.

    Raises ``ValueError`` when the text is not a report of the expected shape.
    """
    data: object = json.loads(text)
    if not is_object(data):
        raise OutputError("report is not an object")
    modules = data.get("modules")
    if not is_list(modules):
        raise OutputError("report has no modules list")
    edges: list[FileEdge] = []
    for entry in modules:
        if not is_object(entry):
            raise OutputError("module is not an object")
        source = entry.get("source")
        dependencies = entry.get("dependencies", [])
        if not isinstance(source, str) or not is_list(dependencies):
            raise OutputError("module has no source or dependencies")
        for dep in dependencies:
            if not is_object(dep):
                raise OutputError("dependency is not an object")
            resolved = dep.get("resolved")
            if not isinstance(resolved, str):
                raise OutputError("dependency has no resolved path")
            if "local" not in _str_list(dep.get("dependencyTypes", [])):
                continue
            if NODE_MODULES in PurePosixPath(resolved).parts:
                continue
            edges.append(FileEdge(importer=source, imported=resolved))
    return len(modules), edges


def _ts_groups(root: Path, paths: Iterable[str]) -> dict[tuple[str, str], list[str]]:
    """Group the ``.ts`` and ``.tsx`` paths by their nearest tsconfig.

    Paths with no tsconfig above them are left out: dependency-cruiser never
    reads them.
    """
    groups: dict[tuple[str, str], list[str]] = {}
    for path in sorted(paths):
        if not path.endswith(TS_SUFFIXES):
            continue
        found = _tsconfig_folder(root, path)
        if found is not None:
            groups.setdefault(found, []).append(path)
    return groups


def ts_read_files(root: Path, paths: Iterable[str]) -> set[str]:
    """The TypeScript files among ``paths`` that ``ts_file_edges`` reads."""
    return {path for files in _ts_groups(root, paths).values() for path in files}


def ts_file_edges(
    root: Path, cfg: Config, files: Set[str] | None = None, scan: Scan = ts_scan_args
) -> list[FileEdge] | ToolResult:
    """Return import edges between tracked TypeScript files.

    dependency-cruiser runs once per folder holding a ``tsconfig.app.json`` or
    ``tsconfig.json`` above a tracked ``.ts`` or ``.tsx`` file, with the repo root as
    its working directory so paths come out repo-relative. ``ts_read_files`` names the
    files it reads; others have no edges. A farm passes ``files`` and its own ``scan``.
    """
    allowed = set(tracked_files(root, cfg) if files is None else files)
    edges: list[FileEdge] = []
    for (folder, tsconfig), group in _ts_groups(root, allowed).items():
        result = run_tool(
            DEPCRUISE_ENV,
            DEPCRUISE_DEFAULT,
            scan(folder, tsconfig, group),
            root,
            cfg.graph_timeout_seconds or GRAPH_TIMEOUT,
        )
        parsed = parse_output(result, parse_depcruise, DEPCRUISE_UNPARSEABLE)
        if isinstance(parsed, ToolResult):
            return parsed
        count, found_edges = parsed
        if count == 0:
            return failed(TS_COMPILER_MISSING)
        edges += found_edges
    return _keep(edges, allowed)


def edge_id(source: str, target: str, imported: str) -> str:
    """``"<importer module> -> <imported module> : <imported path>"``."""
    return f"{source}{EDGE_ARROW}{target}{EDGE_SEP}{imported}"


def module_edges(
    edges: Iterable[FileEdge], cfg: Config, *, declared: set[str] | None = None
) -> dict[str, list[str]]:
    """Map each ratcheted crossing's id to its sorted importers.

    ``unassigned`` takes part; see ``edge_id`` for the id.
    """
    result: dict[str, set[str]] = {}
    modules = {module.name: module for module in cfg.modules}
    for edge in edges:
        source = module_of(cfg, edge.importer)
        target = module_of(cfg, edge.imported)
        if source == target:
            continue
        if is_declared_import(
            cfg, modules.get(source), modules.get(target), edge.imported
        ):
            if declared is not None:
                declared.add(edge_id(source, target, edge.imported))
            continue
        ident = edge_id(source, target, edge.imported)
        result.setdefault(ident, set()).add(edge.importer)
    return {ident: sorted(files) for ident, files in result.items()}


def _from_base(node: ast.ImportFrom, package: str) -> str | None:
    """The absolute module a ``from`` import reads from, or None when unknown."""
    if node.level == 0:
        return node.module
    parts = package.split(".") if package else []
    if node.level > len(parts):
        return None
    base = parts[: len(parts) - node.level + 1]
    return ".".join([*base, node.module] if node.module else base)


def imported_names(tree: ast.AST, package: str = "") -> set[str]:
    """Return the dotted names a parsed Python file imports.

    ``from a import b`` gives ``a`` and ``a.b``. Relative imports count only
    when ``package``, the dotted name of the file's own package, is given.
    """
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = _from_base(node, package)
            if base:
                names.add(base)
                names.update(f"{base}.{alias.name}" for alias in node.names)
    return names
