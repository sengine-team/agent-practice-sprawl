from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from agent_practice_sprawl import cli as cli_module
from agent_practice_sprawl.baseline import (
    BASELINE_PATH,
    BaselineError,
    write_baseline_bytes,
)
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.records import Measurement

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

type GitRepo = Callable[[dict[str, str]], Path]


def go(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


PRUNE_PREFIX = (
    ' \r\n{"version": 1,"graph_rule":1,"unknown":{"edges":{"ignore":1}},\r\n'
    ' "sections": {"functions":{"é::f":{"value":11}}, "\\u0065dges": {'
)
PRUNE_SUFFIX = (
    '\r\n}, "boundary-edges":{"a::b":{"value":1}}},'
    '"first_seen":{"pairs":{"a":{"date":"2026-01-01","value":1}}}}\r\n'
)
STALE_EDGE = '"a -> b : stale.py" : { "value": 1, "reason": "old } \\" reason" }'
LIVE_EDGE = '"a -> b : live.py":{"value":1,"accepted":"2026-12-01","unknown":9}'


@pytest.mark.parametrize("keep_live", [True, False])
def test_prune_edges_preserves_bytes_and_matches_preview(
    git_repo: GitRepo,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    *,
    keep_live: bool,
) -> None:
    original = PRUNE_PREFIX + "\r\n " + STALE_EDGE + ",\r\n " + LIVE_EDGE + PRUNE_SUFFIX
    repo = git_repo({str(BASELINE_PATH): original, "agent-practice-sprawl.toml": ""})
    path = repo / BASELINE_PATH
    live = {"a -> b : new.py": 1}
    if keep_live:
        live["a -> b : live.py"] = 1
    extra = (
        {}
        if keep_live
        else {
            "graph_unpackaged_python": 1,
            "declared-imports": ["a -> b : stale.py", "a -> b : live.py"],
        }
    )
    measured = Measurement(
        {}, {"edges": live, "other": {"seed": 1}}, extra, {}, {}, {"graph": ["edges"]}
    )
    monkeypatch.setattr(cli_module, "measure", Mock(return_value=measured))
    args = ("prune-edges", "--root", str(repo))
    preview = go(capsys, *args, "--dry-run")
    listing = STALE_EDGE + "\n" + ("" if keep_live else LIVE_EDGE + "\n")
    assert preview == (0, listing, ""), preview
    assert path.read_bytes() == original.encode()
    assert go(capsys, *args) == preview
    kept = "\r\n " + LIVE_EDGE if keep_live else ""
    assert path.read_bytes() == (PRUNE_PREFIX + kept + PRUNE_SUFFIX).encode()


@pytest.mark.parametrize(
    ("extra", "unavailable", "problem"),
    [
        ({}, {"graph": "timed out"}, "successful import graph"),
        ({"graph-notes": ["package was skipped"]}, {}, "complete import graph"),
        ({"unparsed-paths": {"ruff": ["app.py"]}}, {}, "complete import graph"),
        ({}, {}, "duplicate JSON keys"),
    ],
)
def test_prune_edges_refuses_uncertain_removals(
    git_repo: GitRepo,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    extra: dict[str, object],
    unavailable: dict[str, str],
    problem: str,
) -> None:
    rows = ", ".join([STALE_EDGE] * (2 if "duplicate" in problem else 1))
    original = PRUNE_PREFIX + rows + PRUNE_SUFFIX
    repo = git_repo({str(BASELINE_PATH): original, "agent-practice-sprawl.toml": ""})
    measured = Measurement(
        {}, {"edges": {}}, extra, {}, unavailable, {"graph": ["edges"]}
    )
    monkeypatch.setattr(cli_module, "measure", Mock(return_value=measured))
    code, out, error = go(capsys, "prune-edges", "--root", str(repo))
    assert (code, out) == (2, "")
    assert problem in error
    assert (repo / BASELINE_PATH).read_bytes() == original.encode()


def test_prune_edges_refuses_pending_path_move(
    git_repo: GitRepo,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = PRUNE_PREFIX + STALE_EDGE + PRUNE_SUFFIX
    repo = git_repo(
        {
            str(BASELINE_PATH): original,
            "agent-practice-sprawl.toml": '[growth]\nmode = "observe"\n',
            "stale.py": "x = 1\n",
        }
    )
    subprocess.run(["git", "mv", "stale.py", "moved.py"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "rename"], cwd=repo, check=True)
    measured = Measurement({}, {"edges": {}}, {}, {}, {}, {"graph": ["edges"]})
    monkeypatch.setattr(cli_module, "measure", Mock(return_value=measured))
    code, out, error = go(capsys, "prune-edges", "--root", str(repo))
    assert (code, out) == (2, "")
    assert "pending identity moves" in error
    assert (repo / BASELINE_PATH).read_bytes() == original.encode()


def test_prune_write_refuses_a_competing_baseline_edit(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline.json"
    baseline.write_bytes(b"concurrent content")
    with pytest.raises(BaselineError, match="baseline changed during prune"):
        write_baseline_bytes(baseline, b"pruned content", expected=b"original content")
    assert baseline.read_bytes() == b"concurrent content"
    assert list(tmp_path.iterdir()) == [baseline]
