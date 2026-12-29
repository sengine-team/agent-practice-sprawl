"""What the commands share: exit codes, the target repo, its config, and approval grants."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.checks.measurement import (
    DEFAULT_BUDGET_S,
    measure,
)
from agent_practice_sprawl.config import Config, load_config, previous_config_message
from agent_practice_sprawl.guardrails import parse_approval_grants
from agent_practice_sprawl.names import APPROVAL_CONTEXT_ENV, APPROVAL_ROOT_ENV, CONFIG
from agent_practice_sprawl.root import SHIM
from agent_practice_sprawl.target import Target, resolve_target

if TYPE_CHECKING:
    import argparse

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.records import Measurement

EXIT_OK: Final = 0
EXIT_REGRESSION: Final = 1
EXIT_ERROR: Final = 2


class CliError(Exception):
    """A usage or setup problem; ``main`` prints it as one line and exits 2."""


def target_of(
    args: argparse.Namespace, *, allow_missing_sidecar: bool = False
) -> Target:
    return resolve_target(
        args.root, args.sidecar, allow_missing_sidecar=allow_missing_sidecar
    )


def checked_config(root: Path) -> Config:
    if (message := previous_config_message(root)) is not None:
        raise CliError(message)
    if not (root / CONFIG).is_file():
        raise CliError(f"no agent-practice-sprawl.toml in {root}; run {SHIM} init")
    return load_config(root)


def approval_context_for(root: Path, state_root: Path | None = None) -> str:
    """Return inherited grant text applicable to the target checkout."""
    context = os.environ.get(APPROVAL_CONTEXT_ENV, "")
    scope = os.environ.get(APPROVAL_ROOT_ENV)
    allowed = {root.resolve(), state_root.resolve()} if state_root else {root.resolve()}
    if context and scope is not None and (not scope or Path(scope).resolve() not in allowed):  # fmt: skip
        return ""
    return context


def approval_grants(root: Path, state_root: Path | None = None) -> dict[str, str]:
    from agent_practice_sprawl.guardrails.exact import validated

    lines = approval_context_for(root, state_root).splitlines()
    grants: list[str] = []
    for line in lines:
        if line.startswith("exact:"):
            if os.environ.get(APPROVAL_ROOT_ENV) and (
                key := validated(line, root, state_root or root)
            ):
                grants.append(key)
        else:
            grants.append(line)
    return parse_approval_grants("\n".join(grants))


def measure_target(
    target: Target,
    cfg: Config,
    *,
    full: bool = False,
    baseline: Baseline | None = None,
    budget_s: float = DEFAULT_BUDGET_S,
) -> Measurement:
    app, state = target.app_root, target.state_root
    return measure(
        app,
        cfg,
        full=full,
        baseline=baseline,
        budget_s=budget_s,
        state_root=state if state != app else None,
    )
