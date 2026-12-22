"""Map changed paths to test globs, or to one full-suite fallback."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.files import matches
from agent_practice_sprawl.lines import (
    TESTS_MODULE,
    UNASSIGNED,
    module_of,
    module_of_test,
)
from agent_practice_sprawl.names import CONFIG

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.config import Config, Module

Mode = Literal["full", "selected"]
FULL: Final = "full"
SELECTED: Final = "selected"


@dataclass(frozen=True)
class Selection:
    """A full-suite fallback, or the test globs of the changed modules and one hop of consumers."""

    mode: Mode
    reason: str
    tests: tuple[str, ...]
    modules: tuple[str, ...]


def _normalize(path: str) -> str:
    text = path.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text


def _full(reason: str) -> Selection:
    return Selection(FULL, reason, (), ())


def _claim(cfg: Config, path: str) -> str | None:
    """Return the module for ``path``, or None when it is untested and unclaimed."""
    owner = module_of(cfg, path)
    if owner not in (UNASSIGNED, TESTS_MODULE):
        return owner
    name = module_of_test(cfg, path) or UNASSIGNED
    if owner == UNASSIGNED and name in (UNASSIGNED, TESTS_MODULE):
        return None if matches(path, cfg.untested) else UNASSIGNED
    return name


def _modules(cfg: Config, paths: Sequence[str]) -> list[str] | Selection:
    """Modules touched by ``paths``, in first-seen order, or an unmapped-path fallback."""
    index = {module.name for module in cfg.modules}
    seen: list[str] = []
    for path in paths:
        name = _claim(cfg, path)
        if name is None:
            continue
        if name == UNASSIGNED or name not in index:
            return _full(f"unmapped path: {path}")
        if name not in seen:
            seen.append(name)
    return seen


def _without_tests(index: dict[str, Module], names: Sequence[str]) -> str | None:
    for name in names:
        module = index.get(name)
        if module is None or not module.tests:
            return name
    return None


def select(cfg: Config, paths: Sequence[str]) -> Selection:
    """Select test globs for ``paths``, or the full suite when a charter cannot.

    A path that no module claims and ``[growth] untested`` matches selects
    nothing. A changed ``agent-practice-sprawl.toml``, any other unclaimed path,
    or a selected module with no ``tests`` glob each return mode ``full``.
    The manifest wins when it is one of the paths. Consumers of consumers are
    not included. A changed module with no tests is reported before a consumer.
    """
    normalized = tuple(
        dict.fromkeys(text for path in paths if (text := _normalize(path)))
    )
    if CONFIG in normalized:
        return _full(f"changed {CONFIG}")
    changed = _modules(cfg, normalized)
    if isinstance(changed, Selection):
        return changed
    index = {module.name: module for module in cfg.modules}
    selected = list(changed)
    for name in changed:
        for consumer in index[name].consumers or ():
            if consumer not in selected:
                selected.append(consumer)
    if (missing := _without_tests(index, selected)) is not None:
        return _full(f"module without tests: {missing}")
    globs: list[str] = []
    for name in selected:
        for pattern in index[name].tests:
            if pattern not in globs:
                globs.append(pattern)
    return Selection(SELECTED, "", tuple(globs), tuple(selected))
