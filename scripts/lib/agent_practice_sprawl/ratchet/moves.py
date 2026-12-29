"""Which files moved since the baseline was committed (owner decision 50).

Findings are keyed by path, so a moved file's old findings would count as
new. ``moves_since_baseline`` is the one map from old paths to new ones;
``compare.follow_moves`` rewrites the baseline through it before comparing.
Every git call in one check shares one ``gitcalls.Deadline``; edges are
traced in ``moved_edges``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.lines import UNASSIGNED, module_of
from agent_practice_sprawl.names import CONFIG, PREVIOUS_CONFIGS
from agent_practice_sprawl.ratchet.commits import baseline_commit, blob
from agent_practice_sprawl.ratchet.renames import renamed_since
from agent_practice_sprawl.readers.gitcalls import GIT_SECONDS, Deadline, run_git
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Config

MOVES_NOTES: Final = "moves_notes"
"""Extra key: the notes below, shown as ``INFO`` lines."""
OUT_OF_TIME: Final = (
    f"git took over {GIT_SECONDS:g} s to find the files moved since the baseline; "
    "moves are not followed this run, so a moved file's findings may show as new"
)
OBJECT_ID: Final = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")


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
    root: Path,
    cfg: Config,
    *,
    identity_origin: str | None = None,
    deadline: Deadline | None = None,
    state_root: Path | None = None,
) -> Moves:
    """The files moved since the baseline was committed, with that commit's config.

    With no usable baseline commit, the moves are those since HEAD, as before
    decision 50. When the old config cannot be read, ``cfg`` stands in, with
    a note. When ``deadline`` runs out, no moves are followed, with a note.
    """
    budget = Deadline() if deadline is None else deadline
    is_sidecar = state_root is not None and state_root.resolve() != root.resolve()
    commit = None
    if identity_origin is not None and OBJECT_ID.fullmatch(identity_origin):
        commit = blob(root, f"{identity_origin}^{{commit}}", budget)
    if commit is None and not is_sidecar:
        commit = baseline_commit(root, budget)
    before: Config = cfg
    notes: tuple[str, ...] = ()
    if commit is not None and not is_sidecar:
        try:
            before = config_at(root, commit, budget)
        except ConfigError as error:
            fallback = "moved files take their old modules from the current agent-practice-sprawl.toml"
            notes = (f"{error}; {fallback}",)
    renamed = renamed_since(root, commit or "HEAD", budget)
    if budget.ran_out:
        return Moves({}, cfg, notes=(OUT_OF_TIME,))
    return Moves(renamed.renames, before, commit or "HEAD", notes, renamed.skipped)
