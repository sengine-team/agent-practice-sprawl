"""Callers of code marked for removal, and shims without a deprecation attribute.

The ``privacy-deprecat*`` rules in ``rules/privacy/`` find each language's
deprecation attribute: the ``warnings`` or ``typing_extensions`` decorator
in Python, the JSDoc tag on a TypeScript export, the Rust attribute and the
C++ standard attribute.

The callers section is keyed by ``<owner-module>: <symbol>`` and valued by
the number of import or call sites in other modules. The sites are Python
``from m import name`` where ``m`` resolves to the defining file, TypeScript
named imports, each segment of a Rust ``use`` path, and C++ calls by plain or
qualified name (``privacy-cpp-call``). A name matched without a resolved file
counts only when one module defines it. A test file in its own module is
exempt, and a symbol owned by a catch-all module is skipped, as in
``privacy.access``.

The shim section is keyed by the shim file, valued 1. A shim here is a file
whose header carries a compat marker (``arch-compat-marker-*`` before the
first ``arch-statement-*``), the marked shims ``shim_modules`` finds. It is
reported when nothing in it carries a deprecation attribute. A module-level
``DeprecationWarning`` does not count: it warns at run time, not in callers'
compilers or type checkers.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.config import CHARTERLESS_MODULES
from agent_practice_sprawl.lines import module_of
from agent_practice_sprawl.privacy.access import (
    defined_names,
    named_uses,
    ts_uses,
    user_module,
)
from agent_practice_sprawl.privacy.python_uses import (
    python_file,
    python_index,
    split_alias,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.privacy.python_uses import Match, PythonIndex, Use

CALLERS: Final = "deprecated-callers"
SHIMS: Final = "shim-without-deprecation"
DEPRECATIONS: Final = (CALLERS, SHIMS)
_PREFIX: Final = "privacy-deprecated-"


def _python_uses(
    matches: Sequence[Match], cfg: Config, files: PythonIndex
) -> list[Use]:
    defined = defined_names(matches, _PREFIX + "python", cfg)
    uses: list[Use] = []
    for match in matches:
        module, names = match.captures.get("M", ""), match.captures.get("NAMES")
        if match.rule != "import-python" or names is None:
            continue
        owner = python_file(module, files)
        for item in names.split(","):
            name, _local = split_alias(item)
            if owner is not None and owner in defined.get(name, ()):
                uses.append((match.path, owner, name))
    return uses


def deprecated_callers(
    matches: Sequence[Match],
    cfg: Config,
    files: Collection[str],
    tests: Collection[str],
) -> dict[str, int]:
    """Count import and call sites of deprecated symbols from other modules."""
    every = {*files, *tests}
    uses = [
        *_python_uses(matches, cfg, python_index(every)),
        *ts_uses(matches, cfg, every, _PREFIX + "ts"),
        *named_uses(
            matches, cfg, (_PREFIX + "rust", _PREFIX + "cpp", "privacy-cpp-call")
        ),
    ]
    counts: dict[str, int] = defaultdict(int)
    for path, owner_file, symbol in uses:
        owner = module_of(cfg, owner_file)
        if owner not in CHARTERLESS_MODULES and user_module(cfg, path, tests) != owner:
            counts[f"{owner}: {symbol}"] += 1
    return dict(sorted(counts.items()))


def shims_without_deprecation(
    matches: Sequence[Match], files: Collection[str]
) -> dict[str, int]:
    """Each file with a compat marker in its header and no deprecation attribute."""
    wanted = set(files)
    first: dict[str, int] = {}
    markers: dict[str, list[int]] = defaultdict(list)
    attributed: set[str] = set()
    for match in matches:
        if match.path not in wanted:
            continue
        if match.rule.startswith("arch-statement-"):
            first[match.path] = min(first.get(match.path, match.line), match.line)
        elif match.rule.startswith("arch-compat-marker-"):
            markers[match.path].append(match.line)
        elif match.rule.startswith(_PREFIX):
            attributed.add(match.path)
    return {
        path: 1
        for path, lines in sorted(markers.items())
        if path not in attributed
        and any(path not in first or line < first[path] for line in lines)
    }


def deprecation_counts(
    matches: Sequence[Match],
    cfg: Config,
    files: Collection[str],
    tests: Collection[str],
) -> dict[str, dict[str, int]]:
    """Both sections, from the shared ast-grep scan."""
    return {
        CALLERS: deprecated_callers(matches, cfg, files, tests),
        SHIMS: shims_without_deprecation(matches, files),
    }
