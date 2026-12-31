"""Check Agent Ops exact grants against this checkout at the point of use."""

from __future__ import annotations

import ast
import datetime
import hashlib
import re
import tomllib
from dataclasses import dataclass, fields, replace
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.files import matches
from agent_practice_sprawl.lines import count_lines
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.readers.gitcalls import run_git
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Config, Exception_, Module

_TERMS = re.compile(
    r"exact:([\w@./:+-]+) parent=([0-9a-f]{40}) charter=([^\s]+)@([0-9a-f]{40}) "
    r"importers=([\w@.,/+-]+) review_by=(\d{4}-\d\d-\d\d) candidate=([0-9a-f]{64})=([\w.-]+)"
)


@dataclass(frozen=True)
class _Check:
    app: Path
    old: Config
    new: Config
    paths: frozenset[str]
    parent: str
    approved: set[str]
    review: datetime.date


def _imports(path: Path, name: str) -> bool:
    tree = ast.parse(path.read_bytes())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(x.name == name for x in node.names):
            return True
        if (
            isinstance(node, ast.ImportFrom)
            and not node.level
            and (
                node.module == name
                or any(f"{node.module}.{x.name}" == name for x in node.names)
            )
        ):
            return True
    return False


def _exception(c: _Check, before: Module, after: Module, key: str) -> bool:
    if replace(after, exceptions=before.exceptions) != before:
        return False
    entries = [
        e for e in after.exceptions if key in (e.import_, f"{e.import_}.expires")
    ]
    if len(entries) != 1:
        return False
    entry = entries[0]
    if not _only_exception_change(before, after, entry, key):
        return False
    if not datetime.date.today() <= entry.expires <= c.review:
        return False
    return _exact_importers(c, before, entry)


def _only_exception_change(
    before: Module, after: Module, entry: Exception_, key: str
) -> bool:
    old = [e for e in before.exceptions if e.import_ == entry.import_]
    if old:
        if (
            len(old) != 1
            or key != f"{entry.import_}.expires"
            or entry.expires <= old[0].expires
        ):
            return False
        if replace(entry, expires=old[0].expires) != old[0]:
            return False
    elif key != entry.import_:
        return False
    return tuple(e for e in after.exceptions if e != entry) == tuple(
        e for e in before.exceptions if e not in old
    )


def _exact_importers(c: _Check, before: Module, entry: Exception_) -> bool:
    files = {p for p in c.paths if matches(p, before.paths)}
    if not c.approved <= files:
        return False
    if entry.from_ and {p for p in files if matches(p, (entry.from_,))} != c.approved:
        return False
    python = {p for p in files if p.endswith((".py", ".pyi"))}
    if any((c.app / p).resolve() != c.app.resolve() / p for p in python):
        return False
    return {p for p in python if _imports(c.app / p, entry.import_)} == c.approved


def _same(a: Config, b: Config) -> bool:
    return all(getattr(a, field.name) == getattr(b, field.name) for field in fields(a))


def _allowed(c: _Check, key: str, state: Path) -> tuple[str, ...]:
    if key == "growth.tests":
        return (key,) if _tests_growth(c) else ()
    if m := re.fullmatch(r"module\.([\w.-]+)\.exceptions\.(.+)", key):
        return (key,) if _module_exception(c, m[1], m[2]) else ()
    m = re.fullmatch(r"module\.([\w.-]+)\.(?:budget_lines|paths)", key)
    known = {x.name for x in c.old.modules}
    if not m or m[1] in {"tests", "unassigned", *known}:
        return ()
    # Only an in-repo charter pins the test files at the reviewed parent.
    if state.resolve() != c.app.resolve() or not _tests_child(c, m[1]):
        return ()
    if "tests" in known:
        child = next(x for x in c.new.modules if x.name == m[1])
        lines = sum(count_lines(c.app, sorted(c.approved)).values())
        if child.budget_lines <= (115 * lines + 99) // 100:
            return key, "module.tests.split"
    return (key,)


def _tests_growth(c: _Check) -> bool:
    return (
        _same(replace(c.new, tests=c.old.tests), c.old)
        and set(c.old.tests) < set(c.new.tests)
        and {
            p
            for p in c.paths
            if matches(p, c.new.tests) and not matches(p, c.old.tests)
        }
        == c.approved
    )


def _module_exception(c: _Check, name: str, key: str) -> bool:
    prior = {x.name: x for x in c.old.modules}
    current = {x.name: x for x in c.new.modules}
    if name not in prior or name not in current:
        return False
    restored = tuple(prior[name] if x.name == name else x for x in c.new.modules)
    return _same(replace(c.new, modules=restored), c.old) and _exception(
        c, prior[name], current[name], key
    )


