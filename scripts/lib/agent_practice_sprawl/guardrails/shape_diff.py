"""Weakenings of the measured paths, exempt lists and module-shape limits."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.guardrails.charter_diff import Weakening

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.config import Config


def compare_lists(head: Config, cur: Config, out: list[Weakening]) -> None:
    add_checks: tuple[tuple[str, Sequence[str], Sequence[str]], ...] = (
        ("growth.generated", head.generated, cur.generated),
        ("growth.vendor", head.vendor, cur.vendor),
        ("growth.tests", head.tests, cur.tests),
        ("growth.untested", head.untested, cur.untested),
        (
            "hygiene.root_source_allow",
            head.hygiene.root_source_allow,
            cur.hygiene.root_source_allow,
        ),
        ("architecture.seams", head.architecture.seams, cur.architecture.seams),
        (
            "architecture.literal_allowlist",
            head.architecture.literal_allowlist,
            cur.architecture.literal_allowlist,
        ),
        ("graph.loose", head.loose_python, cur.loose_python),
        ("reuse.utilities", head.reuse.utilities, cur.reuse.utilities),
        ("reuse.frameworks", head.reuse.frameworks, cur.reuse.frameworks),
    )
    for key, before, after in add_checks:
        if added := sorted(set(after) - set(before)):
            out.append(Weakening(key, "none", f"added {', '.join(added)}"))
    rem_checks: tuple[tuple[str, Sequence[str], Sequence[str]], ...] = (
        ("growth.source", head.source, cur.source),
        ("plans.globs", head.plan_globs, cur.plan_globs),
        (
            "hygiene.require_files",
            head.hygiene.require_files,
            cur.hygiene.require_files,
        ),
        (
            "architecture.public_packages",
            head.architecture.public_packages,
            cur.architecture.public_packages,
        ),
    )
    for key, before, after in rem_checks:
        if removed := sorted(set(before) - set(after)):
            out.append(Weakening(key, ", ".join(removed), "removed"))


def compare_modshape(head: Config, cur: Config, out: list[Weakening]) -> None:
    """Raised fan limits, ``entry = true`` or looser shape thresholds hide findings."""
    h_ms, c_ms = head.modshape, cur.modshape
    for name, higher_is_looser in (
        ("max_fan_in", True),
        ("max_fan_out", True),
        ("min_depth", False),
        ("max_forwarding", True),
        ("min_lines", False),
        ("min_cohesion", False),
    ):
        before, after = getattr(h_ms, name), getattr(c_ms, name)
        if (after > before) if higher_is_looser else (after < before):
            out.append(Weakening(f"modshape.{name}", str(before), str(after)))
    _compare_module_shape_keys(head, cur, out)


def _compare_module_shape_keys(head: Config, cur: Config, out: list[Weakening]) -> None:
    """A module's own fan limit compares by its effective value, default included."""
    h_ms, c_ms = head.modshape, cur.modshape
    previous = {m.name: m for m in head.modules}
    for mod in cur.modules:
        old = previous.get(mod.name)
        pfx = f"module.{mod.name}"
        for name in ("max_fan_in", "max_fan_out"):
            own_before = None if old is None else getattr(old, name)
            own_after = getattr(mod, name)
            before = getattr(h_ms, name) if own_before is None else own_before
            after = getattr(c_ms, name) if own_after is None else own_after
            explicit = own_after is not None or own_before is not None
            if explicit and after > before:
                out.append(Weakening(f"{pfx}.{name}", str(before), str(after)))
        if mod.entry and (old is None or not old.entry):
            out.append(Weakening(f"{pfx}.entry", "false", "true"))
