"""Which languages a module or an import target belongs to."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.edgecheck.rules import owner_of

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.edgecheck.edges import Lang
RUST_PREFIX: Final = "crate::"
SUFFIX_LANGS: Final[Mapping[str, Lang]] = {
    ".py": "python",
    ".ts": "ts",
    ".tsx": "ts",
    ".js": "ts",
    ".mjs": "ts",
    ".cjs": "ts",
    ".rs": "rust",
    ".sh": "shell",
    ".bash": "shell",
    **dict.fromkeys((".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx"), "cpp"),
}
PACKAGE_LANGS: Final[frozenset[Lang]] = frozenset({"python", "ts", "rust"})
"""What a bare name such as ``requests`` or ``serde`` may be imported from."""


def module_langs(
    cfg: Config, files: Iterable[str], shell: Iterable[str] = ()
) -> dict[str, set[Lang]]:
    """The languages each module's files are written in; ``shell`` adds scripts with no suffix."""
    owner = owner_of(cfg)
    found: dict[str, set[Lang]] = {}
    for path in files:
        lang = SUFFIX_LANGS.get(PurePosixPath(path).suffix)
        if lang is not None:
            found.setdefault(owner(path), set()).add(lang)
    for path in shell:
        found.setdefault(owner(path), set()).add("shell")
    return found


def target_langs(target: str) -> frozenset[Lang]:
    """The languages an exception's ``import`` can be written for."""
    if target.startswith(RUST_PREFIX):
        return frozenset({"rust"})
    lang = SUFFIX_LANGS.get(PurePosixPath(target).suffix)
    if lang is not None and "/" in target:
        return frozenset({lang})
    if "/" in target and not target.startswith("@"):
        return frozenset({"ts", "shell"})
    return frozenset({"python"}) if "." in target else PACKAGE_LANGS
