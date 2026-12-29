from __future__ import annotations

import json
import subprocess
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest
from agent_practice_sprawl.baseline import (
    BASELINE_PATH,
    BaselineError,
    parse_baseline,
    write_baseline_bytes,
)
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.commands import common, prune_accepted, prune_edges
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
    monkeypatch.setattr(prune_edges, "measure", Mock(return_value=measured))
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
    monkeypatch.setattr(prune_edges, "measure", Mock(return_value=measured))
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
    monkeypatch.setattr(prune_edges, "measure", Mock(return_value=measured))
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


COGNITIVE = "smell-cognitive-complexity"
SUPPRESSION = "smell-suppression"
FIXED = "app.py::fixed"
LIVE = "app.py::live"
SEEDED = "app.py::seeded"
SOURCE = "def fixed():\n    return 1\n\ndef live():\n    return 2\n"
FIXED_ROW = (
    f'"{FIXED}" : {{ "value": 3, "accepted": "2026-12-01", "reason": "resolved" }}'
)
LIVE_ROW = (
    f'"{LIVE}":{{"value":2,"accepted":"2026-12-01","expires":"2027-03-01","extra":9}}'
)
SEEDED_ROW = f'"{SEEDED}":{{"value":1,"reason":"seeded"}}'
PRUNE_SMELLS = ("prune-accepted", "--section", COGNITIVE, "--section", SUPPRESSION)


def smell_baseline(origin: str | None = None) -> str:
    anchor = "" if origin is None else f', "identity_origin":"{origin}"'
    return (
        ' \r\n{"version":1,"graph_rule":1,"unknown":{"keep":true}, "sections": {'
        f'"{SUPPRESSION}":{{\r\n {LIVE_ROW},\r\n {FIXED_ROW}\r\n}},'
        f'"{COGNITIVE}":{{\r\n {FIXED_ROW},\r\n {LIVE_ROW}, {SEEDED_ROW}\r\n}},'
        f'"lines":{{}}, "other":{{{FIXED_ROW}}}, "edges":{{{STALE_EDGE}}}}},'
        '"first_seen":{"other":{"a":{"date":"2026-01-01","value":1}}}'
        f"{anchor}}}\r\n"
    )


def smell_measurement() -> Measurement:
    return Measurement(
        {},
        {COGNITIVE: {LIVE: 1}, SUPPRESSION: {LIVE: 1}, "lines": {"new.py": 10}},
        {"all_ids:smells": [FIXED, LIVE]},
        {},
        {},
        {
            "smells": [COGNITIVE, SUPPRESSION],
            "astgrep": [],
            "smells-astgrep": [],
            "smells-python": [],
            "lizard": ["functions"],
            "fixture": ["lines"],
        },
    )


def commit_path(repo: Path, path: Path) -> None:
    subprocess.run(["git", "add", "--", str(path)], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "fixture"], cwd=repo, check=True)


@pytest.mark.parametrize("both", [True, False])
def test_prune_accepted_retains_exact_survivors_and_strict_checks(
    git_repo: GitRepo,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    *,
    both: bool,
) -> None:
    repo = git_repo(
        {
            "app.py": SOURCE,
            "agent-practice-sprawl.toml": '[growth]\nmode = "enforce"\n[sections.lines]\nseverity = "fail"\n',
        }
    )
    origin = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=repo, text=True
    ).strip()
    path = repo / BASELINE_PATH
    path.parent.mkdir()
    original = smell_baseline(origin)
    path.write_bytes(original.encode())
    path.chmod(0o640)
    commit_path(repo, BASELINE_PATH)
    monkeypatch.setattr(common, "measure", Mock(return_value=smell_measurement()))
    selection = PRUNE_SMELLS if both else PRUNE_SMELLS[:3]
    args = (*selection, "--root", str(repo))
    preview = go(capsys, *args, "--dry-run")
    assert preview == (0, (FIXED_ROW + "\n") * (2 if both else 1), "")
    assert path.read_bytes() == original.encode()
    assert go(capsys, *args) == preview
    expected = original.replace(f"\r\n {FIXED_ROW},", "", 1)
    if both:
        expected = expected.replace(f",\r\n {FIXED_ROW}", "", 1)
    assert path.read_bytes() == expected.encode()
    assert path.stat().st_mode & 0o777 == 0o640
    assert parse_baseline(expected).identity_origin == origin
    assert go(capsys, *args) == (0, "", "")

    path.write_bytes(expected.replace("2027-03-01", "2027-03-02", 1).encode())
    code, out, err = go(
        capsys,
        "check",
        "--root",
        str(repo),
        "--no-update",
        "--strict",
        "--format",
        "json",
    )
    assert (code, err) == (1, "")
    failures = {
        (row["kind"], row["identity"])
        for row in json.loads(out)["findings"]
        if row["severity"] == "fail"
    }
    assert ("limit-weakening", f"baseline:{SUPPRESSION}/{LIVE}.expires") in failures
    assert ("lines", "new.py") in failures


def spoil_measurement(measured: Measurement, scenario: str) -> None:
    """Leave out what the scenario says the measurement lacks."""
    if scenario == "unavailable":
        measured.unavailable["smells-python"] = "timeout"
    elif scenario == "skipped":
        measured.sections_by_source["smells"].remove(COGNITIVE)
    elif scenario == "missing-counts":
        del measured.counts[COGNITIVE]
    elif scenario == "unparsed":
        measured.extra["unparsed-paths"] = {"complexipy": ["app.py"]}
    elif scenario == "no-position-data":
        measured.extra.clear()
    elif scenario == "missing-position":
        measured.extra["all_ids:smells"] = [LIVE]
    elif scenario == "overload":
        measured.function_metrics[f"{FIXED}#2"] = (1, 1)


