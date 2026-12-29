"""The ``prune-accepted`` command: drop accepted smell rows the code no longer needs."""

from __future__ import annotations

import stat
import sys
from typing import TYPE_CHECKING

from agent_practice_sprawl.baseline import (
    BASELINE_PATH,
    Baseline,
    parse_baseline,
    prune_rows,
    write_baseline_bytes,
)
from agent_practice_sprawl.commands.common import (
    EXIT_OK,
    CliError,
    measure_target,
    target_of,
)
from agent_practice_sprawl.commands.stale_smells import (
    prune_smell_paths,
    prune_smell_rows,
)
from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.ratchet.carry import follow_moves
from agent_practice_sprawl.ratchet.commits import snapshot_commit
from agent_practice_sprawl.ratchet.moves import moves_since_baseline
from agent_practice_sprawl.readers.gitcalls import Deadline, run_git

if TYPE_CHECKING:
    import argparse
    from collections.abc import Collection, Mapping
    from pathlib import Path

    from agent_practice_sprawl.ratchet.moves import Moves
    from agent_practice_sprawl.records import Measurement
    from agent_practice_sprawl.target import Target


def _verified_moves(
    target: Target, cfg: Config, loaded: Baseline, snapshot: str, deadline: Deadline
) -> Moves:
    """The renames since the baseline's commit; refused when any is uncertain."""
    app, origin = target.app_root, loaded.identity_origin
    moves = moves_since_baseline(
        app,
        cfg,
        identity_origin=origin,
        deadline=deadline,
        state_root=target.state_root,
    )
    unsure = moves.notes or moves.skipped or moves.commit == "HEAD"
    if unsure or origin not in {None, moves.commit} or run_git(
        app, "merge-base", "--is-ancestor", moves.commit, snapshot, deadline=deadline
    ) is None:  # fmt: skip
        raise CliError("cannot verify baseline identity history for prune-accepted")
    return moves


def _require_same_rows(
    cfg: Config,
    loaded: Baseline,
    m: Measurement,
    stale: Mapping[str, set[str]],
    moves: Moves,
) -> None:
    """Refuse when a pending rename or a changed smell setting explains a stale row."""
    moved = follow_moves(loaded, m, moves.renames)
    if any(
        moved.sections.get(section) != loaded.sections.get(section) for section in stale
    ):
        raise CliError(
            "prune-accepted requires selected sections without pending identity moves"
        )
    for section, ids in stale.items():
        smell = section.removeprefix("smell-")
        if ids and moves.before.smells.get(smell) != cfg.smells.get(smell):
            raise CliError(
                f"smell settings changed since baseline identity origin: {section}"
            )


def _require_same_paths(
    app: Path, paths: Collection[str], since: str, snapshot: str, deadline: Deadline
) -> None:
    """Refuse when a file of a stale row was added, deleted or changed its type."""
    changed = run_git(
        app,
        "diff",
        "--no-renames",
        "--diff-filter=ADT",
        "--name-only",
        "-z",
        since,
        snapshot,
        "--",
        *sorted(paths),
        deadline=deadline,
    )
    if changed != b"":
        raise CliError("cannot verify stable baseline paths for prune-accepted")


def _prune_input(path: Path) -> tuple[bytes, str]:
    if not stat.S_ISREG(path.lstat().st_mode):
        raise CliError(f"prune-accepted requires a regular file: {path}")
    content = path.read_bytes()
    try:
        return content, content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CliError(f"prune-accepted requires UTF-8: {path}") from error


def prune_accepted_command(args: argparse.Namespace) -> int:
    target = target_of(args)
    app, state = target.app_root, target.state_root
    path, config_path = state / BASELINE_PATH, state / CONFIG
    if path.parent.is_symlink():
        raise CliError("prune-accepted requires a regular state directory")
    original, text = _prune_input(path)
    config_bytes, config_text = _prune_input(config_path)
    cfg = parse_config(config_text)
    loaded = parse_baseline(text)
    snapshot = snapshot_commit(app)
    if snapshot is None:
        raise CliError("prune-accepted requires a clean app checkout")
    m = measure_target(target, cfg, baseline=loaded)
    stale = prune_smell_rows(loaded, m, set(args.section))
    candidate, removed = prune_rows(text, stale)
    if removed:
        deadline = Deadline()
        moves = _verified_moves(target, cfg, loaded, snapshot, deadline)
        _require_same_rows(cfg, loaded, m, stale, moves)
        paths = prune_smell_paths(app, cfg, m, stale)
        _require_same_paths(app, paths, moves.commit, snapshot, deadline)

    def validate() -> None:
        if (
            snapshot_commit(app) != snapshot
            or not stat.S_ISREG(config_path.lstat().st_mode)
            or config_path.read_bytes() != config_bytes
        ):
            raise CliError("app checkout or config changed during prune-accepted")
        if path.parent.is_symlink() or not stat.S_ISREG(path.lstat().st_mode):
            raise CliError("baseline path changed during prune-accepted")

    if removed and not args.dry_run:
        write_baseline_bytes(
            path, candidate.encode("utf-8"), expected=original, validate=validate
        )
    else:
        validate()
        if path.read_bytes() != original:
            raise CliError("baseline changed during prune-accepted")
    sys.stdout.writelines(f"{row}\n" for row in removed)
    return EXIT_OK
