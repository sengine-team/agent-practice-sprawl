"""The ``prune-edges`` command: drop baseline import edges the code no longer has."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from agent_practice_sprawl.baseline import (
    BASELINE_PATH,
    Baseline,
    BaselineError,
    parse_baseline,
    prune_edge_rows,
    write_baseline_bytes,
)
from agent_practice_sprawl.checks.measurement import (
    PRUNE_SOURCES,
    measure,
)
from agent_practice_sprawl.commands.common import (
    EXIT_OK,
    CliError,
    checked_config,
    target_of,
)
from agent_practice_sprawl.commands.judge import judged_prunable_edges
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.ratchet.carry import follow_moves
from agent_practice_sprawl.ratchet.commits import snapshot_commit
from agent_practice_sprawl.ratchet.moved_consumers import (
    trace,
    with_consumers,
)
from agent_practice_sprawl.ratchet.moved_edges import edge_importers
from agent_practice_sprawl.ratchet.moves import moves_since_baseline
from agent_practice_sprawl.readers.gitcalls import Deadline
from agent_practice_sprawl.readers.graph import GRAPH_RULE

if TYPE_CHECKING:
    import argparse

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.ratchet.moves import Moves
    from agent_practice_sprawl.records import Measurement
    from agent_practice_sprawl.target import Target


def verified_moves(
    target: Target, cfg: Config, loaded: Baseline, deadline: Deadline
) -> Moves:
    """The renames since the baseline's commit; refused when any is uncertain."""
    origin = loaded.identity_origin
    moves = moves_since_baseline(
        target.app_root,
        cfg,
        identity_origin=origin,
        deadline=deadline,
        state_root=target.state_root,
    )
    unsure = moves.notes or moves.skipped or moves.commit == "HEAD"
    if unsure or origin not in {None, moves.commit}:
        why = " ".join(["cannot verify baseline identity history", *moves.notes])
        raise CliError(why)
    return moves


def _require_current_identities(
    target: Target, cfg: Config, loaded: Baseline, m: Measurement
) -> None:
    deadline = Deadline()
    moves = verified_moves(target, cfg, loaded, deadline)
    traced = trace(target.app_root, moves, cfg, edge_importers(m.extra), deadline)
    moved = follow_moves(loaded, m, moves.renames, traced=traced.edges)
    moved = with_consumers(moved, traced.consumers, moves.before)
    # Name-based carry-over still runs after committing the splice. Only
    # history-dependent changes would be lost by re-anchoring the baseline.
    without_history = follow_moves(loaded, m, {})
    if (
        deadline.ran_out
        or moved != without_history
        or moved.sections.get("edges") != loaded.sections.get("edges")
    ):
        raise CliError("edge prune requires a baseline without pending identity moves")


def prune_edges_command(args: argparse.Namespace) -> int:
    target = target_of(args)
    app, state = target.app_root, target.state_root
    path = state / BASELINE_PATH
    if path.is_symlink():
        raise CliError("edge prune requires a regular baseline file")
    original = path.read_bytes()
    try:
        text = original.decode("utf-8")
    except UnicodeDecodeError as error:
        raise BaselineError("baseline must be UTF-8") from error
    loaded = parse_baseline(text)
    held = loaded.sections.get("edges", {})
    if not held:
        prune_edge_rows(text, {})
        return EXIT_OK
    if loaded.graph_rule != GRAPH_RULE:
        raise CliError("edge prune requires a baseline with the current graph rule")
    snapshot = snapshot_commit(app)
    if snapshot is None:
        raise CliError("edge prune requires a clean app checkout")
    config_path = state / CONFIG
    config_bytes = config_path.read_bytes()
    cfg = checked_config(state)
    m = measure(app, cfg, baseline=loaded, registry=PRUNE_SOURCES, state_root=state)
    live = judged_prunable_edges(m, held)
    candidate, removed = prune_edge_rows(text, live)
    if removed:
        _require_current_identities(target, cfg, loaded, m)
        if snapshot_commit(app) != snapshot or config_path.read_bytes() != config_bytes:
            raise CliError("app checkout or config changed during edge prune")
        if args.dry_run:
            if path.read_bytes() != original:
                raise CliError("baseline changed during edge prune")
        else:
            write_baseline_bytes(path, candidate.encode("utf-8"), expected=original)
    sys.stdout.writelines(f"{row}\n" for row in removed)
    return EXIT_OK
