"""Find changed plans and turn their problems into findings."""

from __future__ import annotations

import re
import shutil
from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.files import listed_files, matches
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.gitcalls import GIT_TIMEOUT, Deadline, merge_base, run_git
from agent_practice_sprawl.planbudget import APPROVAL_LINE
from agent_practice_sprawl.planimpact import RepoView
from agent_practice_sprawl.planmarkdown import raw_sections, unfenced
from agent_practice_sprawl.planmodules import MODULE_BUDGETS_HEADING
from agent_practice_sprawl.planrules import lint_plan

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from agent_practice_sprawl.config import Config

__all__ = [
    "PLAN_NOTE_KEY",
    "branch_base",
    "changed_plans",
    "lint_plan",
    "plan_findings",
]

GIT_SECONDS: Final = 5.0
"""Seconds for all of plan-lint's git calls that find the merge base and the
plans changed since it, the fallback to ``HEAD`` included."""
PLAN_NOTE_KEY: Final = "plan_lint_note"
NO_BASE_NOTE: Final = (
    "plan-lint: no base branch found, so only plans changed since HEAD were "
    "linted, not plans committed on this branch"
)
OUT_OF_TIME_NOTE: Final = (
    f"plan-lint: git was slow, over {GIT_SECONDS:g} s, so no plans were linted; "
    "run agent-practice-sprawl plan-lint --all to lint every plan"
)
TEXT_FLOOR: Final = 1.0
"""Seconds each comparison blob read gets once the shared budget is spent."""
TERMINAL_STATUSES: Final = frozenset(
    {"implemented", "superseded", "retired", "abandoned"}
)
METADATA_ENTRY: Final = re.compile(
    r"([A-Za-z_](?:[A-Za-z0-9_ -]{0,60}[A-Za-z0-9_-])?): +"
    r"([A-Za-z0-9_](?:[^:#\x00-\x1f\x7f-\x9f\u2028\u2029\ufffe\uffff]|:(?! |$)|(?<! )#)*)"
)
METADATA_COMMENT_OR_BLANK: Final = re.compile(
    r"[ \t]*(?:#[^\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ufffe\uffff]*)?"
)
IMPACT_SECTIONS: Final = ("Units", MODULE_BUDGETS_HEADING)


class BranchBase(NamedTuple):
    """The base branch's name and merge base, found once for diff-size and
    plan-lint, and what is left of the time budget for plan-lint."""

    found: tuple[str, str] | None
    deadline: Deadline
    slow: bool = False
    """The budget ran out while looking for the merge base."""


def branch_base(root: Path, cfg: Config) -> BranchBase:
    """Find the merge base within a fresh ``GIT_SECONDS`` budget."""
    deadline = Deadline(GIT_SECONDS)
    found = merge_base(root, cfg, deadline)
    return BranchBase(found, deadline, deadline.ran_out)


def _git_lines(root: Path, deadline: Deadline, *args: str) -> list[str] | None:
    out = run_git(root, *args, deadline=deadline)
    if out is None:
        return None
    return [r.decode("utf-8", errors="replace") for r in out.split(b"\0") if r]


def changed_plans(
    root: Path,
    globs: tuple[str, ...],
    since: str = "HEAD",
    deadline: Deadline | None = None,
) -> list[str]:
    """List plans that differ from ``since`` in the tree or index, or are untracked.

    ``since`` is ``HEAD`` or a merge base, whose commits then count too. Paths
    are sorted and relative to ``root``. With no ``HEAD`` every listed plan
    counts as new. A plan renamed on the branch counts under its new name; one
    deleted does not count. ``deadline``, ``GIT_TIMEOUT`` by default, bounds
    the git calls; when it runs out no plan is listed.
    """
    budget = Deadline(GIT_TIMEOUT) if deadline is None else deadline
    diff = ("diff", "--name-only", "--relative", "--diff-filter=d", "-z", since)
    changed = _git_lines(root, budget, *diff)
    if changed is None:
        return [] if budget.ran_out else all_plans(root, globs)
    fresh = _git_lines(root, budget, "ls-files", "-o", "--exclude-standard", "-z")
    return sorted(
        path
        for path in {*changed, *(fresh or [])}
        if matches(path, globs) and (root / path).is_file()
    )


def all_plans(root: Path, globs: tuple[str, ...]) -> list[str]:
    """List every plan, tracked or untracked, sorted."""
    if run_git(root, "rev-parse", "--is-inside-work-tree") is None:
        files = sorted(
            p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()
        )
    else:
        files = listed_files(root)
    return [path for path in files if matches(path, globs)]


def _blob_at(root: Path, since: str, path: str, deadline: Deadline) -> bytes | None:
    budget = Deadline(max(deadline.left(), TEXT_FLOOR))
    return run_git(root, "show", f"{since}:./{path}", deadline=budget)


