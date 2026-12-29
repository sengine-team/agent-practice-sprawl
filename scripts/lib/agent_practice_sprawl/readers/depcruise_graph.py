"""TypeScript import edges, read with dependency-cruiser."""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import tracked_files
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.readers.graph import (
    GRAPH_TIMEOUT,
    FileEdge,
    OutputError,
    keep,
)
from agent_practice_sprawl.readers.packages import is_under
from agent_practice_sprawl.readers.tool_result import ToolResult, failed, parse_output
from agent_practice_sprawl.readers.tools import run_tool

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Set

    from agent_practice_sprawl.config import Config

type Scan = Callable[[str, str, list[str]], list[str]]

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
    if any(is_under(path, src) for path in files):
        return [*base, src]
    return [*base, "--exclude", NODE_MODULES, folder]


def _str_list(value: object) -> list[str]:
    if not is_list(value) or not all(isinstance(item, str) for item in value):
        raise OutputError("expected a list of strings")
    return [str(item) for item in value]


def _local_edges(entry: object) -> Iterator[FileEdge]:
    """The local, non-``node_modules`` edges of one module in the report."""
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
        is_local = "local" in _str_list(dep.get("dependencyTypes", []))
        if is_local and NODE_MODULES not in PurePosixPath(resolved).parts:
            yield FileEdge(importer=source, imported=resolved)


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
    return len(modules), [edge for entry in modules for edge in _local_edges(entry)]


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
    return keep(edges, allowed)
