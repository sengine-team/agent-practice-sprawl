"""Run ast-grep over the repo and map its matches to imports and capabilities.

The rules live in the plugin's ``rules/`` folder, listed by ``rules/sgconfig.yml``.
Only the ``astgrep`` source runs the scan; every consumer filters the matches by
rule-id prefix. A tool failure is returned as a ``ToolResult``, never raised.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import tomllib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import CAPABILITIES
from agent_practice_sprawl.files import relative_posix
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.readers.tools import ToolResult, parse_output, run_tool
from agent_practice_sprawl.root import TOOL_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence
    from pathlib import Path

ASTGREP_ENV: Final = "AGENT_PRACTICE_SPRAWL_ASTGREP"
ASTGREP_DEFAULT: Final = ("uvx", "--from", "ast-grep-cli==0.51.3", "ast-grep")
ASTGREP_TIMEOUT: Final = 30.0
# Larger batches cut repeated uvx startup while keeping ast-grep's peak memory bounded.
BATCH_FILES: Final = 400
_WINDOWS_PATH_BYTES: Final = 12 * 1024
_OTHER_PATH_BYTES: Final = 96 * 1024
UNPARSEABLE: Final = "ast-grep: unparseable output"

RULES_DIR: Final = TOOL_ROOT / "rules"
SGCONFIG: Final = RULES_DIR / "sgconfig.yml"
CAPABILITY_TABLE: Final = RULES_DIR / "capabilities.toml"

SURFACE_PREFIX: Final = "surface-"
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
# Tokens ast-grep includes in a $$$ capture that are not captured names.
# Its JSON output gives no node kind, so comments are recognised by their text.
_PUNCTUATION: Final = frozenset({",", "(", ")"})
_COMMENT_STARTS: Final = ("#", "//", "/*")
_METAVARIABLE: Final = re.compile(r"[A-Z_][A-Z0-9_]*")

type CapabilityTable = dict[str, dict[str, list[str]]]


@dataclass(frozen=True)
class Match:
    """One ast-grep match.

    ``path`` is repo-relative POSIX and ``line`` is 1-based. ``captures`` maps
    metavariable names, without ``$``, to their text. A ``$$$`` capture holds
    the captured nodes joined with ``,``, with commas, parentheses and
    comments dropped. ``capture_lines`` maps each single-node capture to its
    1-based start line. ``end_line`` is the match's 1-based last line, 0 when
    unknown. ``byte_range`` is the zero-based, half-open byte span when known.
    """

    rule: str
    path: str
    line: int
    captures: dict[str, str]
    capture_lines: dict[str, int] = field(default_factory=dict[str, int])
    end_line: int = 0
    byte_range: tuple[int, int] | None = None


class OutputError(ValueError):
    """ast-grep's output does not have the expected shape."""


class CapabilityTableError(ValueError):
    """The capability table is missing, unreadable or has the wrong shape."""


def _object(value: object, what: str) -> dict[str, object]:
    if not is_object(value):
        raise OutputError(f"{what} is not an object")
    return value


def _text(node: object, what: str) -> str:
    text = _object(node, what).get("text")
    if not isinstance(text, str):
        raise OutputError(f"{what} has no text")
    return text


def _metavariables(group: object, what: str) -> Iterator[tuple[str, object]]:
    """Yield the real metavariables of one ``metaVariables`` group.

    ast-grep also reports labels such as ``secondary`` here; they are skipped.
    """
    for name, value in _object(group, what).items():
        if _METAVARIABLE.fullmatch(name):
            yield name, value


def _is_name_token(text: str) -> bool:
    """False for the punctuation and comment nodes of a ``$$$`` capture."""
    return text not in _PUNCTUATION and not text.startswith(_COMMENT_STARTS)


def _start_line(node: object, what: str) -> int | None:
    """The 1-based start line of a captured node, or ``None`` when absent."""
    span = _object(node, what).get("range")
    if not is_object(span):
        return None
    start = span.get("start")
    line = start.get("line") if is_object(start) else None
    if not isinstance(line, int) or isinstance(line, bool):
        return None
    return line + 1


def _capture_lines(meta: object) -> dict[str, int]:
    if meta is None:
        return {}
    groups = _object(meta, "metaVariables")
    lines: dict[str, int] = {}
    for name, node in _metavariables(groups.get("single", {}), "single"):
        line = _start_line(node, name)
        if line is not None:
            lines[name] = line
    return lines


