"""Detect weakening edits to Sprawl config or baseline relative to HEAD."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import (
    BASELINE_PATH,
    Baseline,
    BaselineError,
    Seen,
    parse_baseline,
)
from agent_practice_sprawl.config import Config, ConfigError, Mode, parse_config
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.gitcalls import run_git
from agent_practice_sprawl.guardrails.config_diff import config_weakenings
from agent_practice_sprawl.guardrails.splits import (
    ModuleSplit,
    Weakening,
    collect_repo_files,
)
from agent_practice_sprawl.names import APPROVAL_CONTEXT_ENV, CONFIG

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

DIGEST_LEN: Final = 12


@dataclass(frozen=True)
class WeakeningReport:
    """All detected weakenings against HEAD plus verified/blocked module splits."""

    items: tuple[Weakening, ...]
    digest: str
    mode_downgraded: bool
    verified_splits: tuple[ModuleSplit, ...] = ()
    blocked_splits: tuple[ModuleSplit, ...] = ()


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
                if entry.accepted is not None:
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
    root: Path, cur_cfg: Config, cur_baseline: Baseline
) -> WeakeningReport:
    """Compare current config and baseline against HEAD and report every weakening."""
    items: list[Weakening] = []
    mode_downgraded = False
    verified_splits: tuple[ModuleSplit, ...] = ()
    blocked_splits: tuple[ModuleSplit, ...] = ()
    head_text = _head_text(root, CONFIG)
    if head_text is not None:
        try:
            cur_text: str | None = (root / CONFIG).read_text(encoding="utf-8")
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
    _baseline_weakenings(root, cur_baseline, items)
    ordered = tuple(sorted(items, key=lambda w: (w.identity, w.before, w.after)))
    digest = weakening_digest(ordered) if ordered else ""
    return WeakeningReport(
        ordered, digest, mode_downgraded, verified_splits, blocked_splits
    )


def weakening_findings(
    report: WeakeningReport,
    cur_mode: Mode,
    grants: Mapping[str, str],
    approve_digest: str | None = None,
) -> tuple[list[Finding], bool]:
    """Turn ``report`` into findings and whether an unapproved mode downgrade forces enforce."""
    if not report.items:
        return [], False
    cli_ok = approve_digest is not None and approve_digest == report.digest
    digest_grant = grants.get(f"limit-weakening:{report.digest}")
    mismatch = (
        f" (provided --approve-weakening {approve_digest!r} does not match {report.digest})"
        if approve_digest is not None and not cli_ok
        else ""
    )
    enforced = cur_mode == "enforce" or report.mode_downgraded
    findings: list[Finding] = []
    unapproved_downgrade = False
    for item in report.items:
        approver: str | None = None
        if cli_ok:
            approver = "cli"
        elif digest_grant is not None:
            approver = digest_grant
        elif (item_grant := grants.get(f"limit-weakening:{item.identity}")) is not None:
            approver = item_grant
        if approver is not None:
            detail = (
                f"weakened {item.before} -> {item.after} vs HEAD "
                f"(approved by {approver}, digest {report.digest})"
            )
            findings.append(Finding("limit-weakening", item.identity, detail, "warn"))
            continue
        if report.mode_downgraded and item.identity == "growth.mode":
            unapproved_downgrade = True
        severity = "fail" if enforced else "warn"
        detail = (
            f"weakened {item.before} -> {item.after} vs HEAD; explicit approval required "
            f"(digest {report.digest}; pass --approve-weakening {report.digest} or "
            f"{APPROVAL_CONTEXT_ENV}='limit-weakening:{report.digest}=<approver>')"
            f"{mismatch}"
        )
        findings.append(Finding("limit-weakening", item.identity, detail, severity))
    return findings, unapproved_downgrade
