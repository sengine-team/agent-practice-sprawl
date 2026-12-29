"""The commands that write the baseline: ``update``, ``accept`` and ``perf``."""

from __future__ import annotations

import datetime
import sys
from typing import TYPE_CHECKING

from agent_practice_sprawl.baseline import load_baseline
from agent_practice_sprawl.checks.exceptions import EXCEPTION_SECTION
from agent_practice_sprawl.commands.common import (
    EXIT_OK,
    CliError,
    approval_grants,
    checked_config,
    measure_target,
    target_of,
)
from agent_practice_sprawl.guardrails import AcceptCheck, GuardrailError, prepare_accept
from agent_practice_sprawl.perf import PERF_SECTION, perf_measurement, run_perf
from agent_practice_sprawl.ratchet.preparation import prepared_baseline
from agent_practice_sprawl.ratchet.saving import (
    save_improved,
    save_partial,
)
from agent_practice_sprawl.ratchet.update import (
    Acceptance,
    accept,
)

if TYPE_CHECKING:
    import argparse


def update_command(args: argparse.Namespace) -> int:
    target = target_of(args)
    state = target.state_root
    cfg, loaded = checked_config(state), load_baseline(state)
    m = measure_target(target, cfg, baseline=loaded)
    prepared, seeded, normalized = prepared_baseline(target, loaded, m, cfg)
    save_improved(target, loaded, prepared, m, normalized=normalized)
    sys.stdout.writelines(f"{f.kind} {f.identity}: {f.detail}\n" for f in seeded)
    sys.stdout.write("baseline tightened\n")
    return EXIT_OK


def accept_command(args: argparse.Namespace) -> int:
    target = target_of(args)
    app, state = target.app_root, target.state_root
    grants = approval_grants(app, state)
    cfg, loaded = checked_config(state), load_baseline(state)
    section: str = args.section
    identities: list[str] = args.identities
    if section == "module-budget":
        raise CliError(
            "module-budget comes from [[module]].budget_lines in agent-practice-sprawl.toml; "
            "simplify the change or review and raise that module's configured budget with the "
            "accountable overseer. Rerun agent-practice-sprawl check --no-update. See the "
            "Sprawl checkout's docs/configuration.md#module-budgets-and-ceilings"
        )
    if section == "module-weight":
        raise CliError(
            "module-weight cannot be accepted; split the module or reduce its "
            "decisions/lines, and rerun agent-practice-sprawl check --no-update"
        )
    if section == "hard-limit":
        raise GuardrailError("hard-limit findings are un-overridable ceilings and cannot be accepted")  # fmt: skip
    if not identities and section != EXCEPTION_SECTION:
        raise CliError(f"accept {section} needs an identity")
    m = (
        perf_measurement(app, cfg, identities)
        if section == PERF_SECTION
        else measure_target(target, cfg, full=True, baseline=loaded)
    )
    today = datetime.date.today()
    req = AcceptCheck(
        section, identities, (), args.allow_batch, args.expires, today,
        root=app, state_root=state,
    )  # fmt: skip
    expires = prepare_accept(cfg, loaded, m, req, grants)
    why = Acceptance(args.reason, today, expires)
    new = accept(loaded, m, section, identities or None, why)
    save_partial(state, new, app_root=app)
    before = loaded.sections.get(section, {})
    for ident, entry in sorted(new.sections[section].items()):
        if before.get(ident) != entry:
            exp = f"expires {entry.expires}, " if entry.expires else ""
            sys.stdout.write(f"accepted {section} {ident}: value {entry.value}, {entry.accepted}, {exp}reason: {entry.reason}\n")  # fmt: skip
    return EXIT_OK


def perf_command(args: argparse.Namespace) -> int:
    target = target_of(args)
    app, state = target.app_root, target.state_root
    return run_perf(
        target,
        checked_config(state),
        args.name,
        update=not args.no_update,
        save=lambda b: save_partial(state, b, app_root=app),
    )
