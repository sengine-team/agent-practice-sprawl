"""Which outside capabilities a match shows, from the capability table."""

from __future__ import annotations

import re
import tomllib
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import CAPABILITIES
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.root import TOOL_ROOT

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.readers.matches import Match

RULES_DIR: Final = TOOL_ROOT / "rules"
CAPABILITY_TABLE: Final = RULES_DIR / "capabilities.toml"
MODULE: Final = "M"
NAMES: Final = "NAMES"
LANGUAGES: Final[tuple[str, ...]] = ("python", "ts", "rust", "cpp", "bash")
RULE_LANGUAGE: Final[Mapping[str, str]] = {
    "import-python": "python",
    "import-ts": "ts",
    "import-tsx": "ts",
    "import-rust": "rust",
    "import-cpp": "cpp",
    "import-bash": "bash",
}
PREFIX_SEPARATORS: Final = (".", "/", ":")
_FIRST_SEP: Final = re.compile(r"[./:]")

type CapabilityTable = dict[str, dict[str, list[str]]]


class CapabilityTableError(ValueError):
    """The capability table is missing, unreadable or has the wrong shape."""


def _language_lists(category: str, value: object) -> dict[str, list[str]]:
    if not is_object(value):
        raise CapabilityTableError(f"[{category}] is not a table")
    lists: dict[str, list[str]] = {}
    for language, prefixes in value.items():
        if language not in LANGUAGES:
            raise CapabilityTableError(
                f"[{category}] unknown language {language!r}; "
                f"valid names are {', '.join(LANGUAGES)}"
            )
        if not is_list(prefixes) or not all(isinstance(p, str) for p in prefixes):
            raise CapabilityTableError(
                f"[{category}] {language} is not a list of strings"
            )
        if any(p == "" for p in prefixes):
            raise CapabilityTableError(f"[{category}] {language} has an empty prefix")
        lists[language] = [str(p) for p in prefixes]
    return lists


def load_capabilities(path: Path = CAPABILITY_TABLE) -> CapabilityTable:
    """Read the capability table: category -> language -> module prefixes."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise CapabilityTableError(f"{path.name}: {error}") from error
    table: CapabilityTable = {}
    for category, value in data.items():
        if category not in CAPABILITIES:
            raise CapabilityTableError(
                f"unknown capability {category!r}; valid names are {', '.join(CAPABILITIES)}"
            )
        table[category] = _language_lists(category, value)
    return table


def prefix_matches(module: str, prefix: str) -> bool:
    """True when ``module`` is ``prefix`` or continues it after ``.``, ``/`` or ``:``."""
    if module == prefix:
        return True
    return module.startswith(prefix) and module[len(prefix)] in PREFIX_SEPARATORS


def split_top_level(text: str) -> list[str]:
    """Split ``text`` on the commas that are not inside ``{...}``."""
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for char in text:
        if char == "," and depth == 0:
            parts.append("".join(current))
            current = []
            continue
        depth += {"{": 1, "}": -1}.get(char, 0)
        current.append(char)
    parts.append("".join(current))
    return parts


def expand_rust_use(path: str) -> list[str]:
    """Expand a Rust use path into full paths, one per imported item.

    ``std::{net::TcpStream, collections::{self, HashMap as M}}`` gives
    ``std::net::TcpStream``, ``std::collections`` and
    ``std::collections::HashMap``. Aliases are dropped; globs stay as ``::*``.
    """
    path = path.strip()
    brace = path.find("{")
    if brace == -1:
        base = path.split(" as ", 1)[0].strip()
        return [base] if base else []
    head = path[:brace].strip()
    inner = path[brace + 1 : path.rfind("}")]
    parent = head.removesuffix("::")
    return [
        parent if item == "self" else head + item
        for part in split_top_level(inner)
        for item in expand_rust_use(part)
    ]


def _python_modules(module: str, names: str) -> list[str]:
    """``X`` plus ``X.Y`` for each name ``Y`` of ``from X import Y``."""
    if module == "urllib" and not names:
        return ["urllib.request"]  # The whole package: any of it may be used.
    modules = [module]
    joiner = "" if module.endswith(".") else "."
    for name in names.split(",") if names else ():
        base = name.split(" as ", 1)[0].strip()
        if base and base != "*":
            modules.append(f"{module}{joiner}{base}")
    return modules


def imported_modules(match: Match) -> list[str]:
    """The modules an ``import-*`` match imports, as checked against prefixes.

    A Python ``from X import Y`` gives ``X`` and ``X.Y``. A Rust use group is
    expanded into one full path per item. Other languages give ``$M`` as is.
    """
    module = match.captures.get(MODULE)
    if not module:
        return []
    if match.rule == "import-python":
        return _python_modules(module, match.captures.get(NAMES, ""))
    if match.rule == "import-rust":
        return expand_rust_use(module)
    return [module]


def capabilities_of(
    matches: Sequence[Match], table: Mapping[str, Mapping[str, Sequence[str]]]
) -> dict[str, set[str]]:
    """Map each path with a capability import to its capability categories.

    Only ``import-*`` matches count. Paths without any capability are absent.
    """
    index: dict[str, dict[str, list[tuple[str, str]]]] = {}
    for category, languages in table.items():
        for language, prefixes in languages.items():
            by_head = index.setdefault(language, {})
            for prefix in prefixes:
                by_head.setdefault(_FIRST_SEP.split(prefix, 1)[0], []).append(
                    (prefix, category)
                )
    found: dict[str, set[str]] = {}
    for match in matches:
        by_head = index.get(RULE_LANGUAGE.get(match.rule, ""), {})
        cats = {
            category
            for module in imported_modules(match)
            for prefix, category in by_head.get(_FIRST_SEP.split(module, 1)[0], ())
            if prefix_matches(module, prefix)
        }
        if cats:
            found.setdefault(match.path, set()).update(cats)
    return found
