"""Reconciles a plan's planned budgets with what landed between two commits."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from agent_practice_sprawl.planfit.commits import (
    ReconcileError,
    config_at,
    files_at,
    resolve,
)
from agent_practice_sprawl.planfit.measure import changed_lines, net_lines, new_modules
from agent_practice_sprawl.planfit.rows import (
    Measured,
    Result,
    Row,
    compare,
    plan_modules,
    result,
)
from agent_practice_sprawl.plans import git_files, measured_lines

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True)
class Report:
    plan: str
    base: str
    head: str
    rows: tuple[Row, ...]
    result: Result


def reconcile(root: Path, plan: str, base: str, head: str = "HEAD") -> Report:
    """Measure ``plan`` against what landed between ``base`` and ``head``.

    Module caps are measured in the working tree, so ``head`` must be the
    checked-out commit; like ``check``, they count uncommitted files too. Raises ReconcileError when it is not, or when the
    plan, a revision, the toml or git cannot be read.
    """
    try:
        text = (root / plan).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ReconcileError(f"{plan}: {exc}") from exc
    base_sha, head_sha = resolve(root, base), resolve(root, head)
    if head_sha != resolve(root, "HEAD"):
        raise ReconcileError(f"--head {head} is not the checked-out commit")
    base_cfg, head_cfg = config_at(root, base_sha), config_at(root, head_sha)
    names = plan_modules(text)
    total, per = net_lines(head_cfg, changed_lines(root, base_sha, head_sha), names)
    known = frozenset(m.name for m in head_cfg.modules)
    listed = git_files(root)
    if listed is None:
        raise ReconcileError("git cannot list the working tree")
    measured = Measured(
        new_modules(
            base_cfg, head_cfg, files_at(root, base_sha), files_at(root, head_sha)
        ),
        total if names else None,
        per,
        measured_lines(root, head_cfg, known, listed),
    )
    rows = compare(text, measured, head_cfg.reconcile_tolerance, known)
    return Report(plan, base_sha, head_sha, tuple(rows), result(rows))


__all__ = ["Measured", "ReconcileError", "Report", "Row", "compare", "reconcile"]
