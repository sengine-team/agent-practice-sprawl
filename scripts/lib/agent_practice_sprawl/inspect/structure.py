"""Sections ``arch-single-impl``, ``arch-passthrough`` and ``arch-middle-man``.

All three are warnings by default (see ``sources.section_severity``).
``abstractions`` and ``passthroughs`` do the finding; this module shapes the
results into section counts and words each finding.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.inspect.abstractions import single_impl
from agent_practice_sprawl.inspect.architecture import (
    MIDDLE_MAN,
    PASSTHROUGH,
    SINGLE_IMPL,
)
from agent_practice_sprawl.inspect.passthrough_files import middle_men, passthroughs
from agent_practice_sprawl.readers.functions import MODULE_SCOPE

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.astgrep import Match
    from agent_practice_sprawl.readers.functions import FunctionMetric


def structure_counts(
    matches: Sequence[Match],
    funcs: Sequence[FunctionMetric],
    cfg: Config,
    sources: Collection[str],
) -> dict[str, dict[str, int]]:
    """The three sections' counts.

    Abstractions are judged over every match, since ``single_impl`` itself
    leaves out the test files. Pass-throughs and middle men are judged only
    in ``sources``, the source files.
    """
    own = [m for m in matches if m.path in sources]
    return {
        SINGLE_IMPL: dict.fromkeys(single_impl(matches, cfg), 1),
        PASSTHROUGH: {
            f"{path}{ID_SEP}{MODULE_SCOPE}": count
            for path, count in passthroughs(own, funcs).items()
        },
        MIDDLE_MAN: dict.fromkeys(middle_men(own, funcs), 1),
    }


def structure_detail(section: str, value: int, was: str) -> str | None:
    """The finding detail for one of the three sections, else ``None``."""
    if section == SINGLE_IMPL:
        return "abstraction with one implementation; inline it, or list it in [architecture] seams"
    if section == PASSTHROUGH:
        return f"{value} functions only forward their arguments (baseline {was}); call the target directly"
    if section == MIDDLE_MAN:
        return "class where at least half the methods only delegate; call the delegate directly"
    return None
