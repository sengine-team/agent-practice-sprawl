"""The reuse package stays offline: library search, which uses the network, lives elsewhere."""

from __future__ import annotations

import ast
from pathlib import Path

import agent_practice_sprawl.reuse

FORBIDDEN = ("urllib", "http.client", "socket", "agent_practice_sprawl.library_search")


def _imported_names(tree: ast.AST, package: str) -> list[str]:
    """Absolute names a module in ``package`` imports; relative imports are resolved."""
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base_parts = (
                package.split(".")[: len(package.split(".")) - (node.level - 1)]
                if node.level
                else []
            )
            base = ".".join([*base_parts, *([node.module] if node.module else [])])
            if node.module is not None or node.level:
                names.append(base)
            names.extend(f"{base}.{alias.name}" for alias in node.names)
    return names


def _is_forbidden(name: str) -> bool:
    return any(name == bad or name.startswith(f"{bad}.") for bad in FORBIDDEN)


def _package_of(path: Path, reuse_dir: Path) -> str:
    parts = path.parent.relative_to(reuse_dir).parts
    return ".".join(["agent_practice_sprawl.reuse", *parts])


def test_reuse_modules_import_no_network_or_library_search() -> None:
    reuse_dir = Path(agent_practice_sprawl.reuse.__file__).parent
    files = sorted(reuse_dir.rglob("*.py"))
    assert files
    offenders = [
        f"{path.name}: {name}"
        for path in files
        for name in _imported_names(
            ast.parse(path.read_text(encoding="utf-8")), _package_of(path, reuse_dir)
        )
        if _is_forbidden(name)
    ]
    assert offenders == []


def test_forbidden_import_check_finds_exact_names() -> None:
    package = "agent_practice_sprawl.reuse"
    cases = {
        "import urllib.request": ["urllib.request"],
        "from urllib import request": ["urllib", "urllib.request"],
        "from http import client": ["http", "http.client"],
        "import socket": ["socket"],
        "from agent_practice_sprawl.library_search import fetching": [
            "agent_practice_sprawl.library_search",
            "agent_practice_sprawl.library_search.fetching",
        ],
        "from ..library_search import x": [
            "agent_practice_sprawl.library_search",
            "agent_practice_sprawl.library_search.x",
        ],
        "from .. import library_search": [
            "agent_practice_sprawl",
            "agent_practice_sprawl.library_search",
        ],
        "from . import spdx": [
            "agent_practice_sprawl.reuse",
            "agent_practice_sprawl.reuse.spdx",
        ],
    }
    for source, expected in cases.items():
        assert _imported_names(ast.parse(source), package) == expected, source


def test_forbidden_matcher_flags_network_and_search_only() -> None:
    assert _is_forbidden("urllib.request")
    assert _is_forbidden("http.client")
    assert _is_forbidden("agent_practice_sprawl.library_search.fetching")
    assert not _is_forbidden("http")
    assert not _is_forbidden("agent_practice_sprawl.reuse.spdx")
