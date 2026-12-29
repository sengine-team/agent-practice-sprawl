"""Which source files each test file imports."""

from __future__ import annotations

import ast
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from agent_practice_sprawl.files import is_source, matches
from agent_practice_sprawl.lines import module_of, module_of_test

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config


def _dotted_names(root: Path, cfg: Config, path: str) -> Iterator[str]:
    """The names ``path`` imports as: from its top package, and from each python root.

    A file in no package and under no python root has no name, so a loose
    ``cli.py`` never takes the imports of another module of that name.
    """
    pure = PurePosixPath(path).with_suffix("")
    parts = list(pure.parts if pure.name != "__init__" else pure.parent.parts)
    folder = PurePosixPath(path).parent
    depth = 0 if pure.name == "__init__" else 1
    while folder.parts and (root / folder / "__init__.py").is_file():
        depth += 1
        folder = folder.parent
    if parts and depth > (pure.name != "__init__"):
        yield ".".join(parts[-depth:])
    for base in cfg.python_roots:
        if pure.is_relative_to(base):
            rest = pure.relative_to(base).parts
            rest = rest[:-1] if rest and rest[-1] == "__init__" else rest
            if rest:
                yield ".".join(rest)


def _source_index(root: Path, cfg: Config, listed: Sequence[str]) -> dict[str, str]:
    """Map each importable name of a measured Python source file to its module."""
    index: dict[str, str] = {}
    clashing: set[str] = set()
    for path in listed:
        if path.endswith(".py") and is_source(path, cfg):
            module = module_of(cfg, path)
            for name in _dotted_names(root, cfg, path):
                if index.setdefault(name, module) != module:
                    clashing.add(name)
    return {name: module for name, module in index.items() if name not in clashing}


def _imported(text: str) -> Iterator[str]:
    """Every absolute module name an import statement names, ``from`` targets included."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module
            yield from (f"{node.module}.{alias.name}" for alias in node.names)


def _resolve(name: str, index: Mapping[str, str]) -> str | None:
    """The module of the longest indexed prefix of ``name``."""
    parts = name.split(".")
    for end in range(len(parts), 0, -1):
        if (found := index.get(".".join(parts[:end]))) is not None:
            return found
    return None


def imports_of_tests(
    root: Path, cfg: Config, listed: Sequence[str]
) -> dict[str, tuple[str, frozenset[str]]]:
    """Map each Python test file to its test module and the source modules it imports."""
    index = _source_index(root, cfg, listed)
    found: dict[str, tuple[str, frozenset[str]]] = {}
    for path in listed:
        if not path.endswith(".py") or not matches(path, cfg.tests):
            continue
        owner = module_of_test(cfg, path)
        if owner is None:
            continue
        text = (root / path).read_text(encoding="utf-8", errors="replace")
        modules = {_resolve(name, index) for name in _imported(text)}
        found[path] = (owner, frozenset(m for m in modules if m is not None))
    return found
