"""Measure the size of a repo's history with ``git-sizer``, which only reads it."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.jsonshape import is_object
from agent_practice_sprawl.portfolio.tools.repo_git import lazy_fetch_off
from agent_practice_sprawl.readers.tool_result import ToolResult, parse_output
from agent_practice_sprawl.readers.tools import run_tool

if TYPE_CHECKING:
    from agent_practice_sprawl.portfolio.tools.repos import Repo


GIT_SIZER_ENV: Final = "AGENT_PRACTICE_SPRAWL_GIT_SIZER"


GIT_SIZER_VERSION: Final = "1.5.0"


GIT_SIZER_DEFAULT: Final = (
    "mise",
    "x",
    f"aqua:github/git-sizer@{GIT_SIZER_VERSION}",
    "--",
    "git-sizer",
)


GIT_SIZER_TIMEOUT: Final = 120.0


GIT_SIZER_ARGS: Final = ("--json", "--json-version=2", "--no-progress")
"""``--json-version=2`` is needed: the default (version 1) has no level of concern."""


SIZE_ITEMS: Final = ("uniqueCommitSize", "uniqueTreeSize", "uniqueBlobSize")


UNPARSEABLE_SIZER: Final = "git-sizer: unparseable output"


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _parse_sizer(text: str) -> dict[str, object]:
    """Total object size and the highest level of concern from ``--json-version=2``.

    Version 2 is one flat object keyed by item name; each item has ``value``
    and ``levelOfConcern``. Raises ``ValueError`` for any other shape.
    """
    data: object = json.loads(text)
    if not is_object(data):
        raise ValueError("git-sizer output is not an object")
    items = {k: v for k, v in data.items() if is_object(v)}
    sizes = [_number(items.get(name, {}).get("value")) for name in SIZE_ITEMS]
    concerns = [_number(v.get("levelOfConcern")) for v in items.values()]
    known = [c for c in concerns if c is not None]
    if None in sizes or not known:
        raise ValueError("git-sizer output lacks sizes or levels of concern")
    return {
        "size_bytes": sum(int(s) for s in sizes if s is not None),
        "max_concern": max(known),
    }


def history_size(repo: Repo) -> dict[str, object] | ToolResult:
    """Run ``git-sizer`` (pinned 1.5.0, through mise) and return ``size_bytes`` and ``max_concern``.

    ``size_bytes`` is the sum of the three unique sizes: ``uniqueCommitSize``,
    ``uniqueTreeSize`` and ``uniqueBlobSize``. ``max_concern`` is the maximum
    ``levelOfConcern`` across all items; git-sizer shows that as stars, one per
    unit. A missing or failing tool gives a ``ToolResult``.
    """
    with lazy_fetch_off():
        result = run_tool(
            GIT_SIZER_ENV,
            GIT_SIZER_DEFAULT,
            GIT_SIZER_ARGS,
            repo.path,
            GIT_SIZER_TIMEOUT,
        )
    return parse_output(result, _parse_sizer, UNPARSEABLE_SIZER)
