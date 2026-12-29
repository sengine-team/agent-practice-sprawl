"""Expiry window and near-ceiling warnings for ``check`` and ``radar``."""

from __future__ import annotations

import datetime
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Protocol

from agent_practice_sprawl.baseline import load_baseline
from agent_practice_sprawl.config import CHARTERLESS_MODULES, load_config
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.guardrails.expiry import EXCEPTION_SECTION, GuardrailError
from agent_practice_sprawl.guardrails.hard_limits import module_limit
from agent_practice_sprawl.readers import gitcalls
from agent_practice_sprawl.target import resolve_target

if TYPE_CHECKING:
    import argparse
    from collections.abc import Mapping, Sequence

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.records import Measurement

_WITHIN: Final = re.compile(r"(?i)^(?:off|(?P<days>\d+)d?)$")
DEFAULT_RADAR_DAYS: Final = 14


class Subparsers(Protocol):
    def add_parser(self, name: str, *, help: str = "") -> argparse.ArgumentParser: ...


class RadarError(GuardrailError):
    """Bad ``--expiring-within`` value."""


def _within_error(raw: str) -> RadarError:
    shown = raw if len(raw) <= 80 else f"{raw[:77]}..."
    return RadarError(
        f"--expiring-within must look like 14d (or 14), or off, got {shown!r}"
    )


@dataclass(frozen=True)
class RadarHit:
    kind: str
    identity: str
    detail: str
    expires: str | None = None
    days_left: int | None = None
    lines: int | None = None
    ceiling: int | None = None
    ratio_pct: float | None = None


def parse_within(raw: str) -> int | None:
    match = _WITHIN.fullmatch(raw.strip())
    if match is None:
        raise _within_error(raw)
    days = match.group("days")
    try:
        count = 0 if days is None else int(days)
    except ValueError as error:
        raise _within_error(raw) from error
    return None if count == 0 else count


def choose_window(flag: str | None, cfg: Config, fallback: int | None) -> int | None:
    if flag is not None:
        return parse_within(flag)
    configured = cfg.guardrails.expiring_within_days
    if configured is None:
        return fallback
    return None if configured == 0 else configured


def _dated(
    kind: str,
    identity: str,
    expires: datetime.date | None,
    today: datetime.date,
    window: int,
) -> RadarHit | None:
    if expires is None or expires < today or (expires - today).days > window:
        return None
    left = (expires - today).days
    detail = f"expires {expires.isoformat()} ({left} days left); within {window} days"
    return RadarHit(kind, identity, detail, expires.isoformat(), left)


def expiring_hits(
    cfg: Config, baseline: Baseline, today: datetime.date, window: int | None
) -> tuple[RadarHit, ...]:
    if window is None:
        return ()
    hits = [
        hit
        for item in cfg.exceptions
        if (hit := _dated("exception-expiring", item.edge, item.expires, today, window))
    ]
    for section, rows in sorted(baseline.sections.items()):
        if section == EXCEPTION_SECTION:
            continue
        for ident, entry in sorted(rows.items()):
            when = datetime.date.fromisoformat(entry.expires) if entry.expires else None
            if entry.accepted is None:
                continue
            if hit := _dated(
                "accepted-expiring", f"{section}/{ident}", when, today, window
            ):
                hits.append(hit)
    return tuple(hits)


def near_ceiling_hits(
    cfg: Config,
    source_lines: Mapping[str, int],
    source_exts: Mapping[str, Sequence[str]],
) -> tuple[RadarHit, ...]:
    known = {module.name for module in cfg.modules}
    found: list[RadarHit] = []
    for name, count in sorted(source_lines.items()):
        if name in CHARTERLESS_MODULES or name not in known or count <= 0:
            continue
        ceiling, lang = module_limit(cfg.hard_limits, source_exts.get(name, ()))
        if ceiling <= 0 or count * 10 <= ceiling * 9:
            continue
        pct = count * 100 / ceiling
        shown_pct = str(pct).removesuffix(".0")
        note = f" ({lang})" if lang is not None else ""
        detail = (
            f"{count} source lines are {shown_pct}% of hard_max_module_lines "
            f"{ceiling}{note}; above 90% of the hard ceiling"
        )
        found.append(
            RadarHit(
                "near-ceiling",
                name,
                detail,
                lines=count,
                ceiling=ceiling,
                ratio_pct=pct,
            )
        )
    return tuple(found)


def radar_findings(
    cfg: Config,
    baseline: Baseline,
    today: datetime.date,
    window_days: int | None,
    measurement: Measurement | None,
) -> list[Finding]:
    """The dates and ceilings that come near; nothing without a window."""
    hits = list(expiring_hits(cfg, baseline, today, window_days))
    if window_days is not None and measurement is not None:
        hits.extend(
            near_ceiling_hits(
                cfg, measurement.module_source_lines, measurement.module_source_exts
            )
        )
    return [Finding(hit.kind, hit.identity, hit.detail, "warn") for hit in hits]


def scan_repo(
    root: Path, flag: str | None, *, sidecar: Path | None = None
) -> gitcalls.RadarRow:
    shown = str(root)
    try:
        if not root.is_dir():
            raise RadarError(f"not a directory: {root}")
        target = resolve_target(root, sidecar)
        cfg = load_config(target.state_root)
        window = choose_window(flag, cfg, DEFAULT_RADAR_DAYS)
        counted, exts = gitcalls.module_source_census(target.app_root, cfg)
        today = datetime.date.today()
        soon = expiring_hits(cfg, load_baseline(target.state_root), today, window)
        near = near_ceiling_hits(cfg, counted, exts)
    except Exception as error:
        return shown, None, (), (), " ".join(str(error).split())
    return shown, window, soon, near, None


def cli_main(args: argparse.Namespace) -> int:
    flag: str | None = args.expiring_within
    if flag is not None:
        _ = parse_within(flag)
    roots: list[Path] = list(args.repos) or [args.root or Path.cwd()]
    sidecar: Path | None = getattr(args, "sidecar", None)
    rows = [scan_repo(path, flag, sidecar=sidecar) for path in roots]
    sys.stdout.write(gitcalls.format_radar(rows, args.format))
    return 1 if any(row[4] is not None for row in rows) else 0


def register_cli(sub: Subparsers, check: argparse.ArgumentParser) -> None:
    parser = sub.add_parser("radar", help="expiring dates and near-ceiling modules")
    gitcalls.register_radar_parser(parser, check, cli_main)
