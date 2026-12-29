"""Detect weakening edits to Sprawl config or baseline relative to HEAD."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import DEFAULT_MAX_EXPIRY_DAYS, parse_config
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.guardrails.baseline_diff import (
    baseline_weakenings,
    text_at_head,
)
from agent_practice_sprawl.guardrails.charter_diff import Weakening
from agent_practice_sprawl.guardrails.config_diff import config_weakenings
from agent_practice_sprawl.guardrails.coverage import collect_repo_files
from agent_practice_sprawl.names import APPROVAL_CONTEXT_ENV, CONFIG
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config import Config, Mode
    from agent_practice_sprawl.guardrails.split_check import ModuleSplit

DIGEST_LEN: Final = 12
MAX_EXPIRY_KEY: Final = "guardrails.max_expiry_days"


@dataclass(frozen=True)
class WeakeningReport:
    """All detected weakenings against HEAD plus verified/blocked module splits."""

    items: tuple[Weakening, ...]
    digest: str
    mode_downgraded: bool
    verified_splits: tuple[ModuleSplit, ...] = ()
    blocked_splits: tuple[ModuleSplit, ...] = ()
    max_expiry_exceeded: bool = False


def weakening_digest(items: Sequence[Weakening]) -> str:
    """Return a deterministic short SHA-256 hex digest for ``items``."""
    canonical = sorted((w.identity, w.before, w.after) for w in items)
    payload = "\n".join(f"{i}\0{b}\0{a}" for i, b, a in canonical)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:DIGEST_LEN]


def detect_weakenings(
    root: Path,
    cur_cfg: Config,
    cur_baseline: Baseline,
    *,
    state_root: Path | None = None,
) -> WeakeningReport:
    """Compare current config and baseline against HEAD and report every weakening."""
    cfg_root = root if state_root is None else state_root
    items: list[Weakening] = []
    mode_downgraded = False
    verified_splits: tuple[ModuleSplit, ...] = ()
    blocked_splits: tuple[ModuleSplit, ...] = ()
    head_text = text_at_head(cfg_root, CONFIG)
    if head_text is not None:
        try:
            cur_text: str | None = (cfg_root / CONFIG).read_text(encoding="utf-8")
        except OSError:
            cur_text = None
        if cur_text is None:
            items.append(Weakening(CONFIG, "present", "deleted"))
            mode_downgraded = True
        else:
            try:
                head_cfg = parse_config(head_text)
            except ConfigError:
                head_cfg = None
            if head_cfg is not None:
                files = collect_repo_files(root, head_cfg, cur_cfg)
                found, mode_downgraded, verified_splits, blocked_splits = (
                    config_weakenings(head_cfg, cur_cfg, head_text, cur_text, files)
                )
                items.extend(found)
    baseline_weakenings(cfg_root, cur_baseline, items)
    cur_max = cur_cfg.guardrails.max_expiry_days
    over = cur_max > DEFAULT_MAX_EXPIRY_DAYS
    if over and not any(w.identity == MAX_EXPIRY_KEY for w in items):
        items.append(
            Weakening(MAX_EXPIRY_KEY, str(DEFAULT_MAX_EXPIRY_DAYS), str(cur_max))
        )
    ordered = tuple(sorted(items, key=lambda w: (w.identity, w.before, w.after)))
    digest = weakening_digest(ordered) if ordered else ""
    return WeakeningReport(
        ordered, digest, mode_downgraded, verified_splits, blocked_splits, over
    )


def max_expiry_approved(
    report: WeakeningReport, grants: Mapping[str, str], approve: str | None = None
) -> bool:
    """Return True when ``max_expiry_days`` is within the 90-day hard limit or approved."""
    return (
        not report.max_expiry_exceeded
        or approve == report.digest
        or f"limit-weakening:{report.digest}" in grants
        or f"limit-weakening:{MAX_EXPIRY_KEY}" in grants
    )


def _one_finding(
    item: Weakening,
    report: WeakeningReport,
    approver: str | None,
    hint: str,
    enforced: bool,
) -> tuple[Finding, bool]:
    hard = report.max_expiry_exceeded and item.identity == MAX_EXPIRY_KEY
    prefix = (
        f"max_expiry_days {item.after} exceeds hard limit {DEFAULT_MAX_EXPIRY_DAYS} ({item.before} -> {item.after})"
        if hard
        else f"weakened {item.before} -> {item.after} vs HEAD"
    )
    if approver is not None:
        return Finding(
            "limit-weakening",
            item.identity,
            f"{prefix} (approved by {approver}, digest {report.digest})",
            "warn",
        ), False
    force = hard or (report.mode_downgraded and item.identity == "growth.mode")
    return Finding(
        "limit-weakening",
        item.identity,
        f"{prefix}; {hint}",
        "fail" if (enforced or hard) else "warn",
    ), force


def weakening_findings(
    report: WeakeningReport,
    cur_mode: Mode,
    grants: Mapping[str, str],
    approve_digest: str | None = None,
) -> tuple[list[Finding], bool]:
    """Turn ``report`` into findings and whether an unapproved violation forces enforce."""
    if not report.items:
        return [], False
    cli_ok = approve_digest is not None and approve_digest == report.digest
    digest_grant = grants.get(f"limit-weakening:{report.digest}")
    bad = (
        f" (provided --approve-weakening {approve_digest!r} does not match {report.digest})"
        if approve_digest is not None and not cli_ok
        else ""
    )
    hint = (
        f"explicit approval required (digest {report.digest}; pass --approve-weakening {report.digest} "
        f"or {APPROVAL_CONTEXT_ENV}='limit-weakening:{report.digest}=<approver>'){bad}"
    )
    enforced = cur_mode == "enforce" or report.mode_downgraded
    pairs = [
        _one_finding(
            item,
            report,
            "cli"
            if cli_ok
            else digest_grant or grants.get(f"limit-weakening:{item.identity}"),
            hint,
            enforced,
        )
        for item in report.items
    ]
    return [f for f, _ in pairs], any(force for _, force in pairs)