def change_repo(repo: Path, scenario: str) -> None:
    """Bring the checkout into the state the scenario names."""
    if scenario == "renamed":
        subprocess.run(["git", "mv", "app.py", "moved.py"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-qm", "rename"], cwd=repo, check=True)
    elif scenario == "dirty":
        (repo / "app.py").write_text("changed\n", encoding="utf-8")
    elif scenario == "changed-policy":
        config = repo / "agent-practice-sprawl.toml"
        config.write_text(
            "[smells.cognitive-complexity]\nthreshold = 20\n", encoding="utf-8"
        )
        commit_path(repo, config)


@pytest.mark.parametrize(
    ("scenario", "problem"),
    [
        ("unavailable", "complete combined smell measurement"),
        ("skipped", "complete combined smell measurement"),
        ("missing-counts", "complete combined smell measurement"),
        ("unparsed", "unparsed paths"),
        ("no-position-data", "stable measured place"),
        ("missing-position", "stable measured place"),
        ("overload", "stable measured place"),
        ("duplicate", "duplicate JSON keys"),
        ("renamed", "pending identity moves"),
        ("unverified-history", "identity history"),
        ("changed-policy", "smell settings changed"),
        ("dirty", "clean app checkout"),
        ("snapshot-changed", "checkout or config changed"),
        ("config-changed", "checkout or config changed"),
        ("baseline-changed", "baseline changed"),
        ("preview-changed", "baseline changed"),
    ],
)
def test_prune_accepted_refuses_uncertainty(
    git_repo: GitRepo,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
    problem: str,
) -> None:
    original = smell_baseline("a" * 40 if scenario == "unverified-history" else None)
    if scenario == "duplicate":
        original = original.replace(FIXED_ROW, f"{FIXED_ROW},{FIXED_ROW}", 1)
    repo = git_repo(
        {
            str(BASELINE_PATH): original,
            "app.py": SOURCE,
            "agent-practice-sprawl.toml": "",
        }
    )
    path = repo / BASELINE_PATH
    measured = smell_measurement()
    spoil_measurement(measured, scenario)
    change_repo(repo, scenario)

    expected = original.encode()

    def measure_with_change(*_args: object, **_kwargs: object) -> Measurement:
        nonlocal expected
        if scenario == "snapshot-changed":
            (repo / "app.py").write_text("changed\n", encoding="utf-8")
            commit_path(repo, repo / "app.py")
        elif scenario == "config-changed":
            (repo / "agent-practice-sprawl.toml").write_text(
                "# changed\n", encoding="utf-8"
            )
        elif scenario == "preview-changed":
            expected += b" "
            path.write_bytes(expected)
        return measured

    def competing_write(*_args: object, **_kwargs: object) -> None:
        nonlocal expected
        expected += b" "
        path.write_bytes(expected)
        write_baseline_bytes(path, b"", expected=original.encode())

    monkeypatch.setattr(common, "measure", measure_with_change)
    if scenario == "baseline-changed":
        monkeypatch.setattr(prune_accepted, "write_baseline_bytes", competing_write)
    args = (*PRUNE_SMELLS, "--root", str(repo))
    if scenario == "preview-changed":
        args = (*args, "--dry-run")
        # Preserve history discovery so the competing edit is detected by preview.
        from agent_practice_sprawl.ratchet import moves

        head = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=repo, text=True
        ).strip()
        monkeypatch.setattr(moves, "baseline_commit", lambda *_args: head)
    code, out, err = go(capsys, *args)
    assert (code, out) == (2, "")
    assert problem in err
    assert path.read_bytes() == expected


@pytest.mark.parametrize(
    "selection", [(), ("--section", "edges"), ("--section", COGNITIVE + "-full")]
)
def test_prune_accepted_requires_explicit_supported_sections(
    capsys: pytest.CaptureFixture[str], selection: tuple[str, ...]
) -> None:
    code, out, err = go(capsys, "prune-accepted", *selection)
    assert (code, out) == (2, "")
    assert "--section" in err


def test_prune_accepted_measures_clean_functions(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    original = smell_baseline()
    repo = git_repo(
        {
            str(BASELINE_PATH): original,
            "app.py": SOURCE,
            "agent-practice-sprawl.toml": "",
        }
    )
    assert go(capsys, *PRUNE_SMELLS, "--root", str(repo), "--dry-run") == (
        0,
        (LIVE_ROW + "\n" + FIXED_ROW + "\n") + (FIXED_ROW + "\n" + LIVE_ROW + "\n"),
        "",
    )


def test_prune_accepted_writes_only_resolved_sidecar(
    git_repo: GitRepo,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = git_repo({str(BASELINE_PATH): smell_baseline(), "app.py": SOURCE})
    sidecar = tmp_path / "sidecar"
    path = sidecar / BASELINE_PATH
    path.parent.mkdir(parents=True)
    origin = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=repo, text=True
    ).strip()
    path.write_bytes(smell_baseline(origin).encode())
    (sidecar / "agent-practice-sprawl.toml").write_text("", encoding="utf-8")
    monkeypatch.setattr(common, "measure", Mock(return_value=smell_measurement()))
    args = (*PRUNE_SMELLS, "--root", str(repo), "--sidecar", str(sidecar))
    assert (
        go(capsys, *args, "--dry-run")
        == go(capsys, *args)
        == (0, (FIXED_ROW + "\n") * 2, "")
    )
    assert path.read_bytes().count(FIXED_ROW.encode()) == 1
    assert (repo / BASELINE_PATH).read_bytes() == smell_baseline().encode()
