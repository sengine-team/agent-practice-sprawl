"""Which files moved since the baseline was committed (owner decision 50).

Findings are keyed by path, so a moved file's old findings would count as
new. ``moves_since_baseline`` is the one map from old paths to new ones;
``compare.follow_moves`` rewrites the baseline through it before comparing.
Every git call in one check shares one ``gitcalls.Deadline``; edges are
traced in ``moved_edges``.
"""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.baseline import BASELINE_NAME, BASELINE_PATH
from agent_practice_sprawl.config import ConfigError, parse_config
from agent_practice_sprawl.gitcalls import GIT_SECONDS, Deadline, git_result, run_git
from agent_practice_sprawl.lines import UNASSIGNED, module_of
from agent_practice_sprawl.names import CONFIG, PREVIOUS_CONFIGS, PREVIOUS_RELEASES

if TYPE_CHECKING:
    from agent_practice_sprawl.config import Config

MOVES_NOTES: Final = "moves_notes"
"""Extra key: the notes below, shown as ``INFO`` lines."""
OUT_OF_TIME: Final = (
    f"git took over {GIT_SECONDS:g} s to find the files moved since the baseline; "
    "moves are not followed this run, so a moved file's findings may show as new"
)
SKIPPED_DETAIL: Final = (
    "git skipped inexact rename detection, too many files changed since the "
    "baseline's commit; a moved file with edits may show as new. "
    "Raise git's diff.renameLimit."
)
SKIPPED_MARK: Final = b"rename detection was skipped"


def _parse_renames(out: bytes) -> dict[str, str]:
    """Read ``git diff --name-status -z`` output into old path -> new path."""
    fields = [raw.decode("utf-8", errors="replace") for raw in out.split(b"\0")]
    renames: dict[str, str] = {}
    i = 0
    while i < len(fields) and fields[i]:
        status = fields[i]
        if status[0] in "RC":
            if status[0] == "R" and i + 2 < len(fields):
                renames[fields[i + 1]] = fields[i + 2]
            i += 3
        else:
            i += 2
    return renames


def _index_with(
    root: Path, untracked: bytes, folder: Path, deadline: Deadline
) -> Path | None:
    """A copy of the repo's index in ``folder`` with ``untracked`` added as
    intent-to-add, or None when git cannot make one."""
    index = run_git(root, "rev-parse", "--git-path", "index", deadline=deadline)
    if index is None:
        return None
    copy = folder / "index"
    try:
        shutil.copyfile(root / index.decode().strip(), copy)
    except OSError:
        return None
    add = ("add", "-N", "--pathspec-from-file=-", "--pathspec-file-nul")
    added = run_git(root, *add, deadline=deadline, index=copy, given=untracked)
    return None if added is None else copy


class Renamed(NamedTuple):
    renames: dict[str, str]
    """Old path -> new path."""
    skipped: bool
    """git skipped inexact rename detection: too many files changed."""


def renamed_since(root: Path, commit: str, deadline: Deadline | None = None) -> Renamed:
    """Map old path to new path for files git sees renamed since ``commit``.

    Committed, staged, unstaged and untracked moves all count, with git's
    default 50% similarity, so a move with small edits counts too. Untracked
    files are added to a copy of the index, so the repo's own index is not
    touched; when no copy can be made, untracked moves are not seen. Paths
    are relative to ``root``. Any git failure, such as a repo with no
    commits, gives no renames.
    """
    budget = Deadline() if deadline is None else deadline
    diff = ("diff", "-M", "--relative", "--name-status", "-z", commit, "--")
    untracked = run_git(
        root, "ls-files", "-o", "--exclude-standard", "-z", deadline=budget
    )
    with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-moves-") as folder:
        index = (
            _index_with(root, untracked, Path(folder), budget) if untracked else None
        )
        done = git_result(root, diff, budget, index=index)
    if done is None or done.returncode != 0:
        return Renamed({}, skipped=False)
    return Renamed(_parse_renames(done.stdout), SKIPPED_MARK in done.stderr)


PREVIOUS_BASELINES: Final = tuple(
    f"{state}/{BASELINE_NAME}" for _, state in PREVIOUS_RELEASES
)
"""Where earlier releases kept the baseline."""


def baseline_commit(root: Path, deadline: Deadline | None = None) -> str | None:
    """The last commit that changed the baseline's content, or None.

    A check writes the baseline and it is committed with the work it
    measured, so its identities name the paths of that commit. A commit that
    only moved the file from an earlier release's location measured nothing,
    so history is followed past it. None when no commit changed it, or when
    the file now differs from that commit's: a later check already rewrote it
    for the moves it saw.
    """
    budget = Deadline() if deadline is None else deadline
    found = _content_commit(root, budget)
    if found is None:
        return None
    commit, then = found
    old = _blob(root, f"{commit}:./{then}", budget)
    now = run_git(root, "hash-object", "--", BASELINE_PATH.as_posix(), deadline=budget)
    if old is None or now is None or old != now.decode().strip():
        return None
    return commit


