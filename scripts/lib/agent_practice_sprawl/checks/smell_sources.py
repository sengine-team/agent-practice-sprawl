"""Sources that count code smells, one per producer."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.checks.model import (
    Outcome,
    SharedInputs,
    Source,
    is_exempt,
    not_exempt,
)
from agent_practice_sprawl.checks.unparsed import (
    UNPARSED_NOTES,
    UNPARSED_PATHS,
    restore_unparsed,
)
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.records import SourceResult
from agent_practice_sprawl.smells import (
    ASTGREP_SOURCE,
    FUNCTIONS_SOURCE,
    PYTHON_SOURCE,
    TS_SOURCE,
    Tally,
    UnparsedFiles,
    astgrep_smells,
    function_smells,
    python_smells,
    ts_smells,
)

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.smells import Smell


def loaded_catalogue(shared: SharedInputs) -> dict[str, Smell]:
    if shared.catalogue is None:
        raise RuntimeError("smell catalogue not loaded")
    return shared.catalogue


def smells_python_source(root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """Python smells from ruff, pydoclint and complexipy, over source and test files."""
    cat = loaded_catalogue(shared)
    files = not_exempt([*shared.files, *shared.test_files], cfg)
    skipped_files = UnparsedFiles()
    found = python_smells(
        root,
        files,
        cat,
        Tally(shared.functions, shared.test_files, cat),
        unparsed=skipped_files,
    )
    if isinstance(found, ToolResult):
        return found
    restore_unparsed(found, skipped_files, shared.baseline, cat)
    shared.smells[PYTHON_SOURCE] = found
    notes = skipped_files.note_lines()
    extra: dict[str, object] = {}
    if notes:
        extra[UNPARSED_NOTES] = notes
    if skipped_files.by_tool:
        extra[UNPARSED_PATHS] = {
            tool: sorted(paths) for tool, paths in sorted(skipped_files.by_tool.items())
        }
    return SourceResult(extra=extra)


def smells_astgrep_source(root: Path, _cfg: Config, shared: SharedInputs) -> Outcome:
    """Smells from the ``astgrep`` source's matches; ast-grep is not run again.

    That scan already leaves out generated and vendored files.
    """
    cat = loaded_catalogue(shared)
    found = astgrep_smells(
        shared.matches,
        cat,
        shared.functions,
        test_files=shared.test_files,
        root=root,
    )
    shared.smells[ASTGREP_SOURCE] = found
    return SourceResult()


def smells_functions_source(root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """too-many-parameters, deep-nesting and file-complexity from lizard's metrics.

    Lizard measures source files only, so test files have none of these.
    """
    cat = loaded_catalogue(shared)
    found = function_smells(shared.functions, cat, root)
    shared.smells[FUNCTIONS_SOURCE] = {
        section: {
            ident: count
            for ident, count in ids.items()
            if not is_exempt(ident.partition(ID_SEP)[0], cfg)
        }
        for section, ids in found.items()
    }
    return SourceResult()


def smells_ts_source(root: Path, cfg: Config, shared: SharedInputs) -> Outcome:
    """TypeScript and JavaScript smells from ESLint, over source and test files."""
    cat = loaded_catalogue(shared)
    files = not_exempt([*shared.files, *shared.test_files], cfg)
    found = ts_smells(root, files, cat, shared.functions, test_files=shared.test_files)
    if isinstance(found, ToolResult):
        return found
    shared.smells[TS_SOURCE] = found
    return SourceResult()


SMELL_SOURCES: Final = (
    Source(PYTHON_SOURCE, "fast", smells_python_source, (), ("lizard",)),
    Source(ASTGREP_SOURCE, "fast", smells_astgrep_source, (), ("astgrep", "lizard")),
    Source(FUNCTIONS_SOURCE, "fast", smells_functions_source, (), ("lizard",)),
    Source(TS_SOURCE, "full", smells_ts_source, (), ("lizard",)),
)
