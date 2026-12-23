"""Compare a measurement with the baseline, and keep the baseline in step.

Every ratcheted identity starts with ``path::name`` and may add a sub-key
after ``#``. Clone ids ``a <> b`` and edge ids ``x -> y : path`` hold paths in
other places; ``follow_moves`` rewrites those paths too.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.adrtrace import EDIT_KIND, EDITS_KEY
from agent_practice_sprawl.baseline import (
    BASELINE_PATH,
    ID_SEP,
    Baseline,
    BaselineError,
    Entry,
    load_baseline,
    parse_baseline,
)
from agent_practice_sprawl.config import (
    BOUNDARY_EDGE_SECTIONS,
    MIN_REASON_WORDS,
    Severity,
    is_residual_pair,
)
from agent_practice_sprawl.contracts.check import contract_detail
from agent_practice_sprawl.cycles.check import cycle_detail
from agent_practice_sprawl.duplication import PAIR_SEP, pair_id
from agent_practice_sprawl.exceptions import SECTION
from agent_practice_sprawl.exceptions import edges as excepted_edges
from agent_practice_sprawl.findings import Finding, judged_sections, sort_key
from agent_practice_sprawl.gitcalls import run_git
from agent_practice_sprawl.graph import EDGE_ARROW, EDGE_SEP, GRAPH_NOTES
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.leftovers import arch_detail, first_seen_changes
from agent_practice_sprawl.lines import large_modules
from agent_practice_sprawl.modshape.cohesion import cohesion_detail
from agent_practice_sprawl.modshape.fan import fan_detail
from agent_practice_sprawl.modshape.shallow import shallow_detail
from agent_practice_sprawl.modshape.weight import weight_detail
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.reuse.licenses import license_rows
from agent_practice_sprawl.reuse.registry import reuse_detail
from agent_practice_sprawl.scope_findings import scope_findings
from agent_practice_sprawl.scope_measure import (
    LINKED_PREFIX_KEY,
    SCOPE_SECTIONS,
    scope_detail,
)
from agent_practice_sprawl.shscan import UNRESOLVED_KEY
from agent_practice_sprawl.smells import smell_of
from agent_practice_sprawl.smells_combine import PRESENT_KEY
from agent_practice_sprawl.sources import (
    ALL_IDS_PREFIX,
    DECLARED_IMPORTS,
    UNPACKAGED_PYTHON,
    section_severity,
)
from agent_practice_sprawl.unparsed import UNPARSED_PATHS
from agent_practice_sprawl.writes.check import write_detail
from agent_practice_sprawl.writes.toctou import toctou_detail

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence, Set
    from datetime import date
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.records import Measurement

__all__ = [
    "AcceptError",
    "Finding",
    "RatchetValue",
    "Severity",
    "accept",
    "compare",
    "config_changes",
    "follow_moves",
    "format_findings",
    "improve",
    "judged_prunable_edges",
    "ratchet_detail",
]

BUDGET_WARN_PERCENT: Final = 90
MAX_LISTED_PATHS: Final = 5
MAX_WARNS_PER_KIND: Final = 5
_BUDGET_RE: Final = re.compile(r"(\d+)\s+lines of budget\s+(\d+)")
_DAYS_LEFT_RE: Final = re.compile(r"\((\d+)\s+days? left\)")
_PCT_RE: Final = re.compile(r"(\d+(?:\.\d+)?)%\s+of\b")
_NUMBER_RE: Final = re.compile(r"\b(\d+)\b")
ARCH_PREFIX: Final = "arch-"
NEW_EXCEPTION: Final = (
    "new [[exception]], not yet accepted; exceptions may only fall: remove it, "
    f"or accept every new one with agent-practice-sprawl accept {SECTION} --reason"
)
STALE_EXCEPTION: Final = "stale: this import no longer exists; remove its [[exception]] from agent-practice-sprawl.toml"
DECLARED_EXCEPTION: Final = "both charters declare this public import; remove its [[exception]] from agent-practice-sprawl.toml"


class AcceptError(ValueError):
    """``accept`` was given an unknown identity or an unusable reason."""


def _budget_findings(m: Measurement, cfg: Config) -> list[Finding]:
    findings: list[Finding] = []
    severity = cfg.section_severity.get("module-budget", "fail")
    for module in cfg.modules:
        lines, budget = m.module_lines.get(module.name, 0), module.budget_lines
        detail = f"{lines} lines of budget {budget}"
        if lines > budget:
            findings.append(Finding("module-budget", module.name, detail, severity))
        elif lines > 0 and lines * 100 >= budget * BUDGET_WARN_PERCENT:
            findings.append(Finding("module-budget", module.name, detail, "warn"))
    return findings


def _large_module_findings(m: Measurement, cfg: Config) -> list[Finding]:
    found = large_modules(cfg, m.module_lines, m.module_source_lines)
    return [
        Finding(
            "large-module",
            name,
            f"{lines} {kind} lines (warn above {cfg.module_warn_lines}); "
            f"split it into smaller {'test ' if kind == 'test' else ''}modules",
            "warn",
        )
        for (name, kind), lines in found.items()
    ]


def _strs(value: object) -> list[str]:
    if not is_list(value):
        return []
    return [item for item in value if isinstance(item, str)]


def _listed(paths: list[str]) -> str:
    shown = ", ".join(paths[:MAX_LISTED_PATHS])
    more = len(paths) - MAX_LISTED_PATHS
    return f"{shown} and {more} more" if more > 0 else shown


def _shell_gaps(m: Measurement) -> list[Finding]:
    shell = m.extra.get(UNRESOLVED_KEY)
    return [
        Finding("graph-coverage", ident, str(detail), "warn")
        for ident, detail in (shell if is_object(shell) else {}).items()
    ]


def _extra_findings(m: Measurement) -> list[Finding]:
    findings: list[Finding] = []
    rejected = m.extra.get("rejected")
    for name, paths in (rejected if is_object(rejected) else {}).items():
        findings.append(
            Finding("rejected", name, f"present: {_listed(_strs(paths))}", "fail")
        )
    boundaries = m.extra.get("boundaries")
    for name, status in (boundaries if is_object(boundaries) else {}).items():
        if status != "pass":
            detail = "command failed" if status == "fail" else str(status)
            findings.append(Finding("boundary", name, detail, "fail"))
    findings.extend(
        Finding("hygiene", item, "hygiene item failed", "fail")
        for item in _strs(m.extra.get("hygiene"))
    )
    findings.extend(Finding("license", *row) for row in license_rows(m.extra))
    edits = m.extra.get(EDITS_KEY)
    findings.extend(
        Finding(EDIT_KIND, ident, str(detail), "warn")
        for ident, detail in (edits if is_object(edits) else {}).items()
    )
    unpackaged = m.extra.get(UNPACKAGED_PYTHON)
    if isinstance(unpackaged, int) and unpackaged > 0:
        detail = (
            f"{unpackaged} Python files not in any package; "
            "imports between them are not checked"
        )
        findings.append(Finding("graph-coverage", "python", detail, "warn"))
    findings.extend(_shell_gaps(m))
    findings.extend(
        Finding(
            "linked-prefix-group",
            ident,
            "file-name prefix group with imports between groups",
            "warn",
        )
        for ident in _strs(m.extra.get(LINKED_PREFIX_KEY))
    )
    return findings


def _excepted(ratchet: Iterable[Finding], cfg: Config) -> list[Finding]:
    """Drop the ``edges`` findings an exception names; explain a new exception."""
    edges = set(excepted_edges(cfg))
    return [
        replace(f, detail=NEW_EXCEPTION) if f.kind == SECTION else f
        for f in ratchet
        if f.kind != "edges" or f.identity not in edges
    ]


def judged_prunable_edges(m: Measurement, held: Mapping[str, Entry]) -> dict[str, int]:
    """Require a measured graph and positive evidence for any coverage gaps."""
    live = m.counts.get("edges")
    if live is None or "edges" not in judged_sections(m):
        raise BaselineError("edge prune requires a successful import graph")
    if any(
        m.extra.get(key) for key in (GRAPH_NOTES, UNPACKAGED_PYTHON, UNPARSED_PATHS)
    ):
        declared = set(_strs(m.extra.get(DECLARED_IMPORTS)))
        # A declared identity is exempt by module pair and imported path,
        # regardless of whether every importer was covered.
        if held.keys() - live.keys() - declared:
            raise BaselineError(
                "edge prune requires a complete import graph for undeclared edges"
            )
    return live


def _stale_exceptions(m: Measurement, cfg: Config) -> list[Finding]:
    """Warn on each exception whose import is gone, while ``edges`` is judged."""
    if "edges" not in judged_sections(m):
        return []
    live = m.counts.get("edges", {})
    declared = set(_strs(m.extra.get(DECLARED_IMPORTS)))
    return [
        Finding(
            "exception",
            item.edge,
            DECLARED_EXCEPTION if item.edge in declared else STALE_EXCEPTION,
            "warn",
        )
        for item in cfg.exceptions
        if item.edge not in live
    ]


@dataclass(frozen=True)
class RatchetValue:
    """One identity's measured value in a section, and its baseline value if any."""

    section: str
    ident: str
    value: int
    base: int | None


