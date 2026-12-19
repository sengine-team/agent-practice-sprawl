"""Deterministic net-negative module split verification for anti-auto-growth guardrails."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.gitcalls import run_git

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config, Module

UNASSIGNED: Final = "unassigned"
TESTS_MODULE: Final = "tests"
MAX_LISTED: Final = 5
SIBLING_FIELDS: Final = frozenset({"consumers", "may_import"})
GLOB_META: Final = "*?["


@dataclass(frozen=True)
class Weakening:
    """One limit, cap, charter, exception or baseline entry weakened vs HEAD."""

    identity: str
    before: str
    after: str


@dataclass(frozen=True)
class ModuleSplit:
    """One candidate module split evaluated against HEAD."""

    parent: str
    children: tuple[tuple[str, int], ...]
    before_budget: int
    after_budget: int
    verified: bool
    reasons: tuple[str, ...] = ()

    @property
    def delta(self) -> int:
        return self.after_budget - self.before_budget


@dataclass(frozen=True)
class RepoFiles:
    """Tracked and current source/test paths used to verify split coverage."""

    cur_source: tuple[str, ...]
    cur_test: tuple[str, ...]
    head_unassigned: frozenset[str]


@dataclass
class _SplitEnv:
    head: Config
    cur: Config
    files: RepoFiles | None
    new_unassigned: list[str]
    out: list[Weakening]
    reported_dropped: set[str] = field(default_factory=set)
    verified: list[ModuleSplit] = field(default_factory=list)
    blocked: list[ModuleSplit] = field(default_factory=list)

    def weaken(self, ident: str, before: str, after: str) -> None:
        self.out.append(Weakening(ident, before, after))


def _matches(path: str, globs: Sequence[str]) -> bool:
    posix = PurePosixPath(path)
    return any(posix.full_match(glob) for glob in globs)


def _is_source(path: str, cfg: Config) -> bool:
    docs = path.startswith("docs/") and not any(
        g.startswith("docs/") for g in cfg.source
    )
    excl = (*cfg.tests, *cfg.generated, *cfg.vendor)
    return _matches(path, cfg.source) and not _matches(path, excl) and not docs


def _module_of(cfg: Config, path: str) -> str:
    return next((m.name for m in cfg.modules if _matches(path, m.paths)), UNASSIGNED)


def _module_of_test(cfg: Config, path: str) -> str | None:
    found = next((m.name for m in cfg.modules if _matches(path, m.tests)), None)
    if found is not None:
        return found
    return TESTS_MODULE if any(m.name == TESTS_MODULE for m in cfg.modules) else None


def _short_list(items: Sequence[str]) -> str:
    shown, extra = ", ".join(items[:MAX_LISTED]), len(items) - MAX_LISTED
    return f"{shown} and {extra} more" if extra > 0 else shown


def _decode_z(raw: bytes | None) -> list[str]:
    if not raw:
        return []
    return [part.decode("utf-8", errors="replace") for part in raw.split(b"\0") if part]


def collect_repo_files(root: Path, head: Config, cur: Config) -> RepoFiles | None:
    """Read current and HEAD file inventories for path-drop and unassigned checks."""
    cur_out = run_git(root, "ls-files", "-co", "--exclude-standard", "-z")
    if cur_out is None:
        return None
    listed = sorted({p for p in _decode_z(cur_out) if (root / p).is_file()})
    cur_src = tuple(p for p in listed if _is_source(p, cur) or _is_source(p, head))
    cur_tst = tuple(
        p for p in listed if _matches(p, cur.tests) or _matches(p, head.tests)
    )
    head_ls = _decode_z(run_git(root, "ls-tree", "-r", "--name-only", "-z", "HEAD"))
    head_un = frozenset(
        p for p in head_ls if _is_source(p, head) and _module_of(head, p) == UNASSIGNED
    )
    return RepoFiles(cur_src, cur_tst, head_un)


def _has_meta(text: str) -> bool:
    return any(ch in text for ch in GLOB_META)


def _covered_recursive(child: str, parent: str) -> bool:
    p_dir, sep, p_tail = parent.partition("/**/")
    if (
        not sep
        or _has_meta(p_dir)
        or "/" in p_tail
        or not child.startswith(f"{p_dir}/")
    ):
        return False
    suffix = p_tail[1:]
    return child.endswith(f"/{p_tail}") or (
        p_tail.startswith("*") and not _has_meta(suffix) and child.endswith(suffix)
    )


def glob_covered_by(child: str, parent: str) -> bool:
    """Return True only when every path matching ``child`` must match ``parent``."""
    if (
        not child
        or not parent
        or ".." in PurePosixPath(child).parts
        or ".." in PurePosixPath(parent).parts
    ):
        return False
    if child == parent or parent == "**":
        return True
    if parent.endswith("/**"):
        prefix = parent[:-2]
        return child.startswith(prefix) and len(child) > len(prefix)
    return (
        PurePosixPath(child).full_match(parent)
        if not _has_meta(child)
        else _covered_recursive(child, parent)
    )


def module_covered_by(child: Module, parent: Module) -> bool:
    """Return True when ``child`` covers the same or narrower paths/tests as ``parent``."""
    if not child.paths and not child.tests:
        return False
    p_ok = all(any(glob_covered_by(g, pg) for pg in parent.paths) for g in child.paths)
    p_tests = (
        (*parent.tests, *parent.paths) if parent.name == TESTS_MODULE else parent.tests
    )
    return p_ok and all(
        any(glob_covered_by(g, pg) for pg in p_tests) for g in child.tests
    )


def _compare_owns_writes(
    pfx: str, before: Sequence[str], after: Sequence[str], out: list[Weakening]
) -> None:
    """Any ``owns_writes`` change: an added claim lets more writes pass, a removed one hides others'."""
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    if added and removed:
        out.append(
            Weakening(f"{pfx}.owns_writes", ", ".join(removed), ", ".join(added))
        )
    elif added:
        out.append(Weakening(f"{pfx}.owns_writes", "none", f"added {', '.join(added)}"))
    elif removed:
        out.append(Weakening(f"{pfx}.owns_writes", ", ".join(removed), "removed"))


