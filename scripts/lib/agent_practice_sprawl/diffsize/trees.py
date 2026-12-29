"""Write git trees and measure the diff between two of them."""

from __future__ import annotations

import math
import os
import shutil
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import matches
from agent_practice_sprawl.names import STATE
from agent_practice_sprawl.readers.gitcalls import GIT_TIMEOUT, Deadline, run_git

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from agent_practice_sprawl.config import Config
LOCK_NAMES: Final = frozenset(
    {
        "uv.lock",
        "Cargo.lock",
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "poetry.lock",
        "Gemfile.lock",
        "composer.lock",
        "go.sum",
    }
)


def git_output(
    root: Path,
    *args: str,
    extra_env: Mapping[str, str] | None = None,
    deadline: float = math.inf,
    stdin: str | None = None,
) -> str | None:
    """Return git's stdout, or None when git fails or runs out of time.

    ``extra_env`` is added to git's environment. ``deadline`` is a
    ``time.monotonic()`` instant, ``math.inf`` by default; no call outlives it.
    File names that are not UTF-8 survive the round trip.
    """
    budget = Deadline(min(GIT_TIMEOUT, deadline - time.monotonic()))
    given = None if stdin is None else os.fsencode(stdin)
    out = run_git(root, *args, deadline=budget, extra_env=extra_env, given=given)
    return None if out is None else os.fsdecode(out)


def _git_path(root: Path, name: str, deadline: float = math.inf) -> Path | None:
    out = git_output(root, "rev-parse", "--git-path", name, deadline=deadline)
    return root / out.strip() if out and out.strip() else None


@dataclass(frozen=True)
class ObjectStore:
    """Where snapshots read and write git objects, and when git must stop.

    New objects go into ``objects``. The repo's own objects and those in
    ``alternates``, such as a kept snapshot, are read too, never written.
    """

    objects: Path
    alternates: Sequence[Path] = ()
    deadline: float = math.inf

    def env(self, root: Path) -> dict[str, str] | None:
        """What points git at this store, or None when git cannot find its own."""
        real = _git_path(root, "objects", self.deadline)
        if real is None:
            return None
        self.objects.mkdir(parents=True, exist_ok=True)
        folders = os.pathsep.join(map(str, (real, *self.alternates)))
        return {
            "GIT_OBJECT_DIRECTORY": str(self.objects),
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": folders,
        }

    def git(self, root: Path, *args: str, stdin: str | None = None) -> str | None:
        """Run git on this store; None as for ``git_output``."""
        env = self.env(root)
        if env is None:
            return None
        return git_output(
            root, *args, extra_env=env, deadline=self.deadline, stdin=stdin
        )


def seed_index(
    root: Path, index: Path, env: Mapping[str, str], deadline: float
) -> bool:
    """Fill the temporary index: copy the real one, else read HEAD, else leave it empty.

    Copying keeps the stat data, so ``git add -A`` does not rehash unchanged files.
    """
    real = _git_path(root, "index", deadline)
    if real is not None:
        try:
            shutil.copyfile(real, index)
        except OSError:
            pass
        else:
            return True
    if (
        git_output(root, "rev-parse", "--verify", "-q", "HEAD", deadline=deadline)
        is None
    ):
        return True
    read = git_output(root, "read-tree", "HEAD", extra_env=env, deadline=deadline)
    return read is not None


def _excluded(path: str, cfg: Config) -> bool:
    posix = PurePosixPath(path)
    if posix.parts[:1] == (STATE,):
        return True
    if posix.name in LOCK_NAMES or posix.suffix == ".lock":
        return True
    return matches(path, (*cfg.generated, *cfg.vendor))


def snapshot_tree(root: Path, store: ObjectStore) -> str | None:
    """Return the git tree id of the working tree as it is now, or None on git failure.

    The tree holds tracked changes plus untracked files that are not ignored. It
    is built in a temporary index seeded from a copy of the real one, so the real
    index is never touched. Its new objects go into ``store``, not into the
    repository, and ``diff_between`` reads them there.
    """
    store_env, deadline = store.env(root), store.deadline
    if store_env is None:
        return None
    with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-index-") as scratch:
        index = Path(scratch) / "index"
        env = {**store_env, "GIT_INDEX_FILE": str(index)}
        if not seed_index(root, index, env, deadline):
            return None
        if git_output(root, "add", "-A", extra_env=env, deadline=deadline) is None:
            return None
        tree = git_output(root, "write-tree", extra_env=env, deadline=deadline)
    return tree.strip() if tree and tree.strip() else None


def _numstat_entries(out: str) -> Iterator[tuple[str, str, str]]:
    """Yield (added, deleted, new path) from ``git diff --numstat -z`` output."""
    fields = iter(out.split("\0"))
    for head in fields:
        parts = head.split("\t", 2)
        if len(parts) != 3:
            continue
        added, deleted, path = parts
        if not path:
            next(fields, "")
            path = next(fields, "")
        yield added, deleted, path


def diff_between(
    root: Path, cfg: Config, old: str, new: str, store: ObjectStore
) -> tuple[int, int] | None:
    """Return changed lines and files between two trees, with rename detection.

    A moved file counts its edited lines only (none for a pure move) and one
    file. Binary files count 0 lines and one file. Lock files, generated and
    vendor paths and the ``.agent-practice-sprawl`` folder are left out. Returns
    None when git fails or the store's ``deadline`` passes.
    """
    out = store.git(root, "diff", "--numstat", "-M", "-z", old, new)
    return None if out is None else numstat_size(out, cfg)


EMPTY_BLOB: Final = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"


def index_line(root: Path, name: str, deadline: float) -> str | None:
    """Return an ``update-index --index-info`` record naming the empty blob.

    The stat data stays empty, so git rehashes the working-tree file in memory
    when it diffs. An untracked nested repository becomes a gitlink at its HEAD.
    """
    path = root / name
    if name.endswith("/"):
        head = git_output(path, "rev-parse", "--verify", "-q", "HEAD", deadline=deadline)  # fmt: skip
        return None if head is None else f"160000 {head.strip()}\t{name.rstrip('/')}"
    try:
        mode = path.lstat().st_mode
    except OSError:
        return None
    kind = "120000" if stat.S_ISLNK(mode) else "100755" if mode & 0o111 else "100644"
    return f"{kind} {EMPTY_BLOB}\t{name}"


def numstat_size(out: str, cfg: Config) -> tuple[int, int]:
    lines = files = 0
    for added, deleted, path in _numstat_entries(out):
        if _excluded(path, cfg):
            continue
        files += 1
        if added.isdigit() and deleted.isdigit():
            lines += int(added) + int(deleted)
    return lines, files