def _tests_child(c: _Check, name: str) -> bool:
    children = [x for x in c.new.modules if x.name == name]
    if len(children) != 1 or children[0].external or children[0].exceptions:
        return False
    child = children[0]
    if any(
        (
            child.capabilities,
            child.may_import,
            child.public,
            child.consumers,
            child.owns_writes,
            child.cycles_allowed,
            child.entry,
            child.parent,
            child.layer,
            child.max_fan_in,
            child.max_fan_out,
        )
    ):
        return False
    if not _same(
        replace(c.new, modules=tuple(x for x in c.new.modules if x != child)), c.old
    ):
        return False
    return _tests_coverage(c, child)


def _already_claimed(c: _Check) -> bool:
    return any(
        matches(p, module.paths + module.tests)
        for module in c.old.modules
        if module.name != "tests"
        for p in c.approved
    )


def _tests_coverage(c: _Check, child: Module) -> bool:
    tracked = run_git(c.app, "ls-tree", "-r", "-z", "--name-only", c.parent, ".")
    if not tracked or not c.approved.issubset(tracked.decode().split("\0")):
        return False
    if _already_claimed(c):
        return False
    globs = child.paths + child.tests
    tests = c.old.tests + tuple(
        g
        for x in c.old.modules
        for g in x.tests + (x.paths if x.name == "tests" else ())
    )
    if not globs or any(not _test_glob(g, tests, c.approved) for g in globs):
        return False
    return {p for p in c.paths if matches(p, globs)} == c.approved and all(
        matches(p, tests) for p in c.approved
    )


def _test_glob(g: str, tests: tuple[str, ...], approved: set[str]) -> bool:
    return (
        g in tests
        or any(t.endswith("/**") and g.startswith(t[:-2]) for t in tests)
        or (g in approved and matches(g, tests))
    )


def _charters(
    state: Path, parent: str, path: str, blob: str, digest: str
) -> tuple[bytes, bytes] | None:
    prefix = run_git(state, "rev-parse", "--show-prefix")
    if prefix is None or prefix.decode().rstrip("\n") + CONFIG != path:
        return None
    if run_git(state, "merge-base", "--is-ancestor", parent, "HEAD") is None:
        return None
    if (
        run_git(state, "rev-parse", "--verify", f"{parent}:{path}")
        != (blob + "\n").encode()
    ):
        return None
    base = run_git(state, "cat-file", "blob", blob)
    head = run_git(state, "show", f"HEAD:{path}")
    config = state / CONFIG
    if config.is_symlink():
        return None
    data = config.read_bytes()
    if (
        not base
        or not head
        or tomllib.loads(head.decode()) != tomllib.loads(base.decode())
        or hashlib.sha256(data).hexdigest() != digest
    ):
        return None
    return base, data


def _inventory(app: Path, listed: list[str]) -> tuple[frozenset[str], set[str]] | None:
    inventory = run_git(app, "ls-files", "-co", "--exclude-standard", "-z")
    if not inventory:
        return None
    paths = frozenset(
        p for p in inventory.decode().split("\0") if p and (app / p).is_file()
    )
    approved = set(listed)
    if not approved <= paths or any(
        (app / p).resolve() != app.resolve() / p for p in approved
    ):
        return None
    return paths, approved


def validated(line: str, app: Path, state: Path) -> str:
    """Return scoped keys or nothing. Never propagate a stale grant as a raw key."""
    match = _TERMS.fullmatch(line)
    if not match:
        return ""
    key, parent, path, blob, files, date, digest, division = match.groups()
    try:
        review = datetime.date.fromisoformat(date)
        if not 0 <= (review - datetime.date.today()).days <= 90:
            return ""
        listed = files.split(",")
        if listed != sorted(set(listed)) or any(
            not p or PurePosixPath(p).is_absolute() or ".." in PurePosixPath(p).parts
            for p in listed
        ):
            return ""
        charters = _charters(state, parent, path, blob, digest)
        if charters is None:
            return ""
        base, data = charters
        inventory = _inventory(app, listed)
        if inventory is None:
            return ""
        paths, approved = inventory
        check = _Check(
            app,
            parse_config(base.decode()),
            parse_config(data.decode()),
            paths,
            parent,
            approved,
            review,
        )
        return "\n".join(
            f"limit-weakening:{k}={division}" for k in _allowed(check, key, state)
        )
    except (ConfigError, ValueError, OSError, SyntaxError, RuntimeError):
        return ""
