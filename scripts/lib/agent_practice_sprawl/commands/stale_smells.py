"""Which accepted smell rows no longer match the code, and the files they name."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP, Baseline
from agent_practice_sprawl.checks.unparsed import (
    UNPARSED_NOTES,
    UNPARSED_PATHS,
)
from agent_practice_sprawl.commands.common import CliError
from agent_practice_sprawl.files import matches
from agent_practice_sprawl.findings import judged_sections
from agent_practice_sprawl.jsonshape import is_list
from agent_practice_sprawl.readers.functions import MODULE_SCOPE
from agent_practice_sprawl.smells import (
    ASTGREP_SOURCE,
    COMBINED,
    LANGUAGE_SUFFIXES,
    PRESENT_KEY,
    PYTHON_SOURCE,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.records import Measurement
_COGNITIVE: Final = "smell-cognitive-complexity"
PRUNABLE_SMELLS: Final = {
    _COGNITIVE: {PYTHON_SOURCE, "lizard"},
    "smell-suppression": {ASTGREP_SOURCE, "astgrep", "lizard"},
}


def prune_smell_rows(
    loaded: Baseline, m: Measurement, sections: set[str]
) -> dict[str, set[str]]:
    combined = set(m.sections_by_source.get(COMBINED, ()))
    required = {source for section in sections for source in PRUNABLE_SMELLS[section]}
    if (
        not sections <= combined & judged_sections(m) & m.counts.keys()
        or not required <= m.sections_by_source.keys() - m.unavailable.keys()
    ):
        raise CliError("prune-accepted requires a complete combined smell measurement")
    if m.extra.get(UNPARSED_PATHS) or m.extra.get(UNPARSED_NOTES):
        raise CliError("prune-accepted found unparsed paths")
    return {
        section: {
            ident
            for ident, entry in loaded.sections.get(section, {}).items()
            if entry.accepted is not None and ident not in m.counts[section]
        }
        for section in sorted(sections)
    }


def prune_smell_paths(
    app: Path, cfg: Config, m: Measurement, stale: Mapping[str, set[str]]
) -> set[str]:
    raw = m.extra.get(PRESENT_KEY)
    present: set[str] = (
        {item for item in raw if isinstance(item, str)} if is_list(raw) else set()
    )
    overloaded = {
        ident.partition("#")[0] for ident in m.function_metrics if "#" in ident
    }
    stable = present - overloaded
    app = app.resolve()
    paths: set[str] = set()
    for section, ids in stale.items():
        for ident in sorted(ids):
            if ident not in stable or "#" in ident:
                raise CliError(
                    f"cannot verify stable measured place: {section}/{ident}"
                )
            paths.add(_verified_smell_path(app, cfg, section, ident))
    return paths


def _verified_smell_path(app: Path, cfg: Config, section: str, ident: str) -> str:
    path, _, place = ident.partition(ID_SEP)
    source = app / path
    regular = source.is_file() and source.resolve() == source
    if not place or not source.is_relative_to(app) or not regular:
        raise CliError(f"cannot verify stable measured place: {section}/{ident}")
    if matches(path, (*cfg.generated, *cfg.vendor)) or not _covered_smell_place(
        cfg, section, path, place
    ):
        raise CliError(f"place is outside measured smell scope: {section}/{ident}")
    return path


def _covered_smell_place(cfg: Config, section: str, path: str, place: str) -> bool:
    suffix = Path(path).suffix
    if section == _COGNITIVE:
        return suffix == ".py" and place != MODULE_SCOPE
    return not matches(path, cfg.tests) and any(
        suffix in values for values in LANGUAGE_SUFFIXES.values()
    )
