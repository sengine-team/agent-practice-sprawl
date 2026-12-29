"""The smell catalogue, with the repo's ``[smells.<id>]`` overrides applied."""

from __future__ import annotations

import tomllib
from dataclasses import replace
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import FULL_SECTION_SUFFIX, SMELL_SECTION_PREFIX
from agent_practice_sprawl.jsonshape import is_list
from agent_practice_sprawl.root import TOOL_ROOT
from agent_practice_sprawl.sidecar import ConfigError
from agent_practice_sprawl.smells.entries import Smell, catalogue_entry

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from agent_practice_sprawl.config import Config

SECTION_PREFIX: Final = SMELL_SECTION_PREFIX
FULL_SUFFIX: Final = FULL_SECTION_SUFFIX
"""Ends the section of a smell's places found only by a ``full`` source
(ESLint), such as ``smell-swallowed-exception-full``. Keeping them apart means
the ``smell-<id>`` section has the same value in fast and full runs."""
CATALOGUE_PATH: Final = TOOL_ROOT / "rules" / "smells" / "catalogue.toml"


def _read(path: Path) -> dict[str, Smell]:
    try:
        data: dict[str, object] = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ConfigError(f"cannot read smell catalogue {path}: {error}") from error
    raw = data.get("smell", [])
    if not is_list(raw):
        raise ConfigError(f"{path}: [[smell]] must be an array of tables")
    catalogue: dict[str, Smell] = {}
    for item in raw:
        smell = catalogue_entry(item, path)
        if smell.id in catalogue:
            raise ConfigError(f"{path}: duplicate smell id {smell.id}")
        catalogue[smell.id] = smell
    return catalogue


def load_catalogue(path: Path, cfg: Config) -> dict[str, Smell]:
    """Read the catalogue at ``path`` and apply the config's overrides.

    ``[smells.<id>]`` and ``[sections.smell-<id>]`` may both set a severity;
    if they differ that is a ``ConfigError``. An unknown id is a ``ConfigError``.
    """
    catalogue = _read(path)
    unknown = sorted(set(cfg.smells) - set(catalogue))
    if unknown:
        raise ConfigError(f"[smells]: unknown smell id {', '.join(unknown)}")
    result: dict[str, Smell] = {}
    for smell_id, smell in catalogue.items():
        override = cfg.smells.get(smell_id)
        section = cfg.section_severity.get(SECTION_PREFIX + smell_id)
        severity = smell.severity
        threshold = smell.threshold
        if override is not None and override.threshold is not None:
            if smell.threshold is None:
                raise ConfigError(f"[smells.{smell_id}]: this smell has no threshold")
            threshold = override.threshold
        chosen = override.severity if override is not None else None
        if chosen is not None and section is not None and chosen != section:
            raise ConfigError(
                f"[smells.{smell_id}] severity {chosen!r} conflicts with "
                f"[sections.{SECTION_PREFIX}{smell_id}] severity {section!r}"
            )
        severity = chosen or section or severity
        result[smell_id] = replace(smell, severity=severity, threshold=threshold)
    return result


def rule_index(catalogue: Mapping[str, Smell]) -> dict[tuple[str, str], str]:
    """Map each ``(tool, rule id)`` to the smell id that claims it.

    Two smells claiming one pair is a ``ConfigError``.
    """
    index: dict[tuple[str, str], str] = {}
    for smell in catalogue.values():
        for source in smell.sources:
            for rule in source.rules:
                owner = index.setdefault((source.tool, rule), smell.id)
                if owner != smell.id:
                    raise ConfigError(
                        f"{source.tool} rule {rule} is claimed by both "
                        f"{owner} and {smell.id}"
                    )
    return index


def smell_of(section: str) -> str | None:
    """Return the smell id of a ``smell-<id>`` or ``smell-<id>-full`` section."""
    if not section.startswith(SECTION_PREFIX):
        return None
    return section.removeprefix(SECTION_PREFIX).removesuffix(FULL_SUFFIX)
