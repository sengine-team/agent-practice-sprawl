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
_PATH_STRING: Final = re.compile('''"((?:::)?\\w+(?:::\\w+)+)"''')
# The serde and schemars keys whose string names a path or a type. Any other
# string, such as a new name or a lint reason, is prose.
_PATH_KEY: Final = re.compile(
    r"\b(?:with|serialize_with|deserialize_with|default|skip_serializing_if"
    r"|schema_with|crate|remote|getter|from|try_from|into)\s*=\s*\Z"
)
_TOKEN: Final = re.compile(r"#\[|\w+|\S")
_PATH_ATTRIBUTES: Final = frozenset({"serde", "schemars"})
_TARGET_FOLDERS: Final = frozenset({"tests", "benches", "examples"})


def _comment_end(text: str, start: int) -> int:
    """Where the block comment opened just before ``start`` ends; these nest."""
    depth = 1
    for mark in _BLOCK.finditer(text, start):
        depth += 1 if mark[0] == "/*" else -1
        if not depth:
            return mark.end()
    return len(text)


class _Attribute:
    """The attribute that the code is in, read one segment at a time."""

    def __init__(self) -> None:
        self.groups: list[str] | None = None  # Open parentheses, by name.
        self.word: str = ""
        self.key: bool = False

    def read(self, code: str) -> None:
        for token in _TOKEN.findall(code):
            if token == "#[":
                self.groups = []
            elif token in {";", "{"}:
                self.groups = None
            elif self.groups is not None and token == "(":
                self.groups.append(self.word)
            elif self.groups and token == ")":
                self.groups.pop()
            self.word = token
        if code.strip():  # A comment may stand between a key and its value.
            self.key = _PATH_KEY.search(code) is not None

    def takes_path(self) -> bool:
        """Whether a path key of serde or schemars, even in ``cfg_attr``, takes it."""
        outer, inner = (self.groups or [])[:-1], (self.groups or [])[-1:]
        named = self.key and bool(_PATH_ATTRIBUTES.intersection(inner))
        return named and all(name == "cfg_attr" for name in outer)


def code_only(text: str) -> str:
    """``text`` with each comment and literal replaced by one space, in one pass.

    A path that serde or schemars takes as a string stays, since it is a use.
    """
    kept: list[str] = []
    attribute, at = _Attribute(), 0
    while found := _NOT_CODE.search(text, at):
        kept.append(text[at : found.start()])
        attribute.read(kept[-1])
        if (path := _PATH_STRING.fullmatch(found[0])) and attribute.takes_path():
            kept.append(path[1])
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