def compare_module_charter(
    before: Module,
    after: Module,
    out: list[Weakening],
    *,
    check_budget: bool = True,
    sibling_names: frozenset[str] = frozenset(),
) -> None:
    """Check one module (or split child) for budget or charter weakenings vs ``before``."""
    pfx = f"module.{after.name}"
    if check_budget and after.budget_lines > before.budget_lines:
        out.append(
            Weakening(
                f"{pfx}.budget_lines", str(before.budget_lines), str(after.budget_lines)
            )
        )
    for name in ("capabilities", "consumers", "may_import", "public", "external"):
        old_val: tuple[str, ...] | None = getattr(before, name)
        new_val: tuple[str, ...] | None = getattr(after, name)
        if old_val is None:
            continue
        if new_val is None:
            out.append(Weakening(f"{pfx}.{name}", "restricted", "unrestricted"))
            continue
        allowed = (
            set(old_val) | sibling_names if name in SIBLING_FIELDS else set(old_val)
        )
        if added := sorted(set(new_val) - allowed):
            out.append(Weakening(f"{pfx}.{name}", "none", f"added {', '.join(added)}"))
    old_cycles = {a.module for a in before.cycles_allowed}
    if new_cycles := sorted({a.module for a in after.cycles_allowed} - old_cycles):
        out.append(
            Weakening(f"{pfx}.cycles_allowed", "none", f"added {', '.join(new_cycles)}")
        )
    _compare_owns_writes(pfx, before.owns_writes, after.owns_writes, out)
    old_ex = {(e.import_, e.from_): e.expires for e in before.exceptions}
    for exc in after.exceptions:
        key = (exc.import_, exc.from_)
        if key not in old_ex:
            out.append(Weakening(f"{pfx}.exceptions.{exc.import_}", "none", "added"))
        elif exc.expires > old_ex[key]:
            out.append(
                Weakening(
                    f"{pfx}.exceptions.{exc.import_}.expires",
                    old_ex[key].isoformat(),
                    exc.expires.isoformat(),
                )
            )