def _fixed_detail(section: str, value: int, was: str, limit: int) -> str | None:
    if section == "functions":
        return f"cyclomatic {value} (baseline {was}, limit {limit})"
    if section == "clones":
        return f"{value} copied lines (baseline {was})"
    smell = f"{value} {'place' if value == 1 else 'places'} (baseline {was})"
    fixed = {"edges": "new import across modules"}
    return fixed.get(section, smell if smell_of(section) is not None else None)


def ratchet_detail(item: RatchetValue, m: Measurement, cfg: Config) -> str:
    section, ident, value = item.section, item.ident, item.value
    was = "none" if item.base is None else str(item.base)
    detail = _fixed_detail(section, value, was, cfg.cyclomatic_limit)
    if detail is None:
        detail = arch_detail(section, ident, value, was, m.extra)
    if detail is None:
        detail = scope_detail(section, ident, value, was, m.extra)
    if detail is None:
        detail = cycle_detail(section, ident, value, was, m.extra)
    if detail is None:
        detail = fan_detail(section, ident, value, was, cfg)
    if detail is None:
        detail = cohesion_detail(section, ident, value, was, m.extra)
    if detail is None:
        detail = shallow_detail(section, ident, value, was, m.extra)
    if detail is None:
        detail = weight_detail(section, ident, value, was, cfg)
    if detail is None:
        detail = toctou_detail(section, ident, value, was)
    if detail is None:
        detail = write_detail(section, ident, value, was, cfg)
    if detail is None:
        detail = contract_detail(section, ident)
    if detail is None:
        detail = reuse_detail(section, ident, value, m.extra, cfg)
    return f"{value} (baseline {was})" if detail is None else detail


