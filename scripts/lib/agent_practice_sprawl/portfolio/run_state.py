"""What one portfolio run carries from step to step."""

from __future__ import annotations

import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.portfolio.reuse.helper_scan import Unavailable

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping
    from datetime import datetime
    from pathlib import Path

    from agent_practice_sprawl.portfolio.tools.farm import Farm
    from agent_practice_sprawl.portfolio.tools.repos import Repo

ALL_REPOS: Final = "all repos"
SCANNED_KEYS: Final = (
    "clone_groups",
    "helper_groups",
    "package_candidates",
    "splits",
    "links",
    "history",
    "copied_files",
    "vulnerabilities",
)
"""Snapshot lists whose scan can fail; ``scanned`` says which ran in full."""


@dataclass
class Clock:
    """Wall time spent per tool, in seconds."""

    spent: dict[str, float] = field(default_factory=dict[str, float])

    @contextmanager
    def tool(self, name: str) -> Generator[None]:
        start = time.monotonic()
        try:
            yield
        finally:
            self.spent[name] = self.spent.get(name, 0.0) + time.monotonic() - start

    def as_json(self) -> dict[str, object]:
        return {name: round(seconds, 2) for name, seconds in self.spent.items()}


def cached(
    reader: Callable[[str, str], datetime],
) -> Callable[[str, str], datetime]:
    """Ask git once per file: drift and stale both read every member's age."""
    seen: dict[tuple[str, str], datetime] = {}

    def read(repo: str, path: str) -> datetime:
        key = (repo, path)
        if key not in seen:
            seen[key] = reader(repo, path)
        return seen[key]

    return read


@dataclass
class PortfolioRun:
    """What one scan has gathered so far."""

    named: dict[str, Repo]
    farm_dir: Path
    farm: Farm
    now: datetime
    clock: Clock
    owners: Mapping[Path, str] | None = None
    """Every git folder under the roots, to its repo's stable name."""
    unavailable: list[Unavailable] = field(default_factory=list[Unavailable])
    gone: set[str] = field(default_factory=set[str])
    """Tools found not installed; they are not started again this scan."""
    failed: set[str] = field(default_factory=set[str])
    """Snapshot keys whose scan did not run in full."""

    def missing(self, repo: str, tool: str, error: str, *keys: str) -> None:
        self.unavailable.append(Unavailable(repo, tool, error))
        self.failed.update(keys)

    def scanned(self) -> dict[str, object]:
        return {key: key not in self.failed for key in SCANNED_KEYS}

    def in_farm(self, name: str) -> bool:
        return (self.farm_dir / name).is_dir()


def _is_missing(error: str) -> bool:
    """True when the tool is not installed, so every later repo would fail the same way."""
    return error.endswith(": not found")


def tool_failed(run: PortfolioRun, tool: str, repo: str, error: str, key: str) -> None:
    """Record a failed tool run; a tool that is not installed is noted once, for all repos."""
    if _is_missing(error):
        run.gone.add(tool)
    run.missing(ALL_REPOS if tool in run.gone else repo, tool, error, key)
