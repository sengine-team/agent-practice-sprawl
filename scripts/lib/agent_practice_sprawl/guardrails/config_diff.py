"""Compare a repo's current ``agent-practice-sprawl.toml`` against ``HEAD`` for weakenings."""

from __future__ import annotations

import datetime
import tomllib
from itertools import takewhile
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import declares_public_import, residual_pair_id
from agent_practice_sprawl.guardrails.splits import (
    GLOB_META,
    ModuleSplit,
    RepoFiles,
    Weakening,
    analyze_module_changes,
    glob_covered_by,
)
from agent_practice_sprawl.jsonshape import is_list, is_object

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agent_practice_sprawl.config import Config, Module

EXCEPTION_SECTION: Final = "exceptions"
DEFAULT_FAIL_SECTIONS: Final = frozenset(
    {
        "functions", "clones", "edges", EXCEPTION_SECTION,
        "arch-dead-shim", "arch-api-break", "arch-dead-code",
        "boundary", "module-capability",
        "module-budget", "redesign-due", "accepted-cap",
    }
)  # fmt: skip
SMELL_RANK: Final[dict[str, int]] = {"off": 0, "warn": 1, "fail": 2}
SIGNOFF_KEY: Final = "ceiling_signoff"
ISO_DATE_LEN: Final = len("YYYY-MM-DD")


def _parse_iso(value: object) -> datetime.date | None:
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str) and len(value) == ISO_DATE_LEN:
        try:
            return datetime.date.fromisoformat(value)
        except ValueError:
            return None
    return None