def _ratchet_findings(m: Measurement, b: Baseline, cfg: Config) -> list[Finding]:
    """Return one finding per identity that is new or above its baseline value."""
    findings: list[Finding] = []
    # A partial boundary scan can prove growth but cannot lower any counts.
    lower_bounds = BOUNDARY_EDGE_SECTIONS & m.counts.keys()
    judged = judged_sections(m)
    for section in judged | lower_bounds:
        awaiting_seed = section not in judged and section not in b.sections
        known = b.sections.get(section, {})
        severity = section_severity(section, cfg)
        for ident, value in m.counts.get(section, {}).items():
            if awaiting_seed and not is_residual_pair(section, ident):
                continue
            entry = known.get(ident)
            if entry is None or value > entry.value:
                base = None if entry is None else entry.value
                item = RatchetValue(section, ident, value, base)
                detail = ratchet_detail(item, m, cfg)
                findings.append(Finding(section, ident, detail, severity))
    return findings


def compare(m: Measurement, b: Baseline, cfg: Config) -> list[Finding]:
    """Return every finding, sorted by severity, then kind, then identity.

    ``scope_findings`` runs after the section ratchet and scores the scope
    sections' new findings per module.
    """
    ratchet = _excepted(_ratchet_findings(m, b, cfg), cfg)
    findings = [
        *ratchet,
        *scope_findings(m, cfg, ratchet),
        *_budget_findings(m, cfg),
        *_extra_findings(m),
        *_stale_exceptions(m, cfg),
    ]
    findings += [
        Finding(
            "large-file", path, f"{lines} lines (warn above {cfg.warn_lines})", "warn"
        )
        for path, lines in m.large_files.items()
    ]
    findings += [
        Finding(
            "large-file",
            path,
            f"{lines} lines (test file, warn above {cfg.test_warn_lines})",
            "warn",
        )
        for path, lines in m.large_test_files.items()
    ]
    findings += _large_module_findings(m, cfg)
    for row in m.wide_folders:
        kind = row["kind"]
        qualifier = "test folder, " if kind == "test" else ""
        detail = f"{row['files']} {kind} files ({qualifier}warn above {row['limit']})"
        findings.append(Finding("wide-folder", row["folder"], detail, "warn"))
    findings += [
        Finding("tool-unavailable", name, reason, "warn")
        for name, reason in m.unavailable.items()
    ]
    return sorted(findings, key=sort_key)


