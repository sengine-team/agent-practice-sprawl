"""Section ``private-access``: one module using another module's private symbols.

File-level privacy is the charter ``public`` key's job. This module looks at
symbols the language or a naming rule marks as internal:

- Python: a name starting with a ``[privacy] private_prefixes`` entry, taken
  with ``from m import _x`` (the ``import-python`` rule) or read as ``m._x``
  (``privacy-python-attr``), where ``m`` resolves to a repo file. ``m`` in
  ``m._x`` must be bound in the same file by ``import m`` or ``from p import m``;
  ``import p.m as alias`` is not followed. The rule only finds names that
  start with one ``_``.
- TypeScript: an export whose JSDoc carries ``@internal``
  (``privacy-ts-internal-export``), matched against imported names
  (``privacy-ts-import``). A relative source resolves to its file; any other
  source matches by name.
- Rust: a ``pub`` item marked ``#[doc(hidden)]`` (``privacy-rust-hidden``),
  matched by name against each segment of each ``use`` path.
- C++: a name declared in a ``[privacy] private_namespaces`` namespace
  (``privacy-cpp-namespace``), matched by name against ``ns::name`` uses
  (``privacy-cpp-detail``).

A symbol matched by name counts only when one module defines it. A use counts
only when the using file is in a different module from the defining file. A
test file is exempt when its module is the owner, the ``tests`` catch-all, or
``tests.<x>`` where ``x`` or its first dotted segment equals the owner or the
owner's last dotted segment. Any other test reaching into a module counts. A symbol owned by the
``unassigned`` or ``tests`` catch-all is skipped: those hold no design
boundary, as in ``cycles.check``, and rule fixtures land there. Charter ``exceptions`` do not
apply: the boundary check would report such an entry as matching no import.
The baseline ratchet keeps existing uses until they are fixed.

The identity is ``<user-module> -> <owner-module>: <symbol>`` and the value is
the number of use sites.
"""

from __future__ import annotations

import posixpath
import re
from collections import defaultdict
from typing import TYPE_CHECKING, Final, Protocol

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.lines import module_of, module_of_test

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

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


PRIVATE_ACCESS: Final = "private-access"
_WORD: Final = re.compile(r"\w+")
_TS_SUFFIXES: Final = ("", ".ts", ".tsx", "/index.ts", "/index.tsx")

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
            if name.startswith(cfg.privacy.private_prefixes) and owner is not None:
                uses.append((match.path, owner, f"{module}.{name}"))
    return bound, uses


def _python_uses(
    matches: Sequence[Match], cfg: Config, files: PythonIndex
) -> list[Use]:
    bound, uses = _python_imports(matches, cfg, files)
    for match in matches:
        if match.rule != "privacy-python-attr":
            continue
        attr, obj = match.captures.get("ATTR", ""), match.captures.get("OBJ", "")
        module = bound[match.path].get(obj)
        owner = None if module is None else python_file(module, files)
        if attr.startswith(cfg.privacy.private_prefixes) and owner and module:
            uses.append((match.path, owner, f"{module}.{attr}"))
    return uses


def defined_names(
    matches: Sequence[Match], rule: str, cfg: Config
) -> dict[str, set[str]]:
    """Each private name the ``rule`` declares, mapped to its files."""
    namespaces = cfg.privacy.private_namespaces
    found: dict[str, set[str]] = defaultdict(set)
    for match in matches:
        name = match.captures.get("NAME")
        namespace = match.captures.get("NS")
        if (
            match.rule == rule
            and name
            and (namespace is None or namespace in namespaces)
        ):
            found[name].add(match.path)
    return found


def unique_owner(paths: Iterable[str], cfg: Config) -> str | None:
    """The one defining file to charge, when one module defines the name."""
    ordered = sorted(paths)
    modules = {module_of(cfg, path) for path in ordered}
    return ordered[0] if len(modules) == 1 and ordered else None


def ts_uses(
    matches: Sequence[Match],
    cfg: Config,
    files: Collection[str],
    rule: str = "privacy-ts-internal-export",
) -> list[Use]:
    """Imports of the names ``rule`` exports, with their defining files."""
    defined = defined_names(matches, rule, cfg)
    uses: list[Use] = []
    for match in matches:
        name, source = match.captures.get("NAME", ""), match.captures.get("M", "")
        if match.rule != "privacy-ts-import" or name not in defined:
            continue
        owner: str | None
        if source.startswith("."):
            base = posixpath.normpath(
                posixpath.join(posixpath.dirname(match.path), source)
            )
            hits = [base + suffix for suffix in _TS_SUFFIXES if base + suffix in files]
            owner = next((hit for hit in hits if hit in defined[name]), None)
        else:
            owner = unique_owner(defined[name], cfg)
        if owner is not None:
            uses.append((match.path, owner, name))
    return uses


def named_uses(
    matches: Sequence[Match],
    cfg: Config,
    rules: tuple[str, str, str],
) -> list[Use]:
    """Uses by name of what two rules define: ``rules`` names the Rust and
    C++ defining rules and the C++ use rule. Rust uses are the segments of
    each ``use`` path. A C++ use with an ``NS`` capture counts only for a
    ``[privacy] private_namespaces`` entry."""
    rust_rule, cpp_rule, cpp_use = rules
    rust = defined_names(matches, rust_rule, cfg)
    cpp = defined_names(matches, cpp_rule, cfg)
    uses: list[Use] = []
    for match in matches:
        namespace = match.captures.get("NS")
        if match.rule == "import-rust":
            names, table = _WORD.findall(match.captures.get("M", "")), rust
        elif match.rule == cpp_use and (namespace is None or namespace in cfg.privacy.private_namespaces):  # fmt: skip
            names, table = [match.captures.get("NAME", "")], cpp
        else:
            continue
        for name in names:
            owner = unique_owner(table.get(name, ()), cfg)
            if owner is not None:
                uses.append((match.path, owner, name))
    return uses


def user_module(cfg: Config, path: str, tests: Collection[str]) -> str:
    if path in tests:
        return module_of_test(cfg, path) or module_of(cfg, path)
    return module_of(cfg, path)


def exempt(user: str, owner: str) -> bool:
    """Whether ``user`` is the owner or a test module named after it."""
    if user in {owner, "tests"}:
        return True
    prefix, _dot, rest = user.partition(".")
    if prefix != "tests" or not rest:
        return False
    names = {owner, owner.rpartition(".")[2]}
    return rest in names or rest.partition(".")[0] in names


def private_access(
    matches: Sequence[Match],
    cfg: Config,
    files: Collection[str],
    tests: Collection[str],
) -> dict[str, int]:
    """Count private-symbol use sites per ``user -> owner: symbol``."""
    every = {*files, *tests}
    uses = [
        *_python_uses(matches, cfg, python_index(every)),
        *ts_uses(matches, cfg, every),
        *named_uses(
            matches,
            cfg,
            ("privacy-rust-hidden", "privacy-cpp-namespace", "privacy-cpp-detail"),
        ),
    ]
    counts: dict[str, int] = defaultdict(int)
    for path, owner_file, symbol in uses:
        user, owner = user_module(cfg, path, tests), module_of(cfg, owner_file)
        key = f"{owner}: {symbol}"
        if not exempt(user, owner) and owner not in CHARTERLESS_MODULES:
            counts[f"{user} -> {key}"] += 1
    return dict(sorted(counts.items()))
