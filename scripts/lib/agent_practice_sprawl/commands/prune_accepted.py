"""The ``prune-accepted`` command: drop accepted smell rows the code no longer needs."""

from __future__ import annotations

import stat
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import (
    BASELINE_PATH,
    ID_SEP,
    Baseline,
    parse_baseline,
    prune_rows,
    write_baseline_bytes,
)
from agent_practice_sprawl.checks import UNPARSED_NOTES, UNPARSED_PATHS
from agent_practice_sprawl.commands.common import (
    EXIT_OK,
    CliError,
    measure_target,
    target_of,
)
from agent_practice_sprawl.config import Config, Target, parse_config
from agent_practice_sprawl.files import matches
from agent_practice_sprawl.findings import judged_sections
from agent_practice_sprawl.functions import MODULE_SCOPE
from agent_practice_sprawl.gitcalls import Deadline, run_git
from agent_practice_sprawl.jsonshape import is_list
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.ratchet import (
    follow_moves,
    moves_since_baseline,
    snapshot_commit,
)
from agent_practice_sprawl.smells_combine import (
    ASTGREP_SOURCE,
    COMBINED,
    PRESENT_KEY,
    PYTHON_SOURCE,
)
from agent_practice_sprawl.smells_common import LANGUAGE_SUFFIXES

if TYPE_CHECKING:
    import argparse
    from collections.abc import Mapping

    from agent_practice_sprawl.records import Measurement
_COGNITIVE: Final = "smell-cognitive-complexity"
PRUNABLE_SMELLS: Final = {
    _COGNITIVE: {PYTHON_SOURCE, "lizard"},
    "smell-suppression": {ASTGREP_SOURCE, "astgrep", "lizard"},
}


def _prune_smell_rows(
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


def _prune_smell_paths(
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


def _require_smell_history(
    target: Target,
    cfg: Config,
    loaded: Baseline,
    m: Measurement,
    stale: Mapping[str, set[str]],
    snapshot: str,
) -> None:
    app = target.app_root
    deadline = Deadline()
    moves = moves_since_baseline(
        app,
        cfg,
        identity_origin=loaded.identity_origin,
        deadline=deadline,
        state_root=target.state_root,
    )
    if (
        moves.notes
        or moves.skipped
        or moves.commit == "HEAD"
        or loaded.identity_origin not in {None, moves.commit}
        or run_git(
            app,
            "merge-base",
            "--is-ancestor",
            moves.commit,
            snapshot,
            deadline=deadline,
        )
        is None
    ):
        raise CliError("cannot verify baseline identity history for prune-accepted")
    moved = follow_moves(loaded, m, moves.renames)
    if any(
        moved.sections.get(section) != loaded.sections.get(section) for section in stale
    ):
        raise CliError(
            "prune-accepted requires selected sections without pending identity moves"
        )
    for section, ids in stale.items():
        smell = section.removeprefix("smell-")
        if ids and moves.before.smells.get(smell) != cfg.smells.get(smell):
            raise CliError(
                f"smell settings changed since baseline identity origin: {section}"
            )
    paths = _prune_smell_paths(app, cfg, m, stale)
    changed = run_git(
        app,
        "diff",
        "--no-renames",
        "--diff-filter=ADT",
        "--name-only",
        "-z",
        moves.commit,
        snapshot,
        "--",
        *sorted(paths),
        deadline=deadline,
    )
    if changed != b"":
        raise CliError("cannot verify stable baseline paths for prune-accepted")


def _prune_input(path: Path) -> tuple[bytes, str]:
    if not stat.S_ISREG(path.lstat().st_mode):
        raise CliError(f"prune-accepted requires a regular file: {path}")
    content = path.read_bytes()
    try:
        return content, content.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CliError(f"prune-accepted requires UTF-8: {path}") from error


def prune_accepted_command(args: argparse.Namespace) -> int:
    target = target_of(args)
    app, state = target.app_root, target.state_root
    path, config_path = state / BASELINE_PATH, state / CONFIG
    if path.parent.is_symlink():
        raise CliError("prune-accepted requires a regular state directory")
    original, text = _prune_input(path)
    config_bytes, config_text = _prune_input(config_path)
    cfg = parse_config(config_text)
    loaded = parse_baseline(text)
    snapshot = snapshot_commit(app)
    if snapshot is None:
        raise CliError("prune-accepted requires a clean app checkout")
    m = measure_target(app, state, cfg, baseline=loaded)
    stale = _prune_smell_rows(loaded, m, set(args.section))
    candidate, removed = prune_rows(text, stale)
    if removed:
        _require_smell_history(target, cfg, loaded, m, stale, snapshot)

    def validate() -> None:
        if (
            snapshot_commit(app) != snapshot
            or not stat.S_ISREG(config_path.lstat().st_mode)
            or config_path.read_bytes() != config_bytes
        ):
            raise CliError("app checkout or config changed during prune-accepted")
        if path.parent.is_symlink() or not stat.S_ISREG(path.lstat().st_mode):
            raise CliError("baseline path changed during prune-accepted")

    if removed and not args.dry_run:
        write_baseline_bytes(
            path, candidate.encode("utf-8"), expected=original, validate=validate
        )
    else:
        validate()
        if path.read_bytes() != original:
            raise CliError("baseline changed during prune-accepted")
    sys.stdout.writelines(f"{row}\n" for row in removed)
    return EXIT_OK
