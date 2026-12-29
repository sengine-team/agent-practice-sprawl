"""Python smells from ruff, pydoclint and complexipy.

Every finding is mapped to its smell through ``rule_index``, so the catalogue
alone says which rule belongs to which smell. Each smell reports in its own
section ``smell-<id>``, with the identity ``<path>::<enclosing function>``
(``<module>`` at top level) mapped to a count of findings.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from agent_practice_sprawl.smells.catalogue import SECTION_PREFIX, rule_index
from agent_practice_sprawl.smells.common import Counts, Tally, tool_rules
from agent_practice_sprawl.smells.complexipy import cognitive_smell, scan_complexipy
from agent_practice_sprawl.smells.pydoclint import PYDOCLINT, scan_pydoclint
from agent_practice_sprawl.smells.python_output import UnparsedFiles
from agent_practice_sprawl.smells.ruff import RUFF, scan_ruff

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence
    from pathlib import Path

    from agent_practice_sprawl.readers.functions import FunctionMetric
    from agent_practice_sprawl.smells.entries import Smell


def python_smells(
    root: Path,
    files: Sequence[str],
    cat: dict[str, Smell],
    funcs: Sequence[FunctionMetric],
    *,
    test_files: Collection[str] = (),
    unparsed: UnparsedFiles | None = None,
) -> Counts | ToolResult:
    """Count Python smells in ``files`` (repo-relative) per smell, then identity.

    The result maps ``smell-<id>`` to ``{<path>::<function>: count}``. Every
    smell that is not ``off`` and whose tool ran gets a section, empty when
    nothing was found. A smell that is ``off`` gets none, and a tool whose
    smells are all ``off`` is not run. Comment smells ignore ``test_files``.
    A file ruff marks ``invalid-syntax``, pydoclint marks ``DOC002``, or
    complexipy says it failed to process, is left out of that tool's counts.
    Pass ``unparsed`` to record those files.
    A tool that cannot run, or whose output cannot be read, returns its failed
    ``ToolResult`` and no counts, so a partial result never looks complete.
    """
    python = [path for path in files if path.endswith(".py")]
    missing = [path for path in python if not (root / path).is_file()]
    if missing:
        return failed(f"python smells: listed files not found: {', '.join(missing)}")
    noted = unparsed if unparsed is not None else UnparsedFiles()
    index = rule_index(cat)
    tally = Tally(funcs, test_files, cat)
    ruff_rules = tool_rules(cat, index, RUFF)
    doc_rules = tool_rules(cat, index, PYDOCLINT)
    cognitive = cognitive_smell(cat, index)
    for failure in (
        scan_ruff(root, python, ruff_rules, tally, noted),
        scan_pydoclint(root, python, doc_rules, tally, noted),
        scan_complexipy(root, python, cognitive, tally, noted),
    ):
        if failure is not None:
            return failure
    sections = {SECTION_PREFIX + smell for smell in ruff_rules.values()}
    sections.update(SECTION_PREFIX + smell for smell in doc_rules.values())
    if cognitive is not None:
        sections.add(SECTION_PREFIX + cognitive.id)
    return {name: dict(tally.counts.get(name, {})) for name in sorted(sections)}