def _copy(b: Baseline) -> dict[str, dict[str, Entry]]:
    return {
        name: {ident: replace(entry) for ident, entry in ids.items()}
        for name, ids in b.sections.items()
    }


def improve(b: Baseline, m: Measurement, *, only: Set[str] | None = None) -> Baseline:
    """Drop identities that are gone and lower raised values. Never raises.

    Sections whose source did not run or failed are copied unchanged.
    """
    sections = _copy(b)
    judged = judged_sections(m) & set(sections)
    for section in judged if only is None else judged & only:
        measured = m.counts.get(section, {})
        sections[section] = {
            ident: replace(entry, value=min(entry.value, measured[ident]))
            for ident, entry in sections[section].items()
            if ident in measured
        }
    return replace(b, sections=sections)


def _normal(reason: str) -> str:
    return " ".join(reason.split()).casefold()


def accept(
    b: Baseline,
    m: Measurement,
    section: str,
    identity: str | Sequence[str] | None,
    reason: str,
    today: date,
    *,
    expires: date | None = None,
) -> Baseline:
    """Record measured values for one or more identities with a reason and a date.

    With ``identity`` None, record every measured identity the section's
    baseline lacks, under the one reason, as ``accept exceptions`` does.
    Raises ``AcceptError`` when the identity is not in the current
    measurement, there is no new identity, the reason has fewer than 5
    words, or the reason repeats one already in the baseline.
    """
    if section in BOUNDARY_EDGE_SECTIONS and section not in judged_sections(m):
        raise AcceptError(f"{section} was not completely measured")
    measured = m.counts.get(section, {})
    known = b.sections.get(section, {})
    if identity is None:
        idents = sorted(set(measured) - set(known))
    elif isinstance(identity, str):
        idents = [identity]
    else:
        idents = list(dict.fromkeys(identity))
    if not idents:
        raise AcceptError(f"{section} has no new identity to accept")
    for ident in idents:
        if ident not in measured:
            raise AcceptError(f"{section}/{ident} is not in the current measurement")
    if len(reason.split()) < MIN_REASON_WORDS:
        raise AcceptError(f"the reason needs at least {MIN_REASON_WORDS} words")
    used = {
        _normal(entry.reason)
        for ids in b.sections.values()
        for entry in ids.values()
        if entry.reason is not None
    }
    if _normal(reason) in used:
        raise AcceptError("the reason must differ from every reason in the baseline")
    sections = _copy(b)
    exp_text = None if expires is None else expires.isoformat()
    for ident in idents:
        sections.setdefault(section, {})[ident] = Entry(
            value=measured[ident],
            reason=reason.strip(),
            accepted=today.isoformat(),
            expires=exp_text,
        )
    return replace(b, sections=sections)


