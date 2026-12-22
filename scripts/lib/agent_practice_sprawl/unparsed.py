"""Keep the baseline counts of files the Python smell tools could not parse.

A file a parser left out has no counts this run, so ``improve`` would read its
baseline entries as fixed. These helpers put those entries back, before and
after ``follow_moves`` renames them, and name the extra keys that carry the
skipped files from the source to the report.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.smells import CATALOGUE_PATH, SECTION_PREFIX, load_catalogue
from agent_practice_sprawl.smells_python import (
    COMPLEXIPY,
    PYDOCLINT,
    RUFF,
    UnparsedFiles,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.records import Measurement
    from agent_practice_sprawl.smells import Smell
    from agent_practice_sprawl.smells_common import Counts

UNPARSED_NOTES: Final = "unparsed-notes"
"""Extra key. One line per file a Python parser left out because it could not
parse that file. The source still ran, and ``check`` prints each line as INFO."""
UNPARSED_PATHS: Final = "unparsed-paths"
"""Extra key. Tool name to the paths it left out. Hidden from JSON. ``check``
reads it after renames, because the notes alone are not paths."""
PYTHON_TOOLS: Final = frozenset({RUFF, PYDOCLINT, COMPLEXIPY})


def restore_unparsed(
    counts: Counts,
    skipped: UnparsedFiles,
    baseline: Baseline | None,
    cat: Mapping[str, Smell],
) -> None:
    """Put baseline counts back for a file every Python tool of that smell skipped.

    ``improve`` drops an identity the measurement does not contain. A file
    left out of every tool that feeds a smell would look fixed. When any of
    those tools still measured the file, the measured count stays.
    """
    if baseline is None or not skipped.by_tool:
        return
    for smell in cat.values():
        tools = frozenset(
            source.tool for source in smell.sources if source.tool in PYTHON_TOOLS
        )
        if not tools:
            continue
        section = SECTION_PREFIX + smell.id
        measured = counts.get(section)
        known = baseline.sections.get(section)
        if measured is None or not known:
            continue
        for ident, entry in known.items():
            path = ident.split(ID_SEP, 1)[0]
            if all(path in skipped.by_tool.get(tool, ()) for tool in tools):
                measured.setdefault(ident, entry.value)


def keep_unparsed_after_moves(m: Measurement, moved: Baseline, cfg: Config) -> None:
    """Put skipped-file counts on the identities ``follow_moves`` renamed.

    ``restore_unparsed`` matches the baseline paths it is given. Measure runs
    it before renames, so a file skipped under its new path is still missing
    from the counts. ``improve`` would then drop the renamed entry.
    """
    raw = m.extra.get(UNPARSED_PATHS)
    if not is_object(raw):
        return
    skipped = UnparsedFiles()
    for tool, paths in raw.items():
        if is_list(paths):
            skipped.add(tool, [path for path in paths if isinstance(path, str)])
    if skipped.by_tool:
        restore_unparsed(m.counts, skipped, moved, load_catalogue(CATALOGUE_PATH, cfg))
