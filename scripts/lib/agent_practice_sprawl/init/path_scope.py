"""The folders ``init --paths`` limits a repo to."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import SOURCE_SUFFIXES, matches

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

ALL: Final = "**"
FOLDER_GLOB_END: Final = "/**"
GLOB_CHARS: Final = frozenset("*?[")


class PathsError(ValueError):
    """A ``--paths`` glob init cannot scope to."""


@dataclass(frozen=True)
class PathScope:
    """The folder globs init measures, each without its trailing ``/**``.

    An empty ``prefixes`` means the whole repo.
    """

    prefixes: tuple[str, ...] = ()

    def globs(self) -> tuple[str, ...]:
        """Return the folder globs, or ``("**",)`` for the whole repo."""
        if not self.prefixes:
            return (ALL,)
        return tuple(f"{prefix}{FOLDER_GLOB_END}" for prefix in self.prefixes)

    def contains(self, path: str) -> bool:
        """True when ``path`` is inside one of the folders."""
        return not self.prefixes or matches(path, self.globs())

    def root_of(self, path: str) -> str:
        """Return the scope root folder holding ``path``; ``""`` is the repo.

        A prefix has no ``**``, so its depth is fixed and the root is the
        path cut to that depth. The deepest matching prefix wins.
        """
        parts = PurePosixPath(path).parts
        best = ""
        for prefix in self.prefixes:
            depth = len(PurePosixPath(prefix).parts)
            if len(parts) > depth and PurePosixPath(*parts[:depth]).full_match(prefix):
                candidate = PurePosixPath(*parts[:depth]).as_posix()
                if len(candidate) > len(best):
                    best = candidate
        return best

    def source_globs(self, paths: Sequence[str]) -> list[str]:
        """Return source globs for the whole repo or suffixes found in scoped folders."""
        if not self.prefixes:
            return [f"**/*{suffix}" for suffix in sorted(SOURCE_SUFFIXES)]
        found: set[str] = set()
        for path in paths:
            suffix = PurePosixPath(path).suffix
            found.update(
                f"{prefix}/**/*{suffix}"
                for prefix in self.prefixes
                if matches(path, (f"{prefix}{FOLDER_GLOB_END}",))
            )
        return sorted(found)

    def test_globs(self, base: Sequence[str]) -> tuple[str, ...]:
        """Return the ``base`` test globs put under each folder.

        ``**/tests/**`` becomes ``<folder>/**/tests/**`` and the root-anchored
        ``tests/**`` becomes ``<folder>/tests/**``.
        """
        if not self.prefixes:
            return tuple(base)
        return tuple(f"{prefix}/{glob}" for prefix in self.prefixes for glob in base)


def _has_glob(text: str) -> bool:
    return any(char in GLOB_CHARS for char in text)


def _folder_text(root: Path, given: str, text: str) -> str:
    """Return ``text`` as a folder glob without ``/**``, or raise PathsError.

    A glob ending in ``/**`` is taken as is. A plain path must be a folder. A
    glob without ``/**``, such as ``plugins/*``, must match only folders.
    """
    if text.endswith(FOLDER_GLOB_END):
        return text.removesuffix(FOLDER_GLOB_END)
    if not _has_glob(text):
        target = root / text
        if not target.exists():
            raise PathsError(f"--paths {given!r} does not exist")
        if target.is_dir():
            return text
    elif ALL not in PurePosixPath(text).parts:
        found = list(root.glob(text))
        if found and all(match.is_dir() for match in found):
            return text
    raise PathsError(
        f"--paths {given!r} must be a folder, a glob that matches only folders, "
        "or a folder glob ending in /**, such as 'src/**'"
    )


def _prefix(root: Path, given: str) -> str:
    """Return the folder prefix of one ``--paths`` glob, or raise PathsError."""
    text = given.strip().removeprefix("./").rstrip("/")
    if text in {ALL, ""}:
        return ""
    path = PurePosixPath(text)
    if path.is_absolute() or ".." in path.parts:
        raise PathsError(
            f"--paths {given!r} must be a folder inside the repo, relative to its root"
        )
    path = PurePosixPath(_folder_text(root, given, text))
    if ALL in path.parts:
        raise PathsError(f"--paths {given!r} must have no ** before the final /**")
    return path.as_posix()


def parse_paths(root: Path, given: Sequence[str]) -> PathScope:
    """Return the scope of the ``--paths`` globs; no globs is the whole repo."""
    prefixes = [_prefix(root, glob) for glob in given]
    if "" in prefixes:
        return PathScope()
    return PathScope(tuple(dict.fromkeys(prefixes)))


def is_under(path: str, folder: str) -> bool:
    return path.startswith(f"{folder}/")