def _dropped_files(
    env: _SplitEnv, parent_name: str, targets: frozenset[str] | None
) -> list[str]:
    if env.files is None:
        return []
    src = [
        p
        for p in env.files.cur_source
        if _module_of(env.head, p) == parent_name
        and (
            _module_of(env.cur, p) == UNASSIGNED
            if targets is None
            else _module_of(env.cur, p) not in targets
        )
    ]
    tst = [
        p
        for p in env.files.cur_test
        if _module_of_test(env.head, p) == parent_name
        and (
            parent_name != TESTS_MODULE
            and _module_of_test(env.cur, p) in (None, TESTS_MODULE)
            if targets is None
            else _module_of_test(env.cur, p) not in targets
        )
    ]
    return sorted([*src, *tst])


def _has_claimed_file(cur: Config, files: RepoFiles, name: str) -> bool:
    return any(_module_of(cur, p) == name for p in files.cur_source) or any(
        _module_of_test(cur, t) == name for t in files.cur_test
    )


def _check_split_files(
    env: _SplitEnv,
    parent_name: str,
    added: Sequence[Module],
    names: frozenset[str],
    reasons: list[str],
) -> None:
    if env.files is None:
        return
    if dropped := _dropped_files(env, parent_name, names):
        env.reported_dropped.update(dropped)
        reasons.append(f"dropped files: {_short_list(dropped)}")
        env.weaken(
            f"module.{parent_name}.split",
            "all prior paths covered",
            f"dropped {_short_list(dropped)}",
        )
    for child in added:
        if not _has_claimed_file(env.cur, env.files, child.name):
            reasons.append(f"empty split child {child.name} matches no files")
            env.weaken(
                f"module.{child.name}.paths",
                "non-empty split child",
                "matches no files",
            )
    if env.new_unassigned:
        reasons.append(f"hidden unassigned growth: {_short_list(env.new_unassigned)}")


def _evaluate_split(
    env: _SplitEnv, parent: Module, kept: Module | None, added: Sequence[Module]
) -> ModuleSplit:
    mods = ([kept] if kept is not None else []) + list(added)
    names = frozenset(m.name for m in mods)
    after = sum(m.budget_lines for m in mods)
    reasons: list[str] = []
    if (
        kept is not None
        and (kept.paths != parent.paths or kept.tests != parent.tests)
        and not module_covered_by(kept, parent)
    ):
        reasons.append(f"kept module {kept.name} widened paths outside {parent.name}")
        env.weaken(
            f"module.{kept.name}.paths", "same or narrower", "widened during split"
        )
    if after > parent.budget_lines:
        delta = after - parent.budget_lines
        joined = ", ".join(m.name for m in mods)
        reasons.append(
            f"net-positive budget raise: {after} > {parent.budget_lines} (+{delta})"
        )
        env.weaken(
            f"module.{parent.name}.split",
            f"budget {parent.budget_lines}",
            f"split [{joined}] budget {after} (+{delta})",
        )
    _check_split_files(env, parent.name, added, names, reasons)
    charter_out: list[Weakening] = []
    for child in mods:
        compare_module_charter(
            parent, child, charter_out, check_budget=False, sibling_names=names
        )
    env.out.extend(charter_out)
    reasons.extend(f"{w.identity}: {w.before} -> {w.after}" for w in charter_out)
    return ModuleSplit(
        parent.name,
        tuple((m.name, m.budget_lines) for m in mods),
        parent.budget_lines,
        after,
        not reasons,
        tuple(reasons),
    )


