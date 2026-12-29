"""Section ``reimplementation``: hand-written helpers the standard library covers.

The ``purpose-*`` ast-grep rules (``rules/purpose``) match whole functions that
do one common job by hand: atomic write, JSON file I/O, file hash, retry with
backoff, argument parsing, path containment, hex or base64 coding, TOML or YAML
parsing and date parsing. Each match counts against the lizard function that
holds it, and only when that function is at most ``MAX_HELPER_LINES`` lines
long: a helper is small, and a large function that also reads JSON is doing
something else. The identity is ``<path>::<function>#<purpose>``, the shared
``path::name#sub-key`` form, so entries follow file moves. It is ratcheted like a
function: a known one passes, a new one is a finding. The weekly portfolio scan
reads the same rules.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.files import matches as path_matches
from agent_practice_sprawl.readers.functions import (
    MODULE_SCOPE,
    function_ids,
    innermost,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.astgrep import Match
    from agent_practice_sprawl.readers.functions import FunctionMetric

type Matches = Sequence[Match]
type Functions = Sequence[FunctionMetric]

REIMPLEMENTATION: Final = "reimplementation"
PURPOSE_PREFIX: Final = "purpose-"
LANGUAGE_SUFFIXES: Final = ("-ts", "-rust")
"""A rule for another language than Python ends with its suffix."""
NO_UTILITIES: Final = "a shared utilities module"
MAX_HELPER_LINES: Final = 25
"""A purpose match counts only in a function of at most this many lines (lizard's span)."""


def purpose_of(rule: str) -> str | None:
    """``atomic-write`` for ``purpose-atomic-write[-ts|-rust]``, else ``None``."""
    if not rule.startswith(PURPOSE_PREFIX):
        return None
    name = rule.removeprefix(PURPOSE_PREFIX)
    for suffix in LANGUAGE_SUFFIXES:
        name = name.removesuffix(suffix)
    return name


def _in_utilities(path: str, cfg: Config) -> bool:
    """True when ``path`` matches a ``[reuse] utilities`` glob, folder or file.

    A leading ``./`` and a trailing ``/`` on an entry are ignored.
    """
    entries = [e.removeprefix("./").rstrip("/") for e in cfg.reuse.utilities]
    return path_matches(path, entries) or any(
        path == entry or path.startswith(f"{entry}/") for entry in entries
    )


def _exempt(path: str, cfg: Config) -> bool:
    """Utilities, vendored, generated and test files may hold such helpers."""
    return (
        _in_utilities(path, cfg)
        or path_matches(path, cfg.vendor)
        or path_matches(path, cfg.generated)
        or path_matches(path, cfg.tests)
    )


def reimplementations(
    matches: Matches, cfg: Config, functions: Functions
) -> dict[str, int]:
    """Map ``<path>::<function>#<purpose>`` to the number of matches in it.

    Only ``purpose-*`` matches count, and only in functions of at most
    ``MAX_HELPER_LINES`` lines. A match outside the lizard functions belongs
    to ``<module>``. The function part is ``function_ids``' id, so overloads
    get ``#2``.
    """
    ids = {metric: ident for ident, metric in function_ids(functions)}
    counts: dict[str, int] = {}
    for found in matches:
        purpose = purpose_of(found.rule)
        if purpose is None or _exempt(found.path, cfg):
            continue
        metric = innermost(functions, found.path, found.line)
        if metric is not None and metric.end_line - metric.line + 1 > MAX_HELPER_LINES:
            continue
        where = f"{found.path}{ID_SEP}{MODULE_SCOPE}" if metric is None else ids[metric]
        ident = f"{where}#{purpose}"
        counts[ident] = counts.get(ident, 0) + 1
    return counts


def reimplementation_detail(ident: str, cfg: Config) -> str:
    """The finding text for one ``<path>::<function>#<purpose>`` identity."""
    purpose = ident.rpartition("#")[2].replace("-", " ")
    utilities = ", ".join(cfg.reuse.utilities) or NO_UTILITIES
    return (
        f"Hand-written {purpose}. Use the standard library or {utilities}, "
        "or record why with accept."
    )
