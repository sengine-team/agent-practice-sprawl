"""Write a baseline and the commit its identities come from."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from agent_practice_sprawl.baseline import Baseline, baseline_text, save_baseline
from agent_practice_sprawl.ratchet.commits import baseline_commit, snapshot_commit
from agent_practice_sprawl.ratchet.update import improve

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Target
    from agent_practice_sprawl.records import Measurement


def save_partial(
    state_root: Path, baseline: Baseline, *, app_root: Path | None = None
) -> None:
    """Keep the snapshot of identities this write did not revisit."""
    is_sidecar = app_root is not None and app_root.resolve() != state_root.resolve()
    origin = baseline.identity_origin or (
        snapshot_commit(app_root) if is_sidecar and app_root else baseline_commit(state_root)
    )  # fmt: skip
    save_baseline(state_root, replace(baseline, identity_origin=origin))


def save_improved(
    target: Target,
    loaded: Baseline,
    prepared: Baseline,
    m: Measurement,
    *,
    normalized: bool,
) -> None:
    """Improve the prepared baseline and save it when it differs from ``loaded``."""
    app_root, state_root = target.app_root, target.state_root
    new = improve(prepared, m)
    if baseline_text(new) == baseline_text(loaded):
        return
    is_sidecar = app_root.resolve() != state_root.resolve()
    if normalized:
        origin = (
            snapshot_commit(app_root)
            if is_sidecar or loaded.identity_origin or baseline_commit(state_root)
            else None
        )
        save_baseline(state_root, replace(new, identity_origin=origin))
    else:
        save_partial(state_root, new, app_root=app_root)
