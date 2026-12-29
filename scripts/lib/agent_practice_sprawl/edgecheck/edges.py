"""Import edges in five languages, as the one record the boundary check judges.

Python and TypeScript file edges come from the import graph (grimp and
dependency-cruiser), third-party imports from ast-grep's ``import-*``
matches, and shell edges from ``agent-practice-sprawl sh-scan``. Rust edges are in ``rust.py``. C++ quoted includes are resolved by
``cpp_includes``.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.edgecheck.cpp_includes import (
    LOCAL_RULE,
    QuotedInclude,
    resolve_includes,
)
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.readers.capabilities import MODULE
from agent_practice_sprawl.shscan import source_edges

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence, Set
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.graph import FileEdge
    from agent_practice_sprawl.readers.matches import Match
    from agent_practice_sprawl.shscan import ShFile

type Lang = Literal["python", "ts", "rust", "shell", "cpp"]

BOUNDARY: Final = "boundary"
PYTHON_RULES: Final = frozenset({"import-python"})
TS_RULES: Final = frozenset({"import-ts", "import-tsx"})
NODE_PREFIX: Final = "node:"
NODE_BUILTINS: Final = frozenset(
    {
        "assert", "buffer", "child_process", "crypto", "dns", "events", "fs",
        "http", "https", "module", "net", "os", "path", "perf_hooks", "process",
        "querystring", "readline", "stream", "string_decoder", "timers", "tls",
        "url", "util", "v8", "vm", "worker_threads", "zlib",
    }
)  # fmt: skip
"""Node's own modules, imported without ``node:``: never judged against ``external``."""


@dataclass(frozen=True, order=True)
class Edge:
    """``src_file`` imports ``dst``: a repo-relative file, or a third-party
    package when ``external``. ``line`` is 1-based, or 0 when the tool gives none."""

    src_file: str
    dst: str
    lang: Lang
    line: int
    external: bool = False


def file_edges(edges: Iterable[FileEdge]) -> list[Edge]:
    """The import graph's file edges: Python from grimp, TypeScript from dependency-cruiser."""
    return [
        Edge(
            e.importer, e.imported, "python" if e.importer.endswith(".py") else "ts", 0
        )
        for e in edges
    ]


def local_names(files: Iterable[str]) -> set[str]:
    """Every folder and module name of the repo's Python files: never third-party."""
    return {
        part
        for path in files
        if path.endswith(".py")
        for part in PurePosixPath(path).with_suffix("").parts
    }


def _python_package(spec: str, local: Set[str]) -> str | None:
    top = spec.split(".", 1)[0]
    if not top or top in sys.stdlib_module_names or top in local:
        return None
    return None if top == "__future__" else top


def _ts_package(spec: str) -> str | None:
    if spec.startswith((".", "/", NODE_PREFIX)):
        return None
    parts = spec.split("/")
    name = "/".join(parts[:2]) if spec.startswith("@") else parts[0]
    return None if name in NODE_BUILTINS else name


def external_edges(matches: Sequence[Match], local: Set[str]) -> list[Edge]:
    """Third-party imports among ast-grep's ``import-python`` and ``import-ts`` matches.

    Standard-library, Node built-in, relative and first-party (``local``)
    imports are left out, so they are never judged against ``external``.
    """
    found: list[Edge] = []
    for match in matches:
        spec = match.captures.get(MODULE, "")
        if match.rule in PYTHON_RULES:
            package = _python_package(spec, local)
            lang: Lang = "python"
        elif match.rule in TS_RULES:
            package = _ts_package(spec)
            lang = "ts"
        else:
            continue
        if package is not None:
            found.append(Edge(match.path, package, lang, match.line, external=True))
    return list(dict.fromkeys(found))


def cpp_edges(root: Path, cfg: Config, matches: Iterable[Match]) -> list[Edge]:
    """Each ``import-cpp-local`` match that resolves to a repo file, as an edge.

    An include that resolves nowhere is left out: ``module-cycles`` reports it
    in graph-notes, and it is never a boundary finding.
    """
    includes = [
        QuotedInclude(m.path, m.line, m.captures.get(MODULE, ""))
        for m in matches
        if m.rule == LOCAL_RULE
    ]
    found = resolve_includes(
        root, includes, cfg.cpp_include_dirs, cfg.cpp_compile_commands
    )
    return [Edge(e.source, e.target, "cpp", e.line) for e in found.edges]


def shell_edges(scan: Mapping[str, ShFile]) -> tuple[list[Edge], list[Finding]]:
    """Each ``source`` as an edge, and a warning per unreadable script or unresolved source.

    A script shfmt cannot read, and a source whose path is computed, would
    otherwise drop out silently: each is a ``boundary`` warning naming the file.
    """
    edges = [Edge(src, dst, "shell", 0) for src, dst in source_edges(scan)]
    warnings: list[Finding] = []
    for path, script in sorted(scan.items()):
        if script.error:
            detail = (
                f"shfmt cannot read it: {script.error}; its sources are not checked"
            )
            warnings.append(Finding(BOUNDARY, path, detail, "warn"))
        warnings.extend(
            Finding(
                BOUNDARY,
                f"{path}:{line}",
                f"unresolved source {text}; add a # shellcheck source= directive "
                "so the boundary check can follow it",
                "warn",
            )
            for line, text in script.unresolved
        )
    return edges, warnings
