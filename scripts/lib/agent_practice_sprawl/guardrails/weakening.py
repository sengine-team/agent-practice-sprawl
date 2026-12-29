"""Detect weakening edits to Sprawl config or baseline relative to HEAD."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import (
    BASELINE_PATH,
    Baseline,
    BaselineError,
    parse_baseline,
)
from agent_practice_sprawl.config import (
    DEFAULT_MAX_EXPIRY_DAYS,
    ConfigError,
    is_residual_pair,
    parse_config,
)
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.guardrails.config_diff import config_weakenings
from agent_practice_sprawl.guardrails.splits import (
    ModuleSplit,
    Weakening,
    collect_repo_files,
)
from agent_practice_sprawl.names import APPROVAL_CONTEXT_ENV, CONFIG
from agent_practice_sprawl.readers.gitcalls import run_git

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.baseline import Entry, Seen
    from agent_practice_sprawl.config import Config, Mode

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


def _head_text(root: Path, rel_path: str) -> str | None:
    out = run_git(root, "show", f"HEAD:./{rel_path}")
    return None if out is None else out.decode("utf-8", errors="replace")


def _first_seen_weakenings(
    head: Mapping[str, Mapping[str, Seen]],
    cur: Mapping[str, Mapping[str, Seen]],
    out: list[Weakening],
) -> None:
    for section, ids in sorted(head.items()):
        now = cur.get(section, {})
        for ident, old in sorted(ids.items()):
            current = now.get(ident)
            where = f"baseline:first_seen/{section}/{ident}"
            if current is None:
                out.append(Weakening(where, f"{old.date} ({old.value})", "removed"))
            elif current.date > old.date or current.value > old.value:
                out.append(
                    Weakening(
                        where,
                        f"{old.date} ({old.value})",
                        f"{current.date} ({current.value})",
                    )
                )


def _review_new_section_entry(section: str, ident: str, entry: Entry) -> bool:
    return entry.accepted is not None or is_residual_pair(section, ident)


def _baseline_weakenings(root: Path, cur: Baseline, out: list[Weakening]) -> None:
    head_text = _head_text(root, BASELINE_PATH.as_posix())
    if head_text is None:
        return
    if not (root / BASELINE_PATH).is_file():
        out.append(Weakening("baseline", "present", "deleted"))
        return
    try:
        head = parse_baseline(head_text) if head_text else Baseline(sections={})
    except BaselineError:
        return
    _first_seen_weakenings(head.first_seen, cur.first_seen, out)
    for section, ids in sorted(cur.sections.items()):
        before = head.sections.get(section)
        for ident, entry in sorted(ids.items()):
            where = f"baseline:{section}/{ident}"
            if before is None:
                if _review_new_section_entry(section, ident, entry):
                    out.append(Weakening(where, "none", str(entry.value)))
                continue
            old = before.get(ident)
            if old is None:
                out.append(Weakening(where, "none", str(entry.value)))
                continue
            if entry.value > old.value:
                out.append(Weakening(where, str(old.value), str(entry.value)))
            if old.expires is not None and (
                entry.expires is None or entry.expires > old.expires
            ):
                out.append(
                    Weakening(
                        f"{where}.expires",
                        old.expires,
                        "none" if entry.expires is None else entry.expires,
                    )
                )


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
    head_text = _head_text(cfg_root, CONFIG)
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
    _baseline_weakenings(cfg_root, cur_baseline, items)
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
