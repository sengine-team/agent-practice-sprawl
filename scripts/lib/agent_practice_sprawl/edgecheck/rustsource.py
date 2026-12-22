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
_TARGET_FOLDERS: Final = frozenset({"tests", "benches", "examples"})


def _comment_end(text: str, start: int) -> int:
    """Where the block comment opened just before ``start`` ends; these nest."""
    depth = 1
    for mark in _BLOCK.finditer(text, start):
        depth += 1 if mark[0] == "/*" else -1
        if not depth:
            return mark.end()
    return len(text)


def code_only(text: str) -> str:
    """``text`` with each comment and literal replaced by one space, in one pass."""
    kept: list[str] = []
    at = 0
    while found := _NOT_CODE.search(text, at):
        kept.append(text[at : found.start()])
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
