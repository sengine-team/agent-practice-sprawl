"""A crate's own Rust files, as code alone: no comments and no string literals."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from pathlib import Path

# A char literal is matched so that '"' does not open a string. A lifetime has
# no closing quote, so it does not match.
_NOT_CODE: Final = re.compile(
    r"""(?P<line>//[^\n]*)
    |(?P<block>/\*)
    |\b[bc]?r(?P<hashes>\#*)"(?s:.*?)"(?P=hashes)
    |(?:\b[bc])?"(?s:\\.|[^"\\])*"
    |'(?:\\.[^'\n]*|[^\\'\n])'""",
    re.VERBOSE,
)
_BLOCK: Final = re.compile(r"/\*|\*/")
# An attribute up to a value, such as ``#[serde(with = ``. Prose ones are left out.
_ATTRIBUTE_VALUE: Final = re.compile(
    r"""\#!?\[(?!\s*(?:doc|deprecated|must_use)\b)(?:[^\[\]"]|"[^"\n]*")*=\s*"""
)
_PATH_STRING: Final = re.compile(r'''"((?:::)?\w+(?:::\w+)+)"''')
_TARGET_FOLDERS: Final = frozenset({"tests", "benches", "examples"})


def _comment_end(text: str, start: int) -> int:
    """Where the block comment opened just before ``start`` ends; these nest."""
    depth = 1
    for mark in _BLOCK.finditer(text, start):
        depth += 1 if mark[0] == "/*" else -1
        if not depth:
            return mark.end()
    return len(text)


def _attribute_path(text: str, found: re.Match[str]) -> str:
    """The path a string names as an attribute's value, or nothing."""
    path = _PATH_STRING.fullmatch(found[0])
    start = text.rfind("#", 0, found.start())
    if path is None or start < 0:
        return ""
    return path[1] if _ATTRIBUTE_VALUE.fullmatch(text, start, found.start()) else ""


def code_only(text: str) -> str:
    """``text`` with each comment and literal replaced by one space, in one pass.

    A path that an attribute takes as a string stays, since it is a use.
    """
    kept: list[str] = []
    at = 0
    while found := _NOT_CODE.search(text, at):
        kept.append(text[at : found.start()])
        if path := _attribute_path(text, found):
            kept.append(path)
        at = _comment_end(text, found.end()) if found["block"] else found.end()
    return " ".join([*kept, text[at:]])


def _other_code(path: Path, base: Path, crate: Path) -> bool:
    """Whether ``path`` below ``base`` is not part of the crate rooted there."""
    folders = path.relative_to(base).parts[:-1]
    walked = [base.joinpath(*folders[: n + 1]) for n in range(len(folders))]
    return any(
        folder.name == "target"
        or folder.name.startswith(".")
        or (folder.name in _TARGET_FOLDERS and folder.parent == crate)
        or (folder != crate and (folder / "Cargo.toml").is_file())
        for folder in walked
    )


def crate_sources(root: Path, root_file: str, crate: Path) -> dict[str, str]:
    """The code of each Rust file of the crate, beside or below ``root_file``.

    ``crate`` is the folder of its ``Cargo.toml``, where Cargo looks for the
    tests, benches and examples that are targets of their own.
    """
    base = (root / root_file).parent
    return {
        path.relative_to(root).as_posix(): code_only(
            path.read_text(encoding="utf-8", errors="replace")
        )
        for path in sorted(base.rglob("*.rs"))
        if path.is_file() and not _other_code(path, base, crate)
    }