def _is_edge(ident: str) -> bool:
    return EDGE_ARROW in ident and EDGE_SEP in ident


def _rename_id(ident: str, renames: Mapping[str, str]) -> str:
    """Rewrite every whole path in an identity through ``renames``."""
    if PAIR_SEP in ident:
        first, second = ident.split(PAIR_SEP, 1)
        return pair_id(renames.get(first, first), renames.get(second, second))
    if _is_edge(ident):
        modules, path = ident.rsplit(EDGE_SEP, 1)
        return f"{modules}{EDGE_SEP}{renames.get(path, path)}"
    path, sep, rest = ident.partition(ID_SEP)
    return f"{renames.get(path, path)}{sep}{rest}" if sep else ident


def _name_key(ident: str) -> tuple[str, str] | None:
    """Return ``(name, sub-key)`` for a ``path::name[#sub]`` identity."""
    if PAIR_SEP in ident or _is_edge(ident):
        return None
    _path, sep, rest = ident.partition(ID_SEP)
    if not sep:
        return None
    name, _hash, sub = rest.partition("#")
    return name, sub


def _carry_over(
    ids: dict[str, Entry], measured: Mapping[str, int], present: set[str]
) -> dict[str, Entry]:
    """Move each vanished entry to the one new identity with its name and sub-key.

    An identity still in ``present`` has not vanished; it only fell below the
    section's threshold, so its entry stays for ``improve`` to drop.
    """
    new_ids = [ident for ident in measured if ident not in ids]
    claims: dict[str, list[str]] = {}
    for ident, entry in ids.items():
        key = _name_key(ident)
        if ident in measured or ident in present or key is None:
            continue
        found = [
            new
            for new in new_ids
            if _name_key(new) == key and measured[new] <= entry.value
        ]
        if len(found) == 1:
            claims.setdefault(found[0], []).append(ident)
    result = dict(ids)
    for new, olds in claims.items():
        if len(olds) == 1:
            result[new] = result.pop(olds[0])
    return result


def _present(section: str, ids: Mapping[str, Entry], m: Measurement) -> set[str]:
    """Identities of ``section`` that still exist, so they are not carried over.

    A smell identity exists while its file (``<module>``) or its function
    does, whatever its ``#2`` suffix: ``extra[PRESENT_KEY]`` lists them.
    Other sections list theirs in ``extra["all_ids:<section>"]``.
    """
    if smell_of(section) is None:
        return set(_strs(m.extra.get(f"{ALL_IDS_PREFIX}{section}")))
    alive = set(_strs(m.extra.get(PRESENT_KEY)))
    return {ident for ident in ids if ident.partition("#")[0] in alive}


def _moved_ids(
    ids: Mapping[str, Entry],
    renames: Mapping[str, str],
    origins: Mapping[str, Set[str]] | None,
) -> dict[str, Entry]:
    """Rename each identity's paths, and copy a traced edge to each id it became.

    When two ids land on the same id, keep the higher value. On a tie,
    prefer the entry already recorded under that id.
    """
    moved: dict[str, Entry] = {}
    for ident, entry in ids.items():
        traced = () if origins is None else origins.get(ident, ())
        for new in {_rename_id(ident, renames), *traced}:
            previous = moved.get(new)
            if (
                previous is None
                or entry.value > previous.value
                or (entry.value == previous.value and ident == new)
            ):
                moved[new] = replace(entry)
    return moved


