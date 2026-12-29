"""Find code copied between repos, and copies that drifted or went stale.

jscpd reads the farm, the copy of each repo's source files at ``HEAD`` that
``farm.build_farm`` writes outside every scanned repo.

Known limit: jscpd pairs a block with its first occurrence only. A second copy
in the same repo as the first can go unreported when only the first one pairs
with another repo. This is not worked around.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.files import strip_extended
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.portfolio.tools.repos import run_git
from agent_practice_sprawl.readers.duplication import (
    JSCPD_DEFAULT,
    JSCPD_ENV,
    MIN_TOKENS,
    REPORT_NAME,
)
from agent_practice_sprawl.readers.tools import ToolResult, failed, parse_text, run_tool

if TYPE_CHECKING:
    from collections.abc import Callable

    from agent_practice_sprawl.portfolio.tools.repos import Repo

CLONE_TIMEOUT: Final = 180.0
MIN_LINES: Final = 15
DRIFT_DAYS: Final = 30
STALE_DAYS: Final = 90
STALE_LINES: Final = 500
NEVER: Final = datetime.fromtimestamp(0, UTC)
UNPARSEABLE: Final = "jscpd: unparseable output"

Fragment = tuple[str, int, int]
"""A farm file path with the first and last line of a copied block."""


@dataclass(frozen=True)
class CloneGroup:
    id: str
    members: tuple[tuple[str, str, int, int], ...]
    """Each member is ``(repo, path, start, end)``."""
    lines: int
    """Total copied lines: the sum over the blocks the files share."""
    fragments: int = 1
    """How many separate blocks the files share; ``members`` shows the first."""


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _fragment(entry: object) -> Fragment | None:
    if not is_object(entry):
        return None
    name, start, end = (
        entry.get("name"),
        _int(entry.get("start")),
        _int(entry.get("end")),
    )
    if not isinstance(name, str) or start is None or end is None:
        return None
    return name, start, end


def parse_pairs(text: str) -> list[tuple[Fragment, Fragment]]:
    """Read the clone pairs from a jscpd JSON report; ``ValueError`` if malformed."""
    data: object = json.loads(text)
    duplicates = data.get("duplicates") if is_object(data) else None
    if not is_list(duplicates):
        raise ValueError("report has no duplicates list")
    pairs: list[tuple[Fragment, Fragment]] = []
    for dup in duplicates:
        if not is_object(dup):
            raise ValueError("clone is not an object")
        first, second = (
            _fragment(dup.get("firstFile")),
            _fragment(dup.get("secondFile")),
        )
        if first is None or second is None:
            raise ValueError("clone has no file range")
        pairs.append((first, second))
    return pairs


def _find(parent: dict[Fragment, Fragment], item: Fragment) -> Fragment:
    while parent[item] != item:
        parent[item] = parent[parent[item]]
        item = parent[item]
    return item


def _overlap(a: Fragment, b: Fragment) -> bool:
    return a[0] == b[0] and a[1] <= b[2] and b[1] <= a[2]


def _components(pairs: list[tuple[Fragment, Fragment]]) -> list[list[Fragment]]:
    """Join pairs that share a fragment, or fragments that overlap in one file."""
    parent: dict[Fragment, Fragment] = {}
    for first, second in pairs:
        parent.setdefault(first, first)
        parent.setdefault(second, second)
        parent[_find(parent, first)] = _find(parent, second)
    ordered = sorted(parent)
    for index, item in enumerate(ordered):
        for other in ordered[index + 1 :]:
            if other[0] != item[0]:
                break
            if _overlap(item, other):
                parent[_find(parent, item)] = _find(parent, other)
    groups: dict[Fragment, list[Fragment]] = {}
    for item in ordered:
        groups.setdefault(_find(parent, item), []).append(item)
    return list(groups.values())


def _merge_by_file(fragments: list[Fragment]) -> list[Fragment]:
    spans: dict[str, tuple[int, int]] = {}
    for name, start, end in fragments:
        low, high = spans.get(name, (start, end))
        spans[name] = (min(low, start), max(high, end))
    return [(name, low, high) for name, (low, high) in sorted(spans.items())]


def _members_of(
    fragments: list[Fragment], index: dict[str, tuple[str, str]]
) -> tuple[tuple[str, str, int, int], ...]:
    return tuple(
        (*index[name], start, end)
        for name, start, end in _merge_by_file(fragments)
        if name in index
    )


def _merged(
    blocks: list[tuple[tuple[str, str, int, int], ...]],
) -> CloneGroup | None:
    """Join blocks that span the same files into one group; ``None`` for one repo."""
    first = blocks[0]
    keys = sorted((repo, path) for repo, path, _, _ in first)
    if len({repo for repo, _ in keys}) < 2:
        return None
    digest = hashlib.sha1(repr(keys).encode(), usedforsecurity=False).hexdigest()
    lines = sum(max(end - start + 1 for _, _, start, end in block) for block in blocks)
    return CloneGroup(id=digest, members=first, lines=lines, fragments=len(blocks))


def _key(name: str) -> str:
    return os.path.normcase(Path(strip_extended(name)).as_posix())


def groups_from_pairs(
    pairs: list[tuple[Fragment, Fragment]], index: dict[str, tuple[str, str]]
) -> list[CloneGroup]:
    """Group the pairs that join two repos; clones inside one repo are dropped.

    One group per set of member files: blocks shared by the same files merge,
    and ``lines`` is the sum of their lines.
    """
    lookup = {_key(path): value for path, value in index.items()}
    across: list[tuple[Fragment, Fragment]] = []
    for first, second in pairs:
        first_k = (_key(first[0]), first[1], first[2])
        second_k = (_key(second[0]), second[1], second[2])
        if (
            first_k[0] in lookup
            and second_k[0] in lookup
            and lookup[first_k[0]][0] != lookup[second_k[0]][0]
        ):
            across.append((first_k, second_k))
    by_files: dict[
        tuple[tuple[str, str], ...], list[tuple[tuple[str, str, int, int], ...]]
    ] = {}
    for component in _components(across):
        block = _members_of(component, lookup)
        files = tuple(sorted((repo, path) for repo, path, _, _ in block))
        by_files.setdefault(files, []).append(block)
    found = (_merged(blocks) for blocks in by_files.values())
    return sorted((group for group in found if group), key=lambda group: group.id)


def cross_repo_groups(
    farm: Path,
    index: dict[str, tuple[str, str]],
    min_lines: int = MIN_LINES,
    timeout: float = CLONE_TIMEOUT,
) -> list[CloneGroup] | ToolResult:
    """Run jscpd over the farm and return the clone groups that span repos.

    A failed run returns its ``ToolResult``. The report goes to a temp folder
    outside the farm and every scanned repo.
    """
    names = sorted({repo for repo, _ in index.values()})
    if not names:
        return []
    with tempfile.TemporaryDirectory(prefix="agent-practice-sprawl-clones-") as tmp:
        args = [
            "--silent",
            "--absolute",
            "--skip-local",
            "--no-gitignore",
            "--reporters",
            "json",
            "--output",
            tmp,
            "--min-tokens",
            str(MIN_TOKENS),
            "--min-lines",
            str(min_lines),
            *(f"./{name}" for name in names),
        ]
        root = farm.resolve()
        result = run_tool(JSCPD_ENV, JSCPD_DEFAULT, args, root, timeout)
        if not result.ok:
            return result
        try:
            text = (Path(tmp) / REPORT_NAME).read_text(encoding="utf-8")
        except FileNotFoundError:
            return failed("jscpd: no report written")
        except (OSError, UnicodeDecodeError):
            return failed(UNPARSEABLE)
    parsed = parse_text(text, parse_pairs, UNPARSEABLE)
    if isinstance(parsed, ToolResult):
        return parsed
    return groups_from_pairs(parsed, index)


def git_last_change(repos: dict[str, Repo]) -> Callable[[str, str], datetime]:
    """Return a reader of the last commit time of ``(repo name, path)`` at ``HEAD``.

    The time is aware UTC. A path with no history, or a failed git call, gives
    the epoch, which counts as untouched.
    """

    def last_change(name: str, path: str) -> datetime:
        repo = repos.get(name)
        if repo is None:
            return NEVER
        result = run_git(("log", "-1", "--format=%ct", "HEAD", "--", path), repo.path)
        stamp = result.stdout.strip()
        if not result.ok or not stamp.isdigit():
            return NEVER
        return datetime.fromtimestamp(int(stamp), UTC)

    return last_change


def _ages(
    group: CloneGroup, last_change: Callable[[str, str], datetime], now: datetime
) -> list[timedelta]:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    return [now - last_change(repo, path) for repo, path, _, _ in group.members]


def drift(
    group: CloneGroup, last_change: Callable[[str, str], datetime], now: datetime
) -> bool:
    """True when one copy changed in the last 30 days and another did not."""
    limit = timedelta(days=DRIFT_DAYS)
    ages = _ages(group, last_change, now)
    return any(age <= limit for age in ages) and any(age > limit for age in ages)


def stale(
    group: CloneGroup, last_change: Callable[[str, str], datetime], now: datetime
) -> bool:
    """True when the group has 500+ lines and one copy is untouched for 90 days."""
    if group.lines < STALE_LINES:
        return False
    limit = timedelta(days=STALE_DAYS)
    return any(age > limit for age in _ages(group, last_change, now))
