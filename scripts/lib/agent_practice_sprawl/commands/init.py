"""The ``init`` command: propose a config and record the first baseline."""

from __future__ import annotations

import datetime
import sys
from dataclasses import replace
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import Baseline, Entry, save_baseline
from agent_practice_sprawl.commands.common import (
    EXIT_OK,
    CliError,
    measure_target,
    target_of,
)
from agent_practice_sprawl.commands.report import info_notes
from agent_practice_sprawl.config import parse_config, previous_config_message
from agent_practice_sprawl.files import TEST_GLOBS, listed_files, matches
from agent_practice_sprawl.init.excluded import propose_excluded
from agent_practice_sprawl.init.path_scope import PathsError, parse_paths
from agent_practice_sprawl.init.proposal import propose
from agent_practice_sprawl.init.scaffold import (
    Charter,
    agent_practice_sprawl_toml,
    detected_charters,
    snippets,
    source_files,
    test_file_paths,
)
from agent_practice_sprawl.init.source_roots import resolve_roots
from agent_practice_sprawl.init.testing import propose_test_modules
from agent_practice_sprawl.lines import count_lines
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.ratchet.commits import snapshot_commit
from agent_practice_sprawl.ratchet.seeding import record_first_seen
from agent_practice_sprawl.readers.graph import GRAPH_RULE
from agent_practice_sprawl.readers.package_coverage import python_packages
from agent_practice_sprawl.scope import CAPABILITY_SECTION, CONSUMER_SECTION, module_id
from agent_practice_sprawl.smells import PRODUCERS

if TYPE_CHECKING:
    import argparse
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from agent_practice_sprawl.init.path_scope import PathScope
    from agent_practice_sprawl.init.proposal import Layout
    from agent_practice_sprawl.records import Measurement
COMMIT_STEP: Final = (
    "\nLast, commit agent-practice-sprawl.toml and .agent-practice-sprawl/ before the first check. Config "
    "changes are not reported until they are committed:\n\n"
    "    git add agent-practice-sprawl.toml .agent-practice-sprawl\n"
    "    git commit -m 'Add agent-practice-sprawl limits and baseline'\n"
)


def _judged_baseline(m: Measurement) -> Baseline:
    """Baseline of every section whose source ran and succeeded."""
    failed = {s for n in m.unavailable for s in m.sections_by_source.get(n, [])}
    ran = {s for owned in m.sections_by_source.values() for s in owned} - failed
    return Baseline(
        sections={
            s: {ident: Entry(value) for ident, value in m.counts.get(s, {}).items()}
            for s in sorted(ran)
        },
        graph_rule=GRAPH_RULE,
    )


def _without_charters(b: Baseline, charters: Mapping[str, Charter]) -> Baseline:
    """Drop capability and consumer entries that a charter now lists."""
    listed = {
        CAPABILITY_SECTION: {
            module_id(name, c) for name, ch in charters.items() for c in ch.capabilities
        },
        CONSUMER_SECTION: {
            module_id(name, c) for name, ch in charters.items() for c in ch.consumers
        },
    }
    return replace(
        b,
        sections={
            section: {
                ident: entry
                for ident, entry in ids.items()
                if ident not in listed.get(section, set())
            }
            for section, ids in b.sections.items()
        },
    )


def _scoped(root: Path, given: Sequence[str]) -> tuple[PathScope, list[str]]:
    """Return the ``--paths`` scope and the listed files inside it."""
    try:
        scope = parse_paths(root, given)
        listed = [path for path in listed_files(root) if scope.contains(path)]
        scope = resolve_roots(scope, listed)
    except PathsError as error:
        raise CliError(str(error)) from error
    tests = scope.test_globs(TEST_GLOBS)
    for glob in scope.globs() if scope.prefixes else ():
        if not source_files([p for p in listed if matches(p, (glob,))], tests):
            raise CliError(f"--paths {glob} holds no source files")
    return scope, listed


def _layout(root: Path, scope: PathScope, listed: Sequence[str]) -> Layout:
    tests = scope.test_globs(TEST_GLOBS)
    excluded = propose_excluded(listed)
    paths = source_files(
        listed, tests, (*excluded.generated, *excluded.vendor), scope.globs()
    )
    held = python_packages(root, paths).held
    layout = propose(paths, scope, held, tests)
    return replace(layout, generated=excluded.generated, vendor=excluded.vendor)


def init_command(args: argparse.Namespace) -> int:
    target = target_of(args, allow_missing_sidecar=True)
    root, state = target.app_root, target.state_root
    if (message := previous_config_message(state)) is not None:
        raise CliError(message)
    if (found := state / CONFIG).exists():
        raise CliError(f"{found.name} already exists in {state}; init will not overwrite")  # fmt: skip
    scope, listed = _scoped(root, args.paths)
    layout = _layout(root, scope, listed)
    tests = test_file_paths(listed, layout.tests)
    test_lines = count_lines(root, tests)
    layout = replace(layout, test_modules=propose_test_modules(layout.modules, tests))
    lines = count_lines(root, [p for m in layout.modules for p in m.files])
    lines.update(count_lines(root, layout.unassigned))
    today = datetime.date.today()
    text = agent_practice_sprawl_toml(layout, lines, today, test_lines)
    draft = parse_config(text)
    m = measure_target(target, draft, full=True)
    missing = sorted(
        n for n in m.unavailable
        if (m.sections_by_source.get(n) or n in PRODUCERS) and n not in m.full_only
    )  # fmt: skip
    later = sorted(n for n in m.unavailable if n in m.full_only)
    names = [module.name for module in draft.modules]
    charters, dropped = detected_charters(m.counts, names)
    text = agent_practice_sprawl_toml(layout, lines, today, test_lines, charters)
    parse_config(text)
    judged = record_first_seen(_judged_baseline(m), m, today)
    if target.sidecar is not None:
        state.mkdir(parents=True, exist_ok=True)
        judged = replace(judged, identity_origin=snapshot_commit(root))
    save_baseline(state, _without_charters(judged, charters))
    (state / CONFIG).write_text(text, encoding="utf-8")
    skipped = f"consumers left out of charters (no such module): {', '.join(dropped)}\n" if dropped else ""  # fmt: skip
    sys.stdout.write(
        "wrote agent-practice-sprawl.toml and .agent-practice-sprawl/baseline.json in observe mode\n"
        f"unavailable sources: {', '.join(sorted(m.unavailable)) or 'none'}\n"
        "each module's charter lists what init detected; write its owns line\n"
        f"{skipped}{_init_notes(m, missing, later, layout)}\n"
        + snippets("agent-practice-sprawl")
        + COMMIT_STEP
    )
    return EXIT_OK


def _init_notes(
    m: Measurement, missing: Sequence[str], later: Sequence[str], layout: Layout
) -> str:
    """Notes on sections init left out: skipped, or from a source that did not run."""
    lines = [f"note: {note}" for note in info_notes(m)]
    if proposed := [*layout.generated, *layout.vendor]:
        lines.append(f"note: proposed generated/vendor globs: {', '.join(proposed)}")
    lines += [
        f"note: source {name} ({m.unavailable[name]}) was not seeded; "
        "the first check that can run it seeds its sections"
        for name in missing
    ]
    lines += [
        f"note: full source {name} ({m.unavailable[name]}) left out; "
        "the first check --full seeds its section"
        for name in later
    ]
    lines.append(
        "note: run 'agent-practice-sprawl audit' (read-only) to review "
        "per-language base standards and integration-point complexity"
    )
    return "".join(f"{line}\n" for line in lines)
