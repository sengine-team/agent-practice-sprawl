"""Private Python names one file reads from another."""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from agent_practice_sprawl.config import Config


class Match(Protocol):
    """The fields of an ``astgrep.Match`` this module reads."""

    @property
    def rule(self) -> str: ...
    @property
    def path(self) -> str: ...
    @property
    def line(self) -> int: ...
    @property
    def captures(self) -> dict[str, str]: ...


type Use = tuple[str, str, str]
"""The using file, the defining file and the symbol's name."""


def split_alias(name: str) -> tuple[str, str]:
    """The imported name and the local name of ``x`` or ``x as y``."""
    base, _sep, alias = name.partition(" as ")
    return base.strip(), (alias or base).strip()


type PythonIndex = Mapping[str, Sequence[str]]
"""Each path suffix that starts at a folder boundary, mapped to its files."""


def python_index(files: Iterable[str]) -> PythonIndex:
    """Index ``files`` by every suffix ``python_file`` can look up."""
    index: dict[str, list[str]] = defaultdict(list)
    for path in files:
        parts = path.split("/")
        for start in range(len(parts)):
            index["/".join(parts[start:])].append(path)
    return index


def python_file(module: str, index: PythonIndex) -> str | None:
    """The one repo file ending in the dotted module's path, else None."""
    stem = module.replace(".", "/")
    found = {
        path
        for want in (f"{stem}.py", f"{stem}/__init__.py")
        for path in index.get(want, ())
    }
    return found.pop() if len(found) == 1 else None


def _is_private(name: str, cfg: Config) -> bool:
    """A name with a private prefix. ``__version__`` is public by convention."""
    dunder = name.startswith("__") and name.endswith("__")
    return name.startswith(cfg.privacy.private_prefixes) and not dunder


def _python_imports(
    matches: Sequence[Match], cfg: Config, files: PythonIndex
) -> tuple[dict[str, dict[str, str]], list[Use]]:
    """Each file's bound module names, and its ``from m import _x`` uses."""
    bound: dict[str, dict[str, str]] = defaultdict(dict)
    uses: list[Use] = []
    for match in matches:
        module = match.captures.get("M", "")
        if match.rule != "import-python" or not module or module.startswith("."):
            continue
        names = match.captures.get("NAMES")
        if names is None:
            bound[match.path][module] = module
            continue
        owner = python_file(module, files)
        for item in names.split(","):
            name, local = split_alias(item)
            bound[match.path][local] = f"{module}.{name}"
            if _is_private(name, cfg) and owner is not None:
                uses.append((match.path, owner, f"{module}.{name}"))
    return bound, uses


def python_uses(matches: Sequence[Match], cfg: Config, files: PythonIndex) -> list[Use]:
    bound, uses = _python_imports(matches, cfg, files)
    for match in matches:
        if match.rule != "privacy-python-attr":
            continue
        attr, obj = match.captures.get("ATTR", ""), match.captures.get("OBJ", "")
        module = bound[match.path].get(obj)
        owner = None if module is None else python_file(module, files)
        if _is_private(attr, cfg) and owner and module:
            uses.append((match.path, owner, f"{module}.{attr}"))
    return uses
