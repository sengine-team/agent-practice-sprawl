"""Sources that count code smells, one per producer."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.checks.model import SharedInputs, is_exempt, not_exempt
from agent_practice_sprawl.checks.unparsed import (
    UNPARSED_NOTES,
    UNPARSED_PATHS,
    restore_unparsed,
)
from agent_practice_sprawl.records import SourceResult
from agent_practice_sprawl.smells_astgrep import astgrep_smells
from agent_practice_sprawl.smells_combine import (
    ASTGREP_SOURCE,
    FUNCTIONS_SOURCE,
    PYTHON_SOURCE,
    TS_SOURCE,
)
from agent_practice_sprawl.smells_common import function_smells
from agent_practice_sprawl.smells_python import UnparsedFiles, python_smells
from agent_practice_sprawl.smells_ts import ts_smells
from agent_practice_sprawl.tools import ToolResult, failed

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.smells import Smell


def loaded_catalogue(shared: SharedInputs) -> dict[str, Smell] | ToolResult:
    if shared.catalogue is None:
        return failed("smell catalogue not loaded")
    return shared.catalogue


def smells_python_source(
    root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Python smells from ruff, pydoclint and complexipy, over source and test files."""
    cat = loaded_catalogue(shared)
    if isinstance(cat, ToolResult):
        return cat
    files = not_exempt([*shared.files, *shared.test_files], cfg)
    skipped_files = UnparsedFiles()
    found = python_smells(
        root,
        files,
        cat,
        shared.functions or [],
        test_files=shared.test_files,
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
    return SourceResult(counts={}, extra=extra)


def smells_astgrep_source(
    _root: Path, _cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """Smells from the ``astgrep`` source's matches; ast-grep is not run again.

    That scan already leaves out generated and vendored files.
    """
    cat = loaded_catalogue(shared)
    if isinstance(cat, ToolResult):
        return cat
    found = astgrep_smells(
        shared.matches or [],
        cat,
        shared.functions or [],
        test_files=shared.test_files,
    )
    shared.smells[ASTGREP_SOURCE] = found
    return SourceResult(counts={}, extra={})


def smells_functions_source(
    _root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """too-many-parameters, deep-nesting and file-complexity from lizard's metrics.

    Lizard measures source files only, so test files have none of these.
    """
    cat = loaded_catalogue(shared)
    if isinstance(cat, ToolResult):
        return cat
    found = function_smells(shared.functions or [], cat)
    shared.smells[FUNCTIONS_SOURCE] = {
        section: {
            ident: count
            for ident, count in ids.items()
            if not is_exempt(ident.partition(ID_SEP)[0], cfg)
        }
        for section, ids in found.items()
    }
    return SourceResult(counts={}, extra={})


def smells_ts_source(
    root: Path, cfg: Config, shared: SharedInputs
) -> SourceResult | ToolResult:
    """TypeScript and JavaScript smells from ESLint, over source and test files."""
    cat = loaded_catalogue(shared)
    if isinstance(cat, ToolResult):
        return cat
    files = not_exempt([*shared.files, *shared.test_files], cfg)
    found = ts_smells(
        root, files, cat, shared.functions or [], test_files=shared.test_files
    )
    if isinstance(found, ToolResult):
        return found
    shared.smells[TS_SOURCE] = found
    return SourceResult(counts={}, extra={})
