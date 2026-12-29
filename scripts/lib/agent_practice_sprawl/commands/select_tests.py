"""The ``test-select`` command: name the tests a change needs."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from agent_practice_sprawl.commands.common import (
    EXIT_OK,
    CliError,
    checked_config,
    target_of,
)
from agent_practice_sprawl.names import CONFIG
from agent_practice_sprawl.readers.gitcalls import Deadline, git_result
from agent_practice_sprawl.score_evidence import record_selection
from agent_practice_sprawl.testselect import command as test_select

if TYPE_CHECKING:
    import argparse
    from pathlib import Path


def _git_stdout(root: Path, args: list[str], deadline: Deadline, what: str) -> str:
    """Stdout of one git call in ``root``, or a ``CliError`` when it fails."""
    done = git_result(root, args, deadline)
    if done is None:
        raise CliError(f"test-select: git {what} failed")
    if done.returncode != 0:
        detail = done.stderr.decode("utf-8", "replace").strip()
        raise CliError(
            f"test-select: {detail or f'git {what} exited {done.returncode}'}"
        )
    return done.stdout.decode("utf-8", "replace")


def _diff_names(root: Path, base: str) -> tuple[str, ...]:
    """Paths ``git diff --name-only <base>`` lists against the working tree.

    The revision is peeled to a commit first. Inherited ``GIT_DIR`` and the
    other repository-selecting variables are dropped by ``git_result``.
    """
    deadline = Deadline(30)
    sha = _git_stdout(
        root,
        ["rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}"],
        deadline,
        "rev-parse",
    ).strip()
    diff = _git_stdout(
        root,
        [
            "diff",
            "-z",
            "--no-renames",
            "--name-only",
            "--relative",
            "--end-of-options",
            sha,
            "--",
            ".",
        ],
        deadline,
        "diff",
    )
    new = _git_stdout(
        root,
        ["ls-files", "-z", "--others", "--exclude-standard", "--", "."],
        deadline,
        "ls-files",
    )
    return tuple(line for line in (diff + new).split("\0") if line)


def test_select_command(args: argparse.Namespace) -> int:
    """Print test globs for changes since ``--base``, or ``full`` with a reason."""
    target = target_of(args)
    base: str = args.base
    style: str = args.format
    root = target.app_root
    cfg = checked_config(target.state_root)
    paths = _diff_names(root, base)
    if target.state_root != root:
        paths = (*paths, CONFIG)
    listed = ["ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "."]
    inventory = _git_stdout(root, listed, Deadline(30), "ls-files").split("\0")
    if style != "pytest":
        sys.stdout.write(
            test_select.render(cfg, paths, style, root=root, inventory=inventory)
        )
    else:
        files, reason = test_select.pytest_files(root, cfg, paths, inventory)
        if not files:
            print(f"test-select: full suite: {reason}", file=sys.stderr)
        else:
            print("\n".join(files))
        if args.record_selection and files != [test_select.NOTHING]:
            record_selection(root, bool(files))
    return EXIT_OK
