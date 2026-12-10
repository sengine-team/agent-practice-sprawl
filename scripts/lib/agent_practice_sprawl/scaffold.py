"""What ``init`` proposes: a agent-practice-sprawl.toml, and the snippets the owner adds."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.config import (
    APP_CONSUMER,
    CHARTERLESS_MODULES,
    DEFAULT_MODULE_WARN_LINES,
)
from agent_practice_sprawl.files import SOURCE_SUFFIXES, matches, under_docs
from agent_practice_sprawl.lines import TESTS_MODULE, UNASSIGNED, is_test_module
from agent_practice_sprawl.scope_measure import CAPABILITY_SECTION, CONSUMER_SECTION

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import date

    from agent_practice_sprawl.proposal import Layout

BUDGET_PERCENT: Final = 115
HYGIENE: Final = (
    '[hygiene]\nrequire_files = ["AGENTS.md"]\n'
    "pytest_timeout = true\nmax_unpushed_commits = 30\n"
    "max_root_source_files = 1\n"
)


@dataclass(frozen=True)
class Charter:
    """What init writes for a module: an empty ``owns`` and what it detected."""

    capabilities: tuple[str, ...]
    consumers: tuple[str, ...]
    owns: str = ""


def _detected(ids: Mapping[str, int], module: str) -> list[str]:
    prefix = f"{module}{ID_SEP}"
    return sorted(i.removeprefix(prefix) for i in ids if i.startswith(prefix))


def detected_charters(
    counts: Mapping[str, Mapping[str, int]], module_names: Sequence[str]
) -> tuple[dict[str, Charter], list[str]]:
    """Return a charter per module from a measurement, and dropped consumers.

    The built-in ``tests`` and ``unassigned`` modules get no charter. A
    detected consumer that names no module in ``module_names`` (nor ``app``)
    would fail config validation, so it is dropped and returned as
    ``<module>::<consumer>``.
    """
    known = {*module_names, APP_CONSUMER}
    caps = counts.get(CAPABILITY_SECTION, {})
    users = counts.get(CONSUMER_SECTION, {})
    charters: dict[str, Charter] = {}
    dropped: list[str] = []
    for name in module_names:
        if name in CHARTERLESS_MODULES or is_test_module(name):
            continue
        found = _detected(users, name)
        dropped += [f"{name}{ID_SEP}{user}" for user in found if user not in known]
        charters[name] = Charter(
            capabilities=tuple(_detected(caps, name)),
            consumers=tuple(user for user in found if user in known),
        )
    return charters, sorted(dropped)


def _charter_lines(charter: Charter | None) -> str:
    if charter is None:
        return ""
    caps = ", ".join(_q(c) for c in charter.capabilities)
    users = ", ".join(_q(c) for c in charter.consumers)
    return (
        f"owns = {_q(charter.owns)}\ncapabilities = [{caps}]\nconsumers = [{users}]\n"
    )


def _q_all(globs: Sequence[str]) -> str:
    return ", ".join(_q(g) for g in globs)


def source_files(
    paths: Sequence[str],
    tests: Sequence[str],
    excluded: Sequence[str] = (),
    scope: Sequence[str] = ("**",),
) -> list[str]:
    """Keep code files by suffix, minus tests, ``excluded`` and unasked-for docs/."""
    return [
        p
        for p in paths
        if PurePosixPath(p).suffix in SOURCE_SUFFIXES
        and not matches(p, tests)
        and not matches(p, excluded)
        and not under_docs(p, scope)
    ]


def test_file_paths(paths: Sequence[str], tests: Sequence[str]) -> list[str]:
    """Keep the files that match the test globs."""
    return [p for p in paths if matches(p, tests)]


def with_headroom(lines: int) -> int:
    """Return ``lines`` plus the init headroom, rounded up."""
    return -(-lines * BUDGET_PERCENT // 100)


def capped_headroom(lines: int, cap: int = DEFAULT_MODULE_WARN_LINES) -> int:
    """Return ``lines`` plus headroom, held at ``cap`` unless ``lines`` is over it."""
    return min(with_headroom(lines), cap) if lines <= cap else with_headroom(lines)


def _q(text: str) -> str:
    """Quote as a TOML basic string; JSON escapes are valid TOML."""
    return json.dumps(text, ensure_ascii=False)


def _module(
    name: str,
    paths: Sequence[str],
    budget: int,
    reason: str,
    charter: Charter | None = None,
) -> str:
    listed = ", ".join(_q(p) for p in paths)
    return (
        f"[[module]]\nname = {_q(name)}\npaths = [{listed}]\n"
        f"budget_lines = {budget}\nreason = {_q(reason)}\n" + _charter_lines(charter)
    )


def _module_tests(
    name: str, globs: Sequence[str], budget: int, reason: str, charter: Charter
) -> str:
    return (
        f"[[module]]\nname = {_q(name)}\npaths = []\ntests = [{_q_all(globs)}]\n"
        f"budget_lines = {budget}\nreason = {_q(reason)}\n" + _charter_lines(charter)
    )


def agent_practice_sprawl_toml(
    layout: Layout,
    lines: Mapping[str, int],
    today: date,
    test_lines: Mapping[str, int] | None = None,
    charters: Mapping[str, Charter] | None = None,
) -> str:
    """Return a agent-practice-sprawl.toml text for the proposed ``layout``.

    ``lines`` are the source files' sizes. ``test_lines`` are the test files'
    sizes: the ``tests`` module is budgeted for those no ``tests.<module>``
    claims, and each ``tests.<module>`` for its own files, capped at the
    ``module_warn_lines`` default. ``charters`` adds charter keys to the
    modules it names.
    """
    given = charters or {}
    stamp = today.isoformat()
    reason = f"Set by agent-practice-sprawl init {stamp}: current size plus 15%. Accountable overseer to review."

    def size(files: Sequence[str]) -> int:
        return with_headroom(sum(lines.get(path, 0) for path in files))

    parts = [
        '[growth]\nmode = "observe"\ndup_min_lines = 8\n'
        f"source = [{_q_all(layout.source)}]\n"
        f"tests = [{_q_all(layout.tests)}]\n"
        f"generated = [{_q_all(layout.generated)}]\n"
        f"vendor = [{_q_all(layout.vendor)}]\n",
        HYGIENE,
    ]
    # First, so a test file counts here before any folder module can claim it.
    sizes = test_lines or {}
    claimed = {path for tests in layout.test_modules for path in tests.files}
    left = sum(n for path, n in sizes.items() if path not in claimed)
    parts.append(_module(TESTS_MODULE, layout.tests, with_headroom(left), reason))
    capped = (
        f"Set by agent-practice-sprawl init {stamp}: current size plus 15%, "
        f"capped at {DEFAULT_MODULE_WARN_LINES} lines. Accountable overseer to review."
    )
    for tests in layout.test_modules:
        budget = capped_headroom(sum(sizes.get(p, 0) for p in tests.files))
        charter = Charter((), (), f"Tests the {tests.name.split('.', 1)[1]} module.")
        parts.append(_module_tests(tests.name, tests.globs, budget, capped, charter))
    parts += [
        _module(m.name, m.paths, size(m.files), reason, given.get(m.name))
        for m in layout.modules
    ]
    # No paths, so nothing claims it by pattern: it holds what no module claims.
    parts.append(_module(UNASSIGNED, [], size(layout.unassigned), reason))
    return "\n".join(parts)


def snippets(command: str) -> str:
    """Return the justfile recipe and the pre-commit hook, to add.

    ``command`` must already be shell-quoted. The recipe forwards its
    arguments, because the Stop hook runs ``just agent-practice-sprawl --format json``.
    """
    return (
        "Add this recipe to your justfile:\n\n"
        f"agent-practice-sprawl *ARGS:\n    {command} check {{{{ARGS}}}}\n\n"
        "Add this hook to .pre-commit-config.yaml (prek reads the same file):\n\n"
        "  - repo: local\n"
        "    hooks:\n"
        "      - id: agent-practice-sprawl\n"
        "        name: agent-practice-sprawl\n"
        "        entry: just agent-practice-sprawl\n"
        "        language: system\n"
        "        pass_filenames: false\n"
        "        always_run: true\n"
    )
