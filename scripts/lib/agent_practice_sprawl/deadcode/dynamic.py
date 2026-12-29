"""Dependencies that Python loads by a name written in the call."""

from __future__ import annotations

import ast
import re
from collections import Counter
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable
    from pathlib import Path

LOADERS: Final = frozenset({"import_module", "__import__"})


def _loaded(node: ast.AST) -> str | None:
    """``x.y`` for ``importlib.import_module("x.y")``, else ``None``."""
    if not isinstance(node, ast.Call) or not node.args:
        return None
    func, first = node.func, node.args[0]
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
    value = first.value if isinstance(first, ast.Constant) else None
    return value if isinstance(value, str) and name in LOADERS else None


def _loaded_by_name(root: Path, files: Iterable[str]) -> set[str]:
    """The top-level modules that ``files`` load through ``importlib`` or ``__import__``."""
    found: set[str] = set()
    for path in files:
        try:
            text = (root / path).read_text(encoding="utf-8")
            tree = ast.parse(text)
        except (OSError, SyntaxError, ValueError):
            continue
        names = map(_loaded, ast.walk(tree))
        found.update(name.partition(".")[0] for name in names if name)
    return found


def _module_name(dependency: str) -> str:
    return re.sub(r"[-.]", "_", dependency).lower()


def without_loaded(
    unused: Counter[str], root: Path, files: Collection[str]
) -> Counter[str]:
    """Leave out a dependency that a file loads with ``import_module("name")``.

    deptry reads import statements only.
    """
    loaded = {n.lower() for n in _loaded_by_name(root, files)} if unused else set[str]()
    return Counter(
        {
            ident: count
            for ident, count in unused.items()
            if _module_name(ident.partition(ID_SEP)[2]) not in loaded
        }
    )