def _content_commit(root: Path, budget: Deadline) -> tuple[str, str] | None:
    """The newest commit that changed the baseline's content, with its path then.

    Each earlier location is followed at most once, so this reads a few
    commits however long the history is.
    """
    path = BASELINE_PATH.as_posix()
    commit = _last_commit(root, "HEAD", path, budget)
    for _ in range(len(PREVIOUS_BASELINES) + 1):
        if commit is None:
            return None
        before = _moved_from(root, commit, path, budget)
        if before is None:
            return commit, path
        found = _last_commit(root, f"{commit}^", before, budget)
        if found is None:
            return commit, path
        commit, path = found, before
    # More hops than known locations means the moves loop; keep the last commit found.
    return None if commit is None else (commit, path)


def _moved_from(root: Path, commit: str, path: str, budget: Deadline) -> str | None:
    """The earlier baseline location ``commit`` only renamed to ``path``, if any."""
    now = _blob(root, f"{commit}:./{path}", budget)
    for old in PREVIOUS_BASELINES:
        if old == path or _blob(root, f"{commit}:./{old}", budget) is not None:
            continue
        if now is not None and _blob(root, f"{commit}^:./{old}", budget) == now:
            return old
    return None


def _last_commit(root: Path, start: str, path: str, budget: Deadline) -> str | None:
    out = run_git(root, "log", "-1", "--format=%H", start, "--", path, deadline=budget)
    commit = "" if out is None else out.decode().strip()
    return commit or None


def _blob(root: Path, spec: str, budget: Deadline) -> str | None:
    out = run_git(root, "rev-parse", "--verify", "--quiet", spec, deadline=budget)
    return None if out is None else out.decode().strip() or None


def config_at(root: Path, commit: str, deadline: Deadline | None = None) -> Config:
    """Read the config at the baseline's commit, under an earlier release's name if need be.

    Raises ``ConfigError`` when the file is missing or invalid.
    """
    for name in (CONFIG, *PREVIOUS_CONFIGS):
        out = run_git(root, "show", f"{commit}:./{name}", deadline=deadline)
        if out is not None:
            return parse_config(out.decode("utf-8", errors="replace"))
    raise ConfigError(f"no {CONFIG} at the baseline's commit {commit[:12]}")


@dataclass(frozen=True)
class Moves:
    """Files moved since the baseline's commit, and the config of that commit."""

    renames: dict[str, str]
    """Old path -> new path."""
    before: Config
    """The config at the baseline's commit, else the current one."""
    commit: str = "HEAD"
    """The commit the baseline's paths name."""
    notes: tuple[str, ...] = ()
    """Why moves were followed only in part, for ``INFO`` lines."""
    skipped: bool = field(default=False, compare=False)
    """git skipped inexact rename detection; see ``SKIPPED_DETAIL``."""

    @cached_property
    def _former(self) -> dict[str, str]:
        return {new: old for old, new in self.renames.items()}

    def old_path(self, path: str) -> str:
        """The path that ``path`` had at the baseline's commit."""
        return self._former.get(path, path)

    def old_module(self, path: str) -> str:
        """The module ``path``'s old path was in at the baseline's commit."""
        return module_of(self.before, self.old_path(path))

    @cached_property
    def _modules_then(self) -> frozenset[str]:
        return frozenset({UNASSIGNED, *(m.name for m in self.before.modules)})

    def is_new_module(self, name: str) -> bool:
        """True when no module ``name`` existed at the baseline's commit: a new
        or split module, so files assigned to it bring their old findings."""
        return name not in self._modules_then


def moves_since_baseline(
    root: Path, cfg: Config, *, deadline: Deadline | None = None
) -> Moves:
    """The files moved since the baseline was committed, with that commit's config.

    With no usable baseline commit, the moves are those since HEAD, as before
    decision 50. When the old config cannot be read, ``cfg`` stands in, with
    a note. When ``deadline`` runs out, no moves are followed, with a note.
    """
    budget = Deadline() if deadline is None else deadline
    commit = baseline_commit(root, budget)
    before: Config = cfg
    notes: tuple[str, ...] = ()
    if commit is not None:
        try:
            before = config_at(root, commit, budget)
        except ConfigError as error:
            fallback = "moved files take their old modules from the current agent-practice-sprawl.toml"
            notes = (f"{error}; {fallback}",)
    renamed = renamed_since(root, commit or "HEAD", budget)
    if budget.ran_out:
        return Moves({}, cfg, notes=(OUT_OF_TIME,))
    return Moves(renamed.renames, before, commit or "HEAD", notes, renamed.skipped)
