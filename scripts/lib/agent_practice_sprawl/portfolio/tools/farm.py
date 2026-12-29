"""Copy each repo's source files at ``HEAD`` into the farm folder.

The farm holds each repo's source files as they are at ``HEAD``. They are
regular files streamed from ``git cat-file --batch``, not links to the working tree.
A repo that is mid-rebase or has uncommitted edits is therefore read at its
last commit, nothing is written inside a scanned repo, and the farm has no
directory links for jscpd to follow. Files go in ``dest``, a folder outside
every scanned repo.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches
from agent_practice_sprawl.portfolio.tools.blobstream import Blob, stream
from agent_practice_sprawl.portfolio.tools.repo_git import run_git
from agent_practice_sprawl.portfolio.tools.repos import (
    ABSENT_OBJECT,
    LANGUAGES,
    repo_names,
)

if TYPE_CHECKING:
    from agent_practice_sprawl.portfolio.tools.repos import Repo


MAX_FILE_BYTES: Final = 1_000_000


MAX_REPO_BYTES: Final = 100_000_000


REGULAR_MODES: Final = frozenset({"100644", "100755"})


SKIPPED_GLOBS: Final = (
    "**/node_modules/**",
    "**/vendor/**",
    "**/third_party/**",
    "**/dist/**",
    "**/build/**",
    "**/target/**",
    "**/.venv/**",
    "**/__pycache__/**",
    "**/*.min.js",
    "**/*_pb2.py",
    "**/*_pb2_grpc.py",
    "**/*.generated.*",
    "**/*.gen.*",
)


@dataclass(frozen=True)
class Skipped:
    repo: str
    reason: str
    transient: bool = True
    """False when every run will skip it again: a repo over the size cap, or
    a file whose name is too long to write. Only a transient skip leaves the
    farm scans incomplete."""


@dataclass(frozen=True)
class Farm:
    index: dict[str, tuple[str, str]]
    """Farm file path to ``(repo, path)``."""
    skipped: list[Skipped]
    """Repos that added nothing, and files left out, each with the reason."""


@dataclass(frozen=True)
class _Listing:
    blobs: list[Blob]
    absent: list[str]
    """Source paths whose blob a partial clone does not hold; ``ls-tree -l``
    shows their size as ``BAD`` when lazy fetch is off."""


def _listing(repo: Path) -> _Listing | str:
    """List the source blobs at ``HEAD``, or the reason git could not."""
    result = run_git(("ls-tree", "-r", "-l", "-z", "HEAD"), repo)
    if not result.ok:
        return result.error
    blobs: list[Blob] = []
    absent: list[str] = []
    for entry in result.stdout.split("\0"):
        meta, _, path = entry.partition("\t")
        fields = meta.split()
        if len(fields) != 4 or fields[0] not in REGULAR_MODES or not path:
            continue
        if fields[3] == "BAD":
            if _is_source(path):
                absent.append(path)
            continue
        size = int(fields[3]) if fields[3].isdigit() else MAX_FILE_BYTES + 1
        if size <= MAX_FILE_BYTES and _is_source(path):
            blobs.append(Blob(fields[2], path, size))
    return _Listing(blobs, absent)


def _is_source(path: str) -> bool:
    pure = PurePosixPath(path)
    return (
        pure.suffix in LANGUAGES
        and not pure.is_absolute()
        and ".." not in pure.parts
        and not matches(path, SKIPPED_GLOBS)
    )


def _clear(base: Path, failure: str) -> str:
    """Remove a half-copied repo, so it does not look scanned; add any failure to the reason."""
    try:
        shutil.rmtree(base)
    except FileNotFoundError:
        return failure
    except OSError as error:
        return f"{failure}; could not remove {base.name}: {error.strerror or error}"
    return failure


def _farm_repo(
    name: str, repo: Repo, base: Path
) -> tuple[dict[str, tuple[str, str]], list[Skipped]]:
    """Copy one repo into ``base``: its index entries and what was skipped."""
    listing = _listing(repo.path)
    if isinstance(listing, str):
        return {}, [Skipped(name, listing)]
    blobs = listing.blobs
    if sum(blob.size for blob in blobs) > MAX_REPO_BYTES:
        cap = f"source over {MAX_REPO_BYTES // 10**6} MB"
        return {}, [Skipped(name, cap, transient=False)]
    streamed = stream(repo.path, blobs, base)
    if streamed.failure is not None:
        return {}, [Skipped(name, _clear(base, streamed.failure))]
    lost = {*streamed.unwritten, *streamed.absent}
    index = {str(base / b.path): (name, b.path) for b in blobs if b.path not in lost}
    skipped = [
        Skipped(name, f"{ABSENT_OBJECT}: {path}", transient=False)
        for path in (*listing.absent, *streamed.absent)
    ]
    skipped.extend(
        Skipped(name, f"file name too long to copy: {path}", transient=False)
        for path in streamed.unwritten
    )
    return index, skipped


def build_farm(repos: list[Repo], dest: Path) -> Farm:
    """Write each repo's source files at ``HEAD`` under ``dest/<repo>/<path>``.

    Files are streamed from ``git cat-file --batch``. A repo whose listing
    fails, whose source is over ``MAX_REPO_BYTES``, whose read times out or
    whose files cannot be written is left out, its folder removed, and named
    in ``Farm.skipped`` with the reason. A file whose name is too long to
    write is left out alone and named there too.
    """
    root = dest.resolve()
    index: dict[str, tuple[str, str]] = {}
    skipped: list[Skipped] = []
    for name, repo in repo_names(repos).items():
        added, left_out = _farm_repo(name, repo, root / name)
        index.update(added)
        skipped.extend(left_out)
    return Farm(index, skipped)