def _captures(meta: object) -> dict[str, str]:
    if meta is None:
        return {}
    groups = _object(meta, "metaVariables")
    captures: dict[str, str] = {}
    for name, node in _metavariables(groups.get("single", {}), "single"):
        captures[name] = _text(node, name)
    for name, nodes in _metavariables(groups.get("multi", {}), "multi"):
        if not is_list(nodes):
            raise OutputError(f"{name} is not a list")
        texts = (_text(node, name) for node in nodes)
        captures[name] = ",".join(t for t in texts if _is_name_token(t))
    for name, text in _metavariables(groups.get("transformed", {}), "transformed"):
        if not isinstance(text, str):
            raise OutputError(f"{name} is not text")
        captures[name] = text
    return captures


def _byte_range(offset: object) -> tuple[int, int] | None:
    if not is_object(offset):
        return None
    start, end = offset.get("start"), offset.get("end")
    if (
        isinstance(start, int)
        and not isinstance(start, bool)
        and isinstance(end, int)
        and not isinstance(end, bool)
        and 0 <= start <= end
    ):
        return start, end
    return None


def _match(data: object, root: Path, paths: dict[str, str]) -> Match:
    entry = _object(data, "match")
    rule, file = entry.get("ruleId"), entry.get("file")
    if not isinstance(rule, str) or not isinstance(file, str):
        raise OutputError("match has no rule id or file")
    span = _object(entry.get("range"), "range")
    line = _object(span.get("start"), "start").get("line")
    if not isinstance(line, int) or isinstance(line, bool):
        raise OutputError("match has no line")
    end = span.get("end")
    last = end.get("line") if is_object(end) else None
    path = paths.get(file)
    if path is None:
        path = paths[file] = relative_posix(file, root)
    return Match(
        rule=rule,
        path=path,
        line=line + 1,
        captures=_captures(entry.get("metaVariables")),
        capture_lines=_capture_lines(entry.get("metaVariables")),
        end_line=last + 1
        if isinstance(last, int) and not isinstance(last, bool)
        else 0,
        byte_range=_byte_range(span.get("byteOffset")),
    )


def parse_matches(text: str, root: Path) -> list[Match]:
    """Parse ``ast-grep scan --json=stream`` output, one JSON object per line.

    Raises ``ValueError`` (including ``json.JSONDecodeError``) when a line is
    not a match of the expected shape. Each file's relative path is worked
    out once: a file has many matches.
    """
    paths: dict[str, str] = {}
    # Not splitlines(): source text in the JSON may hold a raw U+2028 or form feed.
    return [
        _match(json.loads(line), root, paths)
        for line in text.split("\n")
        if line.strip()
    ]


def _path_batches(paths: Sequence[str]) -> Iterator[Sequence[str]]:
    """Yield paths bounded by item count and command argument size."""
    limit = _WINDOWS_PATH_BYTES if sys.platform == "win32" else _OTHER_PATH_BYTES
    batch: list[str] = []
    size = 0
    for path in paths:
        path_size = len(os.fsencode(path)) + 1
        if batch and (len(batch) == BATCH_FILES or size + path_size > limit):
            yield batch
            batch, size = [], 0
        batch.append(path)
        size += path_size
    if batch:
        yield batch


def run_astgrep(
    root: Path, paths: Sequence[str], config: Path, *, timeout: float = ASTGREP_TIMEOUT
) -> list[Match] | ToolResult:
    """Scan ``paths`` (repo-relative) with every rule ``config`` lists.

    ast-grep prints up to 100 times the size of the source, so this scans in
    batches and keeps only the parsed matches. ``timeout`` covers all batches.
    """
    matches: list[Match] = []
    deadline = time.monotonic() + timeout
    for batch in _path_batches(paths):
        args = ["scan", "-c", str(config), "--json=stream", "--", *batch]
        left = max(deadline - time.monotonic(), 0.001)
        result = run_tool(ASTGREP_ENV, ASTGREP_DEFAULT, args, root, left)
        found = parse_output(
            result, lambda text: parse_matches(text, root.resolve()), UNPARSEABLE
        )
        if isinstance(found, ToolResult):
            return found
        matches += found
    return matches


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
    found: dict[str, set[str]] = {}
    for match in matches:
        language = RULE_LANGUAGE.get(match.rule)
        if language is None:
            continue
        modules = imported_modules(match)
        for category, languages in table.items():
            prefixes = languages.get(language, ())
            if any(prefix_matches(m, p) for m in modules for p in prefixes):
                found.setdefault(match.path, set()).add(category)
    return found