def _partition_added(
    head: Config, cur: Config
) -> tuple[dict[str, list[Module]], list[Module]]:
    head_names = {m.name for m in head.modules}
    by_parent: dict[str, list[Module]] = {}
    unmatched: list[Module] = []
    for mod in cur.modules:
        if mod.name in head_names:
            continue
        parent = next((p for p in head.modules if module_covered_by(mod, p)), None)
        if parent is None:
            unmatched.append(mod)
        else:
            by_parent.setdefault(parent.name, []).append(mod)
    return by_parent, unmatched


def _check_parent(
    env: _SplitEnv, parent: Module, kept: Module | None, added: Sequence[Module]
) -> bool:
    if kept is not None and not added:
        compare_module_charter(parent, kept, env.out)
        if kept.paths == parent.paths and kept.tests == parent.tests:
            return False
        if dropped := _dropped_files(env, parent.name, None):
            env.reported_dropped.update(dropped)
            env.weaken(
                f"module.{parent.name}.paths",
                "covered",
                f"dropped {_short_list(dropped)}",
            )
        return True
    if kept is None and not added:
        env.weaken(f"module.{parent.name}", f"budget {parent.budget_lines}", "removed")
    elif kept is None and len(added) == 1:
        only = added[0]
        reason = f"split requires at least 2 modules (got only {only.name})"
        env.blocked.append(
            ModuleSplit(
                parent.name,
                ((only.name, only.budget_lines),),
                parent.budget_lines,
                only.budget_lines,
                False,
                (reason,),
            )
        )
        env.weaken(
            f"module.{parent.name}.split", f"budget {parent.budget_lines}", reason
        )
    else:
        verdict = _evaluate_split(env, parent, kept, added)
        (env.verified if verdict.verified else env.blocked).append(verdict)
    return True


def _unmatched_steals_prior(env: _SplitEnv, mod: Module) -> bool:
    if env.files is None:
        return False
    return any(
        _module_of(env.cur, p) == mod.name and _module_of(env.head, p) != UNASSIGNED
        for p in env.files.cur_source
    ) or any(
        _module_of_test(env.cur, t) == mod.name
        and _module_of_test(env.head, t) not in (None, TESTS_MODULE)
        for t in env.files.cur_test
    )


def analyze_module_changes(
    head: Config, cur: Config, files: RepoFiles | None, out: list[Weakening]
) -> tuple[tuple[ModuleSplit, ...], tuple[ModuleSplit, ...]]:
    """Compare ``head.modules`` vs ``cur.modules``, verifying net-negative splits."""
    new_un = (
        sorted(
            {p for p in files.cur_source if _module_of(cur, p) == UNASSIGNED}
            - files.head_unassigned
        )
        if files is not None
        else []
    )
    env = _SplitEnv(head, cur, files, new_un, out)
    by_parent, unmatched = _partition_added(head, cur)
    out.extend(
        Weakening(f"module.{m.name}.budget_lines", "none", str(m.budget_lines))
        for m in unmatched
        if m.budget_lines > 0 and _unmatched_steals_prior(env, m)
    )
    cur_by_name = {m.name: m for m in cur.modules}
    changed = bool(unmatched or by_parent)
    for parent in head.modules:
        if _check_parent(
            env, parent, cur_by_name.get(parent.name), by_parent.get(parent.name, ())
        ):
            changed = True
    if changed and (extra := [p for p in new_un if p not in env.reported_dropped]):
        env.weaken(
            "module.unassigned",
            "0 new unassigned",
            f"hidden unassigned growth: {_short_list(extra)}",
        )
    return tuple(env.verified), tuple(env.blocked)


def format_split_note(split: ModuleSplit) -> str:
    """Format one verified split as an INFO diagnostic line."""
    names = ", ".join(name for name, _ in split.children)
    kind = "net-negative" if split.delta < 0 else "budget-preserving"
    delta = f"{split.delta:+d}" if split.delta != 0 else "0"
    return f"module-split {split.parent} -> {names}: verified {kind} split (budget {split.before_budget} -> {split.after_budget}, delta {delta})"
