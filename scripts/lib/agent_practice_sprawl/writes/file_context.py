"""What the names in one file mean while its writes are read."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.writes.declarations import binding_kinds, build_lexical
from agent_practice_sprawl.writes.rust_paths import rust_module, rust_target
from agent_practice_sprawl.writes.targets import path_value, rule_parts, string_literal

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

    from agent_practice_sprawl.readers.matches import Match
    from agent_practice_sprawl.writes.lexical import Lexical
CONST: Final = "const"
STATIC: Final = "static"
IMPORT_PYTHON: Final = "import-python"


@dataclass(frozen=True)
class FileContext:
    constants: dict[str, str]
    lexical: Lexical
    path: str
    repo: RepoNames


def rust_statics(
    matches: Iterable[Match], files: Collection[str] = ()
) -> dict[tuple[str, str], str]:
    """Index mutable statics by Cargo target and fully qualified path."""
    declared: dict[tuple[str, str], str] = {}
    for match in matches:
        if (rule_parts(match.rule) or ("", ""))[0] != STATIC:
            continue
        module = rust_module(match.path)
        inline = match.captures.get("MOD", "")
        name = match.captures.get("NAME", "")
        qualified = "::".join([*module, *([inline] if inline else []), name])
        declared[(rust_target(match.path, files), qualified)] = match.path
    return declared


@dataclass(frozen=True)
class RepoNames:
    files: frozenset[str]
    python_roots: tuple[str, ...]
    rust_statics: Mapping[tuple[str, str], str]
    cpp_vars: Mapping[str, frozenset[str]]
    by_path: Mapping[str, Sequence[Match]]


def _constants(raw: Mapping[str, str]) -> dict[str, str]:
    """The path each module constant names, through other literal constants."""
    literals = {n: string_literal(v) for n, v in raw.items()}
    plain = {n: v for n, v in literals.items() if v is not None}
    constants = {n: path_value(v, plain) for n, v in raw.items()}
    return {n: v for n, v in constants.items() if v is not None}


def context_of(
    path: str, path_matches: Sequence[Match], repo: RepoNames
) -> FileContext:
    tagged: list[tuple[Match, str]] = []
    raw: dict[str, str] = {}
    for match in path_matches:
        parts = rule_parts(match.rule)
        if parts is not None:
            tagged.extend((match, kind) for kind in binding_kinds(match, parts[0]))
            if parts[0] == CONST:
                raw[match.captures.get("NAME", "")] = match.captures.get("VAL", "")
        elif match.rule == IMPORT_PYTHON and match.captures.get("NAMES"):
            tagged.append((match, "from"))
    return FileContext(_constants(raw), build_lexical(tagged), path, repo)