def follow_moves(
    b: Baseline,
    m: Measurement,
    renames: Mapping[str, str],
    *,
    traced: Mapping[str, Set[str]] | None = None,
) -> Baseline:
    """Carry entries across renamed paths and split files. Never mutates ``b``.

    First every path in every identity goes through ``renames``. ``traced``
    maps an old edge id to the edge ids it became through moves, modules
    included (``moved_consumers.trace``); its entry is copied to each.
    Then, in each judged section, a vanished ``path::name[#sub]`` entry moves
    to the single new identity with the same name and sub-key and an equal
    or lower value.
    An identity the source still saw below its threshold (listed in
    ``extra["all_ids:<section>"]``) has not vanished and is not carried over.
    A smell identity has not vanished while its file or function still
    exists (``smells_combine.PRESENT_KEY``), so a smell fixed in one file
    never hides a new one in another. ``arch-*`` entries follow renames only:
    their names repeat, such as ``<module>``, so one gone would hide a new one.
    First-seen records follow the renamed paths and keep their dates.
    The module scope sections are copied as they are; co-change pairs follow
    renames like clone pairs.
    """
    judged = judged_sections(m)
    sections: dict[str, dict[str, Entry]] = {}
    for section, ids in _copy(b).items():
        if section in SCOPE_SECTIONS or section in BOUNDARY_EDGE_SECTIONS:
            # ``<module>::<name>``: a module name, not a path. Never renamed
            # or carried, or ``svc::network`` would hide a new ``web::network``.
            sections[section] = ids
            continue
        moved = _moved_ids(ids, renames, traced if section == "edges" else None)
        if section in judged and not section.startswith(ARCH_PREFIX):
            present = _present(section, moved, m)
            moved = _carry_over(moved, m.counts.get(section, {}), present)
        sections[section] = moved
    first_seen = {
        section: {_rename_id(ident, renames): seen for ident, seen in ids.items()}
        for section, ids in b.first_seen.items()
    }
    return replace(b, sections=sections, first_seen=first_seen)


def _flatten(node: object, prefix: str, out: dict[str, str]) -> None:
    """Flatten TOML into key paths. Arrays of tables use the name, or the
    ``[[exception]]`` edge, else the position."""
    if is_object(node):
        for key, value in node.items():
            _flatten(value, f"{prefix}.{key}" if prefix else key, out)
        return
    if is_list(node):
        tables = [item for item in node if is_object(item)]
        if tables and len(tables) == len(node):
            for index, table in enumerate(tables):
                key = "name" if "name" in table else "edge"
                name = table.get(key)
                label = name if isinstance(name, str) else str(index)
                rest = {k: v for k, v in table.items() if k != key}
                _flatten(rest, f"{prefix}.{label}", out)
            return
    out[prefix] = json.dumps(node, sort_keys=True, default=str)


def _toml_keys(text: str | None) -> dict[str, str]:
    if not text:
        return {}
    try:
        data: dict[str, object] = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {CONFIG: json.dumps("unparseable")}
    out: dict[str, str] = {}
    _flatten(data, "", out)
    return out


def _head_text(root: Path, path: str) -> str | None:
    # ``./`` makes git read the path from ``root``, not from the repo top.
    out = run_git(root, "show", f"HEAD:./{path}")
    return None if out is None else out.decode("utf-8", errors="replace")


def _change(identity: str, was: object, now: object) -> Finding:
    return Finding("config-change", identity, f"{was} -> {now}", "warn")


def _baseline_changes(root: Path) -> list[Finding]:
    head_text = _head_text(root, BASELINE_PATH.as_posix())
    if head_text is None:
        return []
    try:
        current = load_baseline(root)
    except BaselineError as error:
        return [Finding("config-change", "baseline", f"unreadable: {error}", "warn")]
    try:
        head = parse_baseline(head_text) if head_text else Baseline(sections={})
    except BaselineError:
        head = Baseline(sections={})
    changes = first_seen_changes(head.first_seen, current.first_seen)
    findings = [_change(*change) for change in changes]
    for section, ids in current.sections.items():
        before = head.sections.get(section, {})
        for ident, entry in ids.items():
            old = before.get(ident)
            if old is None or entry.value > old.value:
                was = "none" if old is None else old.value
                where = f"baseline:{section}/{ident}"
                findings.append(_change(where, was, entry.value))
    return findings