def read_signoffs(text: str) -> dict[str, datetime.date | None]:
    """Map module name -> signoff expires (None means no expiry) from raw TOML text."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}
    raw = data.get("module")
    if not is_list(raw):
        return {}
    found: dict[str, datetime.date | None] = {}
    for item in raw:
        if not is_object(item):
            continue
        name, signoff = item.get("name"), item.get(SIGNOFF_KEY)
        if isinstance(name, str) and is_object(signoff):
            found[name] = _parse_iso(signoff.get("expires"))
    return found


def _opt_int_raised(head: int | None, cur: int | None) -> bool:
    return head is not None and (cur is None or cur > head)


def _compare_numeric_limits(head: Config, cur: Config, out: list[Weakening]) -> None:
    groups = (
        (
            "growth",
            head,
            cur,
            (
                "cyclomatic_limit",
                "dup_min_lines",
                "warn_lines",
                "test_warn_lines",
                "module_warn_lines",
            ),
        ),
        (
            "guardrails",
            head.guardrails,
            cur.guardrails,
            (
                "max_exceptions",
                "max_accepted",
                "max_batch_accept",
                "default_expiry_days",
                "max_expiry_days",
            ),
        ),
        (
            "hard_limits",
            head.hard_limits,
            cur.hard_limits,
            (
                "hard_max_cyclomatic",
                "hard_max_function_lines",
                "hard_max_module_lines",
                "hard_max_exceptions",
            ),
        ),
    )
    for prefix, h_obj, c_obj, names in groups:
        for name in names:
            before, after = int(getattr(h_obj, name)), int(getattr(c_obj, name))
            if after > before:
                out.append(Weakening(f"{prefix}.{name}", str(before), str(after)))
    if cur.plan_new_modules > head.plan_new_modules:
        out.append(
            Weakening(
                "plans.new_modules",
                str(head.plan_new_modules),
                str(cur.plan_new_modules),
            )
        )
    if _opt_int_raised(head.module_decision_limit, cur.module_decision_limit):
        after = cur.module_decision_limit
        out.append(
            Weakening(
                "growth.module_decision_limit",
                str(head.module_decision_limit),
                "unset" if after is None else str(after),
            )
        )
    if cur.reconcile_tolerance > head.reconcile_tolerance:
        out.append(
            Weakening(
                "plans.reconcile_tolerance",
                str(head.reconcile_tolerance),
                str(cur.reconcile_tolerance),
            )
        )
    _compare_hard_limit_languages(head, cur, out)


def _compare_hard_limit_languages(
    head: Config, cur: Config, out: list[Weakening]
) -> None:
    fields = ("hard_max_cyclomatic", "hard_max_function_lines", "hard_max_module_lines")
    langs = sorted(head.hard_limits.languages.keys() | cur.hard_limits.languages.keys())
    for lang in langs:
        h_ov = head.hard_limits.languages.get(lang)
        c_ov = cur.hard_limits.languages.get(lang)
        for field_name in fields:
            h_val = None if h_ov is None else getattr(h_ov, field_name)
            c_val = None if c_ov is None else getattr(c_ov, field_name)
            before = (
                int(getattr(head.hard_limits, field_name))
                if h_val is None
                else int(h_val)
            )
            after = (
                int(getattr(cur.hard_limits, field_name))
                if c_val is None
                else int(c_val)
            )
            if after > before:
                out.append(
                    Weakening(
                        f"hard_limits.languages.{lang}.{field_name}",
                        str(before),
                        str(after),
                    )
                )


def _compare_lists(head: Config, cur: Config, out: list[Weakening]) -> None:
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


def _compare_sections_and_smells(
    head: Config, cur: Config, out: list[Weakening]
) -> None:
    for section in sorted(head.section_severity.keys() | cur.section_severity.keys()):
        default = "fail" if section in DEFAULT_FAIL_SECTIONS else "warn"
        before = head.section_severity.get(section, default)
        after = cur.section_severity.get(section, default)
        if before == "fail" and after != "fail":
            out.append(Weakening(f"sections.{section}.severity", before, after))
    for smell_id in sorted(head.smells.keys() | cur.smells.keys()):
        before_ov, after_ov = head.smells.get(smell_id), cur.smells.get(smell_id)
        before_sev = (
            "warn"
            if before_ov is None or before_ov.severity is None
            else before_ov.severity
        )
        after_sev = (
            "warn"
            if after_ov is None or after_ov.severity is None
            else after_ov.severity
        )
        if SMELL_RANK[after_sev] < SMELL_RANK[before_sev]:
            out.append(Weakening(f"smells.{smell_id}.severity", before_sev, after_sev))
        before_th = None if before_ov is None else before_ov.threshold
        after_th = None if after_ov is None else after_ov.threshold
        if _opt_int_raised(before_th, after_th):
            out.append(
                Weakening(
                    f"smells.{smell_id}.threshold",
                    str(before_th),
                    "unset" if after_th is None else str(after_th),
                )
            )


def _compare_hygiene_and_licenses(
    head: Config, cur: Config, out: list[Weakening]
) -> None:
    if head.hygiene.pytest_timeout and not cur.hygiene.pytest_timeout:
        out.append(Weakening("hygiene.pytest_timeout", "true", "false"))
    h_max, c_max = head.hygiene.max_files_per_dir, cur.hygiene.max_files_per_dir
    if h_max > 0 and (c_max == 0 or c_max > h_max):
        out.append(Weakening("hygiene.max_files_per_dir", str(h_max), str(c_max)))
    for key, before, after in (
        (
            "hygiene.max_unpushed_commits",
            head.hygiene.max_unpushed_commits,
            cur.hygiene.max_unpushed_commits,
        ),
        (
            "hygiene.max_root_source_files",
            head.hygiene.max_root_source_files,
            cur.hygiene.max_root_source_files,
        ),
    ):
        if _opt_int_raised(before, after):
            out.append(
                Weakening(key, str(before), "unset" if after is None else str(after))
            )
    if head.reuse.licenses is None:
        return
    if cur.reuse.licenses is None:
        out.append(Weakening("licenses", "enabled", "removed"))
        return
    if head.reuse.licenses.bundles and not cur.reuse.licenses.bundles:
        out.append(Weakening("licenses.bundles", "true", "false"))
    out.extend(
        Weakening(f"licenses.overrides.{ident}", "none", "added")
        for ident in sorted(
            cur.reuse.licenses.overrides.keys() - head.reuse.licenses.overrides.keys()
        )
    )


def _compare_signoffs(
    head_signoffs: Mapping[str, datetime.date | None],
    cur_signoffs: Mapping[str, datetime.date | None],
    out: list[Weakening],
) -> None:
    for name, after_exp in sorted(cur_signoffs.items()):
        if name not in head_signoffs:
            out.append(Weakening(f"module.{name}.{SIGNOFF_KEY}", "none", "added"))
            continue
        before_exp = head_signoffs[name]
        if before_exp is not None and (after_exp is None or after_exp > before_exp):
            out.append(
                Weakening(
                    f"module.{name}.{SIGNOFF_KEY}.expires",
                    before_exp.isoformat(),
                    "none" if after_exp is None else after_exp.isoformat(),
                )
            )


def _compare_exceptions_and_rules(
    head: Config, cur: Config, out: list[Weakening]
) -> None:
    head_ex = {e.edge: e for e in head.exceptions}
    for exc in cur.exceptions:
        old = head_ex.get(exc.edge)
        if old is None:
            out.append(Weakening(f"exception.{exc.edge}", "none", "added"))
        elif old.expires is not None and (
            exc.expires is None or exc.expires > old.expires
        ):
            out.append(
                Weakening(
                    f"exception.{exc.edge}.expires",
                    old.expires.isoformat(),
                    "none" if exc.expires is None else exc.expires.isoformat(),
                )
            )
    cur_rej = {r.name: r for r in cur.rejected}
    for rej in head.rejected:
        after_rej = cur_rej.get(rej.name)
        if after_rej is None:
            out.append(Weakening(f"rejected.{rej.name}", "present", "removed"))
        elif removed := sorted(set(rej.paths) - set(after_rej.paths)):
            out.append(
                Weakening(f"rejected.{rej.name}.paths", ", ".join(removed), "removed")
            )
    cur_bounds = {b.name for b in cur.boundaries}
    out.extend(
        Weakening(f"boundary.{bound.name}", "present", "removed")
        for bound in head.boundaries
        if bound.name not in cur_bounds
    )


def _uncovered(new: Sequence[str], old: Sequence[str]) -> list[str]:
    known = set(old)
    return sorted(
        glob
        for glob in new
        if glob not in known and not any(glob_covered_by(glob, prior) for prior in old)
    )


def _earlier_paths(cfg: Config) -> dict[str, tuple[str, ...]]:
    """Collect the patterns that can claim a path before each module does."""
    prior: list[str] = []
    paths: dict[str, tuple[str, ...]] = {}
    for module in cfg.modules:
        paths[module.name] = tuple(prior)
        prior.extend(module.paths)
    return paths


def _literal_prefix(glob: str) -> tuple[str, ...]:
    return tuple(
        takewhile(
            lambda part: not set(part).intersection(GLOB_META),
            PurePosixPath(glob).parts,
        )
    )


def _may_overlap(left: str, right: str) -> bool:
    first, second = _literal_prefix(left), _literal_prefix(right)
    shared = min(len(first), len(second))
    return first[:shared] == second[:shared]


def _lost_shadows(
    head: Config, cur: Config, modules: Mapping[str, Module]
) -> dict[str, list[str]]:
    before, after = _earlier_paths(head), _earlier_paths(cur)
    return {
        name: [
            glob
            for glob in _uncovered(before.get(name, ()), after[name])
            if any(_may_overlap(glob, own) for own in mod.paths)
        ]
        for name, mod in modules.items()
        if before.get(name, ()) != after[name]
    }


def _permission_change(
    head: Config,
    before: tuple[Module | None, Module | None],
    after: tuple[Module, Module],
    unshadowed: Mapping[str, list[str]],
) -> tuple[str, str] | None:
    old_src, old_dst = before
    importer, target = after
    public = target.public or ()
    if (
        old_src is None
        or old_dst is None
        or not declares_public_import(head, old_src, old_dst)
    ):
        return (
            "ratcheted",
            f"exempt into {list(public)!r} from {list(importer.paths)!r} under {list(target.paths)!r}",
        )
    added = {
        "public globs": _uncovered(public, old_dst.public or ()),
        "importer paths": _uncovered(importer.paths, old_src.paths),
        "target paths": [
            path
            for path in _uncovered(target.paths, old_dst.paths)
            if any(_may_overlap(path, glob) for glob in public)
        ],
        "unshadowed importer globs": unshadowed.get(importer.name, []),
        "unshadowed target globs": [
            path
            for path in unshadowed.get(target.name, [])
            if any(_may_overlap(path, glob) for glob in public)
        ],
    }
    if details := ", ".join(
        f"{kind} {paths!r}" for kind, paths in added.items() if paths
    ):
        return "previous exemption scope", details
    return None


def _compare_import_permissions(
    head: Config, cur: Config, out: list[Weakening]
) -> None:
    """Require a pair-scoped grant when a config edit can exempt more imports."""
    if head.modules == cur.modules and head.layers == cur.layers:
        return
    previous = {m.name: m for m in head.modules}
    current = {m.name: m for m in cur.modules}
    unshadowed = _lost_shadows(head, cur, current)
    for importer in cur.modules:
        for name in sorted(set(importer.may_import or ())):
            target = current[name]
            if not declares_public_import(cur, importer, target):
                continue
            identity = f"charter-import:{residual_pair_id(importer.name, target.name)}"
            before = previous.get(importer.name), previous.get(name)
            if change := _permission_change(
                head, before, (importer, target), unshadowed
            ):
                out.append(Weakening(identity, *change))


def _compare_contracts_and_adr_trace(
    head: Config, cur: Config, out: list[Weakening]
) -> None:
    """Removing a contracts entry or moving ``since`` later hides drift a check saw."""
    h_con, c_con = head.contracts, cur.contracts
    for key, before, after in (
        ("contracts.ts_packages", h_con.ts_packages, c_con.ts_packages),
        (
            "contracts.cpp_libraries",
            [lib.name for lib in h_con.cpp_libraries],
            [lib.name for lib in c_con.cpp_libraries],
        ),
        ("contracts.rust_required", h_con.rust_required, c_con.rust_required),
    ):
        if removed := sorted(set(before) - set(after)):
            out.append(Weakening(key, ", ".join(removed), "removed"))
    h_since, c_since = head.adr_trace.since, cur.adr_trace.since
    if h_since is not None and c_since is not None and c_since > h_since:
        out.append(
            Weakening("adr_trace.since", h_since.isoformat(), c_since.isoformat())
        )


def _compare_generators_and_schemas(
    head: Config, cur: Config, out: list[Weakening]
) -> None:
    """Dropped or narrowed generators, a doubled timeout, or new schema sources hide drift."""
    h_con, c_con = head.contracts, cur.contracts
    current = {gen.name: gen for gen in c_con.generated}
    for gen in h_con.generated:
        if (now := current.get(gen.name)) is None:
            out.append(Weakening("contracts.generated", gen.name, "removed"))
        elif narrowed := _uncovered(gen.outputs, now.outputs):
            key = f"contracts.generated.{gen.name}.outputs"
            out.append(Weakening(key, ", ".join(narrowed), "narrowed"))
    if c_con.generated_timeout > 2 * h_con.generated_timeout:
        out.append(
            Weakening(
                "contracts.generated_timeout",
                str(h_con.generated_timeout),
                str(c_con.generated_timeout),
            )
        )
    previous = {src.shape: src for src in h_con.schema_sources}
    for src in c_con.schema_sources:
        old = previous.get(src.shape)
        if old != src:
            before = "none" if old is None else old.source
            out.append(
                Weakening(f"contracts.schema_sources.{src.shape}", before, src.source)
            )


def _compare_modshape(head: Config, cur: Config, out: list[Weakening]) -> None:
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


def config_weakenings(
    head: Config,
    cur: Config,
    head_text: str,
    cur_text: str,
    files: RepoFiles | None = None,
) -> tuple[list[Weakening], bool, tuple[ModuleSplit, ...], tuple[ModuleSplit, ...]]:
    """Return config weakenings, mode downgrade flag, and verified/blocked splits."""
    out: list[Weakening] = []
    mode_downgraded = False
    if head.mode == "enforce" and cur.mode == "observe":
        out.append(Weakening("growth.mode", '"enforce"', '"observe"'))
        mode_downgraded = True
    _compare_numeric_limits(head, cur, out)
    _compare_lists(head, cur, out)
    _compare_sections_and_smells(head, cur, out)
    _compare_hygiene_and_licenses(head, cur, out)
    verified, blocked = analyze_module_changes(head, cur, files, out)
    _compare_import_permissions(head, cur, out)
    _compare_signoffs(read_signoffs(head_text), read_signoffs(cur_text), out)
    _compare_exceptions_and_rules(head, cur, out)
    _compare_contracts_and_adr_trace(head, cur, out)
    _compare_generators_and_schemas(head, cur, out)
    _compare_modshape(head, cur, out)
    return out, mode_downgraded, verified, blocked
