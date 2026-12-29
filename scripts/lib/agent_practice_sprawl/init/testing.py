"""Group test files into one ``tests.<module>`` per source module, for init.

Each test file goes to the first source module that fits, in this order:

1. A test folder inside a source folder (``src/core/tests/x.py``) belongs to the
   module that owns ``src/core``.
2. A test folder that mirrors a source folder (``tests/web/x.py`` and a folder
   ``web`` in the source) belongs to the module owning the files in that
   folder. The deepest mirrored folder wins.
3. A test named for a source file (``test_x.py``, ``x_test.py``, ``x.test.ts``,
   ``x.spec.ts``) belongs to the module owning ``x.*``, when exactly one module
   owns a file with that stem.

A file nothing fits stays in the catch-all ``tests`` module. Ties between
modules go to the one with more matching files, then the first by name.
"""

from __future__ import annotations

from collections import Counter
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final, final

from agent_practice_sprawl.files import matches
from agent_practice_sprawl.init.proposal import ProposedModule, ProposedTests
from agent_practice_sprawl.lines import TEST_MODULE_PREFIX

if TYPE_CHECKING:
    from collections.abc import Sequence

TEST_FOLDERS: Final = frozenset({"tests", "test", "__tests__", "spec", "specs"})
SKIPPED_STEMS: Final = frozenset({"__init__", "__main__", "index", "conftest"})
TEST_PREFIX: Final = "test_"
TEST_SUFFIXES: Final = ("_test", ".test", ".spec")


def stem_of_test(path: str) -> str | None:
    """Return the source stem a test file is named for, or None."""
    name = PurePosixPath(path).stem
    if name.startswith(TEST_PREFIX):
        return name.removeprefix(TEST_PREFIX) or None
    for suffix in TEST_SUFFIXES:
        if name.endswith(suffix):
            return name.removesuffix(suffix) or None
    return None


def _best(counts: Counter[str]) -> str | None:
    if not counts:
        return None
    return min(counts, key=lambda name: (-counts[name], name))


@final
class _Index:
    """What the source modules own, looked up by folder name and file stem."""

    def __init__(self, modules: Sequence[ProposedModule]) -> None:
        self.modules: Sequence[ProposedModule] = modules
        self.by_folder: dict[str, Counter[str]] = {}
        self.under_folder: dict[str, Counter[str]] = {}
        stems: dict[str, set[str]] = {}
        for module in modules:
            for path in module.files:
                parts = PurePosixPath(path).parent.parts
                if parts:
                    self.by_folder.setdefault(parts[-1], Counter())[module.name] += 1
                for part in set(parts):
                    self.under_folder.setdefault(part, Counter())[module.name] += 1
                stem = PurePosixPath(path).stem
                if stem not in SKIPPED_STEMS:
                    stems.setdefault(stem, set()).add(module.name)
        self.by_stem: dict[str, str] = {
            s: next(iter(m)) for s, m in stems.items() if len(m) == 1
        }

    def owner_of_folder(self, prefix: str) -> str | None:
        probe = f"{prefix}/x"
        return next((m.name for m in self.modules if matches(probe, m.paths)), None)

    def mirrored(self, folders: Sequence[str]) -> str | None:
        for folder in reversed(folders):
            found = _best(self.by_folder.get(folder, Counter())) or _best(
                self.under_folder.get(folder, Counter())
            )
            if found is not None:
                return found
        return None


def _owner(index: _Index, path: str) -> str | None:
    parts = PurePosixPath(path).parent.parts
    at = next((i for i, part in enumerate(parts) if part in TEST_FOLDERS), None)
    if at is not None:
        found = (
            index.owner_of_folder("/".join(parts[:at]))
            if at > 0
            else index.mirrored(parts[at + 1 :])
        )
        if found is not None:
            return found
    stem = stem_of_test(path)
    return None if stem is None else index.by_stem.get(stem)


def _folders(files: Sequence[str]) -> list[str]:
    """Every folder holding one of ``files``, shortest first, minus test folders."""
    found = {
        PurePosixPath(*PurePosixPath(path).parts[:depth]).as_posix()
        for path in files
        for depth in range(1, len(PurePosixPath(path).parts))
        if PurePosixPath(path).parts[depth - 1] not in TEST_FOLDERS
    }
    return sorted(found, key=lambda f: (len(PurePosixPath(f).parts), f))


def _within(path: str, folders: Sequence[str]) -> bool:
    return any(path.startswith(f"{folder}/") for folder in folders)


def _globs(files: Sequence[str], every_test: Sequence[str]) -> tuple[str, ...]:
    """Name whole folders when all their test files go to one module.

    A folder glob lets a new test file there join the module. A folder named
    ``tests`` is never a glob, so a lone module does not claim the whole tree.
    """
    mine = set(files)
    chosen: list[str] = []
    for folder in _folders(files):
        if _within(folder, chosen):
            continue
        inside = [p for p in every_test if p.startswith(f"{folder}/")]
        if inside and mine.issuperset(inside):
            chosen.append(folder)
    loose = [p for p in files if not _within(p, chosen)]
    return (*(f"{c}/**" for c in chosen), *sorted(loose))


def propose_test_modules(
    modules: Sequence[ProposedModule], test_files: Sequence[str]
) -> tuple[ProposedTests, ...]:
    """Return a ``tests.<module>`` per source module that has test files."""
    index = _Index(modules)
    grouped: dict[str, list[str]] = {}
    for path in sorted(test_files):
        owner = _owner(index, path)
        if owner is not None:
            grouped.setdefault(owner, []).append(path)
    return tuple(
        ProposedTests(
            f"{TEST_MODULE_PREFIX}{name}",
            _globs(files, test_files),
            tuple(files),
        )
        for name, files in sorted(grouped.items())
    )