def _toml_changes(root: Path) -> list[Finding]:
    try:
        current_text: str | None = (root / CONFIG).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        current_text = None
    head_text = _head_text(root, CONFIG)
    if head_text is None:
        return []
    before = _toml_keys(head_text)
    after = _toml_keys(current_text)
    return [
        _change(key, before.get(key, "none"), after.get(key, "none"))
        for key in before.keys() | after.keys()
        if before.get(key) != after.get(key)
    ]


def config_changes(root: Path) -> list[Finding]:
    """Warn on every agent-practice-sprawl.toml key path and baseline entry changed since HEAD.

    Baseline entries count only when new or raised, first-seen records when
    removed, dated later or valued higher. A file that is not in
    ``HEAD``, or a repo with no ``HEAD``, gives no warning at all: the first
    commit sets the reference. Paths are read relative to ``root``, so a
    ``root`` below the repo top works. Never raises.
    """
    findings = [*_toml_changes(root), *_baseline_changes(root)]
    return sorted(findings, key=sort_key)


def _finding_line(finding: Finding) -> str:
    return f"{finding.severity.upper()} {finding.kind} {finding.identity}: {finding.detail}"


def _warn_rank(finding: Finding) -> tuple[float, int, str, str]:
    if budget := _BUDGET_RE.search(finding.detail):
        used, limit = int(budget.group(1)), int(budget.group(2))
        ratio = used / limit if limit > 0 else float("inf")
        return (-ratio, -used, finding.identity, finding.detail)
    if days := _DAYS_LEFT_RE.search(finding.detail):
        left = int(days.group(1))
        return (float(left), left, finding.identity, finding.detail)
    if pct := _PCT_RE.search(finding.detail):
        ratio = float(pct.group(1))
        first = _NUMBER_RE.search(finding.detail)
        count = int(first.group(1)) if first else 0
        return (-ratio, -count, finding.identity, finding.detail)
    if number := _NUMBER_RE.search(finding.detail):
        value = int(number.group(1))
        return (-float(value), -value, finding.identity, finding.detail)
    return (0.0, 0, finding.identity, finding.detail)


def format_findings(
    findings: Sequence[Finding],
    *,
    all_warnings: bool = False,
    max_warns_per_kind: int = MAX_WARNS_PER_KIND,
) -> list[str]:
    """Format FAILs in full and WARN lines summarized by kind unless ``all_warnings``."""
    if max_warns_per_kind < 1:
        raise ValueError("max_warns_per_kind must be >= 1")
    if all_warnings:
        return [_finding_line(f) for f in findings]
    lines = [_finding_line(f) for f in findings if f.severity == "fail"]
    by_kind: dict[str, list[Finding]] = {}
    for finding in findings:
        if finding.severity != "fail":
            by_kind.setdefault(finding.kind, []).append(finding)
    omitted = 0
    for kind in sorted(by_kind):
        group = by_kind[kind]
        if len(group) <= max_warns_per_kind:
            lines.extend(_finding_line(f) for f in group)
        else:
            lines.append(
                f"WARN {kind} ({len(group)} warnings, showing top {max_warns_per_kind}):"
            )
            ranked = sorted(group, key=_warn_rank)
            lines.extend(_finding_line(f) for f in ranked[:max_warns_per_kind])
            omitted += len(group) - max_warns_per_kind
    if omitted > 0:
        noun = "line" if omitted == 1 else "lines"
        lines.append(
            f"{omitted} more WARN {noun} omitted; pass --all-warnings or --verbose to show all"
        )
    return lines
