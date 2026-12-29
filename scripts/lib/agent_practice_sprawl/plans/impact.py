"""Test impact of a plan's units: tests in other modules, and test modules at their cap.

A unit that changes a source module can break any test file that imports it.
When that test file belongs to a test module the unit does not list, the unit
cannot edit it, so the plan must name that module or run the file in the
unit's check. The imports are read with ``ast``; only Python counts.
"""

from __future__ import annotations

import ast
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from agent_practice_sprawl.config import load_config
from agent_practice_sprawl.files import is_source, matches
from agent_practice_sprawl.lines import is_test_module, module_of, module_of_test
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.plans.markdown import find_section
from agent_practice_sprawl.plans.modules import (
    MODULE_BUDGETS_HEADING,
    budget_rows,
    git_files,
    measured_lines,
    module_budget_problems,
    plan_units,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.plans.markdown import Section
    from agent_practice_sprawl.plans.modules import Unit


def _dotted_names(root: Path, cfg: Config, path: str) -> Iterator[str]:
    """The names ``path`` imports as: from its top package, and from each python root.

    A file in no package and under no python root has no name, so a loose
    ``cli.py`` never takes the imports of another module of that name.
    """
    pure = PurePosixPath(path).with_suffix("")
    parts = list(pure.parts if pure.name != "__init__" else pure.parent.parts)
    folder = PurePosixPath(path).parent
    depth = 0 if pure.name == "__init__" else 1
    while folder.parts and (root / folder / "__init__.py").is_file():
        depth += 1
        folder = folder.parent
    if parts and depth > (pure.name != "__init__"):
        yield ".".join(parts[-depth:])
    for base in cfg.python_roots:
        if pure.is_relative_to(base):
            rest = pure.relative_to(base).parts
            rest = rest[:-1] if rest and rest[-1] == "__init__" else rest
            if rest:
                yield ".".join(rest)


def _source_index(root: Path, cfg: Config, listed: Sequence[str]) -> dict[str, str]:
    """Map each importable name of a measured Python source file to its module."""
    index: dict[str, str] = {}
    clashing: set[str] = set()
    for path in listed:
        if path.endswith(".py") and is_source(path, cfg):
            module = module_of(cfg, path)
            for name in _dotted_names(root, cfg, path):
                if index.setdefault(name, module) != module:
                    clashing.add(name)
    return {name: module for name, module in index.items() if name not in clashing}


def _imported(text: str) -> Iterator[str]:
    """Every absolute module name an import statement names, ``from`` targets included."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module
            yield from (f"{node.module}.{alias.name}" for alias in node.names)


def _resolve(name: str, index: Mapping[str, str]) -> str | None:
    """The module of the longest indexed prefix of ``name``."""
    parts = name.split(".")
    for end in range(len(parts), 0, -1):
        if (found := index.get(".".join(parts[:end]))) is not None:
            return found
    return None


def imports_of_tests(
    root: Path, cfg: Config, listed: Sequence[str]
) -> dict[str, tuple[str, frozenset[str]]]:
    """Map each Python test file to its test module and the source modules it imports."""
    index = _source_index(root, cfg, listed)
    found: dict[str, tuple[str, frozenset[str]]] = {}
    for path in listed:
        if not path.endswith(".py") or not matches(path, cfg.tests):
            continue
        owner = module_of_test(cfg, path)
        if owner is None:
            continue
        text = (root / path).read_text(encoding="utf-8", errors="replace")
        modules = {_resolve(name, index) for name in _imported(text)}
        found[path] = (owner, frozenset(m for m in modules if m is not None))
    return found


def _runs(check: str, path: str) -> bool:
    """True when a word of the check cell is ``path``, alone or with a ``::`` test id."""
    return any(
        word == path or word.startswith(f"{path}::")
        for word in (w.strip("`'\"") for w in check.split())
    )


def cross_module_test_problems(
    units: Sequence[Unit], imports: Mapping[str, tuple[str, frozenset[str]]]
) -> list[str]:
    """One problem per unit and test module whose files import what the unit
    changes, when the unit neither lists that test module nor runs the files."""
    problems: list[str] = []
    for unit in units:
        changed = {m for m in unit.modules if not is_test_module(m)}
        missed: dict[str, list[str]] = {}
        for path, (owner, modules) in sorted(imports.items()):
            if (
                owner in unit.modules
                or _runs(unit.check, path)
                or not changed & modules
            ):
                continue
            missed.setdefault(owner, []).append(path)
        problems += [
            f"unit {unit.id} changes modules that {', '.join(paths)} ({owner}) "
            f"import; list {owner} in its modules or run those tests in its check"
            for owner, paths in sorted(missed.items())
        ]
    return problems


def named_test_modules(units: Sequence[Unit]) -> set[str]:
    return {m for unit in units for m in unit.modules if is_test_module(m)}


def full_test_module_problems(
    units: Sequence[Unit],
    budgets: Mapping[str, int],
    measured: Mapping[str, int],
    rows: set[str],
) -> list[str]:
    """Problems for test modules a unit lists that are at their cap with no budget row."""
    problems: list[str] = []
    for name in sorted(named_test_modules(units)):
        budget = budgets.get(name)
        lines = measured.get(name, 0)
        if budget is None or name in rows or lines < budget:
            continue
        who = ", ".join(u.id for u in units if name in u.modules)
        problems.append(
            f"test module {name} is at its cap ({lines} of {budget} lines) and "
            f'unit {who} writes it; give it a "## Module budgets" row'
        )
    return problems


class RepoView:
    """The app checkout ``check`` measures, read at most once per plan-lint run.

    In sidecar mode the plans and config live in the state checkout, but the
    code they budget is in the app checkout, so the view reads that one.
    """

    def __init__(self, root: Path, cfg: Config | None = None) -> None:
        """``cfg`` None reads ``root``'s config when a plan first needs it."""
        self.root: Path = root
        self._cfg: Config | None = cfg
        self._listed: list[str] | None = None
        self._imports: dict[str, tuple[str, frozenset[str]]] | None = None

    def config(self) -> Config:
        if self._cfg is None:
            self._cfg = load_config(self.root)
        return self._cfg

    def listed(self) -> list[str] | None:
        if self._listed is None:
            self._listed = git_files(self.root)
        return self._listed

    def test_imports(
        self, listed: Sequence[str]
    ) -> dict[str, tuple[str, frozenset[str]]]:
        if self._imports is None:
            self._imports = imports_of_tests(self.root, self.config(), listed)
        return self._imports


def plan_module_problems(
    sections: Sequence[Section], view: RepoView | None
) -> list[str]:
    """The ``## Module budgets`` and test-impact problems of a plan.

    ``view`` is None when there is no ``agent-practice-sprawl.toml``. Both
    checks need it and git. Without a ``## Units`` table there is nothing to
    check, and a ``## Module budgets`` table is a problem. When git cannot list
    the files, a ``## Module budgets`` table is a problem; test impact is skipped.
    """
    table = find_section(sections, MODULE_BUDGETS_HEADING)
    units = plan_units(find_section(sections, "Units"))
    if table is None and not units:
        return []
    if view is None:
        return (
            [] if table is None else [f'"## {MODULE_BUDGETS_HEADING}" needs {CONFIG}']
        )
    if not units:
        return [f'"## {MODULE_BUDGETS_HEADING}" needs a "## Units" table']
    listed = view.listed()
    if listed is None:
        unchecked = f"git could not list the files of {view.root}, so module budgets were not checked"
        return [] if table is None else [unchecked]
    rows, problems = ([], []) if table is None else budget_rows(table)
    cfg = view.config()
    budgets = {module.name: module.budget_lines for module in cfg.modules}
    with_rows = {row.module for row in rows}
    names = with_rows | named_test_modules(units)
    measured = measured_lines(view.root, cfg, names, listed)
    problems += module_budget_problems(rows, units, budgets, measured)
    problems += full_test_module_problems(units, budgets, measured, with_rows)
    imports = view.test_imports(listed)
    return problems + cross_module_test_problems(units, imports)