def _terminal_status(text: str) -> str | None:
    """Read a terminal status only from a leading mapping of plain one-line values.

    Agent Practice Docs writes ``Status:`` and ``Last verified:``, so keys ignore case.
    """
    opener, _, rest = text.replace("\r\n", "\n").partition("\n")
    if opener != "---":
        return None
    lines = rest.split("\n")
    entries: dict[str, str] = {}
    for index, line in enumerate(lines):
        if line == "---":
            following = next((line for line in lines[index + 1 :] if line.strip()), "")
            status = entries.get("status")
            return (
                status if following != "---" and status in TERMINAL_STATUSES else None
            )
        if METADATA_COMMENT_OR_BLANK.fullmatch(line):
            continue
        match = METADATA_ENTRY.fullmatch(line)
        if match is None or match[1].lower() in entries:
            return None
        entries[match[1].lower()] = match[2].rstrip(" ")
    return None


def _skip_status(text: str, base: bytes | None) -> str | None:
    status = _terminal_status(text)
    if status is None or not base:
        return None
    try:
        old = base.decode("utf-8")
    except UnicodeDecodeError:
        return None
    current = raw_sections(text, IMPACT_SECTIONS)
    return (
        status
        if current is not None and current == raw_sections(old, IMPACT_SECTIONS)
        else None
    )


def _approval_lines(text: str) -> set[str]:
    return {line.strip() for _, line in unfenced(text) if APPROVAL_LINE.match(line)}


def _plan_findings_for(
    root: Path,
    cfg: Config,
    path: str,
    base_blob: Callable[[str], bytes | None],
    overseer: str | None,
    view: RepoView,
) -> list[Finding]:
    """The plan's problems, and a warning for each approval line it
    has that it did not have in its base text."""
    plan = root / path
    try:
        raw = plan.read_bytes().decode("utf-8")
    except (UnicodeDecodeError, OSError):
        return [Finding("plan", path, "plan is not readable text", "fail")]
    blob = base_blob(path)
    skip = _skip_status(raw, blob)
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    found = [
        Finding("plan", path, p, "fail")
        for p in lint_plan(
            text,
            root,
            plan.parent,
            new_modules=cfg.plan_new_modules,
            overseer=overseer,
            view=view,
            skip_impact=skip is not None,
        )
    ]
    if skip is not None:
        detail = (
            f"{skip} plan: test impact and module budgets skipped because "
            "Units and Module budgets match the comparison commit"
        )
        found.append(Finding("plan", path, detail, "warn"))
    added = _approval_lines(text) - _approval_lines(
        (blob or b"").decode("utf-8", errors="replace")
    )
    found += [
        Finding("plan-approval", path, f"approval added or changed: {line}", "warn")
        for line in sorted(added)
    ]
    return found


def _selected(root: Path, cfg: Config, base: BranchBase) -> tuple[list[str], str, str]:
    """The plans to lint, their comparison commit, and the note.

    Without a merge base the plans changed since ``HEAD`` are linted, under
    what is left of the same budget, not a fresh one.
    """
    if base.found is None:
        since, note = "HEAD", NO_BASE_NOTE
    else:
        name, since = base.found
        note = f"plan-lint: linted plans changed since {since[:7]} ({name})"
    if not base.deadline.ran_out:
        paths = changed_plans(root, cfg.plan_globs, since, base.deadline)
        if not base.deadline.ran_out:
            return paths, since, note
    return [], "HEAD", OUT_OF_TIME_NOTE


def plan_findings(
    root: Path,
    cfg: Config,
    base: BranchBase | None,
    grants: Mapping[str, str] | None = None,
    app_root: Path | None = None,
) -> tuple[list[Finding], str | None]:
    """Findings for the changed plans, and a note saying which base was used.

    Plans changed in the tree, or committed on the branch since ``base``, the
    merge base with the base branch (owner decision 50), are linted, and an
    approval line counts as added when that merge base lacks it. ``base``
    None lints every plan against ``HEAD`` and gives no note. With no base
    branch only plans changed since ``HEAD`` are linted. When git is slow
    none are: a ``plan`` warning and the note say so, so it never reads as
    a pass. ``app_root``, ``root`` by default, is the checkout the plans'
    module budgets and test impact are measured in. Raises ``OSError`` when
    git is not installed.
    """
    if shutil.which("git") is None:
        raise OSError("git is not installed or not on PATH")
    if base is None:
        deadline, note = Deadline(GIT_SECONDS), None
        paths, since = all_plans(root, cfg.plan_globs), "HEAD"
    else:
        deadline = base.deadline
        paths, since, note = _selected(root, cfg, base)

    def base_blob(path: str) -> bytes | None:
        return _blob_at(root, since, path, deadline)

    scopes = grants or {}
    view = RepoView(root if app_root is None else app_root, cfg)
    found = [
        f
        for path in paths
        for f in _plan_findings_for(
            root, cfg, path, base_blob, scopes.get(f"plan-budget:{path}"), view
        )
    ]
    if note == OUT_OF_TIME_NOTE:
        detail = OUT_OF_TIME_NOTE.removeprefix("plan-lint: ")
        found.append(Finding("plan", "plan-lint", detail, "warn"))
    return found, note
