"""Dated import exceptions: a crossing import recorded with a reason (decision 53)."""

from __future__ import annotations

import datetime
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline, Entry, load_baseline
from agent_practice_sprawl.checks.exceptions import (
    EXCEPTION_SECTION,
    exception_counts,
    proposed_exceptions,
)
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.commands.parser import UNREVIEWED
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.config.model import ImportException
from agent_practice_sprawl.ratchet.seeding import seed_baseline
from agent_practice_sprawl.readers.graph import edge_id
from agent_practice_sprawl.sidecar import ConfigError
from test_compare import make_m
from test_moved_consumers import fake_tools, git

if TYPE_CHECKING:
    from collections.abc import Callable

    from agent_practice_sprawl.config import Config

type GitRepo = Callable[[dict[str, str]], Path]

REASON = "crossed when the core was split in two"
SINCE = datetime.date(2026, 11, 24)
SPLIT_EDGE = edge_id("split", "old", "src/app/old/stays.py")
OTHER_EDGE = edge_id("split", "lib", "src/app/lib/util.py")
BASE_TOML = '[growth]\nmode = "enforce"\n'
NEW_DETAIL = (
    "new [[exception]], not yet accepted; exceptions may only fall: remove it, "
    "or accept every new one with agent-practice-sprawl accept exceptions --reason"
)
ENTRY = (
    f'\n[[exception]]\nedge = "{SPLIT_EDGE}"\nreason = "{REASON}"\nsince = 2026-11-24\n'
)


def cfg_with(*edges: str) -> Config:
    return replace(
        parse_config(BASE_TOML),
        exceptions=tuple(ImportException(edge, REASON, SINCE) for edge in edges),
    )


def lines(cfg: Config, edges: dict[str, int], *accepted: str) -> list[str]:
    """Findings when ``accepted`` exceptions are in the baseline, as text."""
    counts = {
        "edges": edges,
        EXCEPTION_SECTION: exception_counts(cfg)[0].get(EXCEPTION_SECTION, {}),
    }
    known = {EXCEPTION_SECTION: {edge: Entry(1) for edge in accepted}, "edges": {}}
    findings = compare(make_m(counts), Baseline(sections=known), cfg)
    return [f"{f.severity} {f.kind} {f.identity}: {f.detail}" for f in findings]


# Config ---------------------------------------------------------------------


def test_config_reads_an_exception() -> None:
    cfg = parse_config(BASE_TOML + ENTRY)
    assert cfg.exceptions == (ImportException(SPLIT_EDGE, REASON, SINCE),)


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (f'edge = "{SPLIT_EDGE}"\nreason = "too short"\nsince = 2026-11-24', "5 words"),
        (f'edge = "{SPLIT_EDGE}"\nreason = "{REASON}"', "since"),
        (f'edge = "{SPLIT_EDGE}"\nreason = "{REASON}"\nsince = "soon"', "date"),
        (f'reason = "{REASON}"\nsince = 2026-11-24', "edge"),
        (
            f'edge = "{SPLIT_EDGE}"\nreason = "{REASON}"\nsince = 2026-11-24\nwho = 1',
            "unknown key who",
        ),
    ],
)
def test_config_rejects_a_bad_exception(entry: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        _ = parse_config(f"{BASE_TOML}\n[[exception]]\n{entry}\n")


def test_config_rejects_a_repeated_edge() -> None:
    with pytest.raises(ConfigError, match="duplicate exception"):
        _ = parse_config(BASE_TOML + ENTRY + ENTRY)


def test_an_unreviewed_proposal_does_not_load() -> None:
    with pytest.raises(ConfigError, match="5 words"):
        _ = parse_config(
            BASE_TOML + proposed_exceptions([SPLIT_EDGE], UNREVIEWED, SINCE)
        )


# Compare --------------------------------------------------------------------


def test_an_exception_hides_its_edge() -> None:
    assert lines(cfg_with(SPLIT_EDGE), {SPLIT_EDGE: 1}, SPLIT_EDGE) == []


def test_a_new_edge_with_no_exception_still_fails() -> None:
    found = lines(cfg_with(SPLIT_EDGE), {SPLIT_EDGE: 1, OTHER_EDGE: 1}, SPLIT_EDGE)
    assert found == [f"fail edges {OTHER_EDGE}: new import across modules"]


def test_an_exception_not_yet_accepted_fails() -> None:
    edges = {SPLIT_EDGE: 1, OTHER_EDGE: 1}
    found = lines(cfg_with(SPLIT_EDGE, OTHER_EDGE), edges, SPLIT_EDGE)
    assert found == [f"fail {EXCEPTION_SECTION} {OTHER_EDGE}: {NEW_DETAIL}"]


def test_swapping_a_stale_exception_for_a_new_edge_fails() -> None:
    found = lines(cfg_with(OTHER_EDGE), {OTHER_EDGE: 1}, SPLIT_EDGE)
    assert found == [f"fail {EXCEPTION_SECTION} {OTHER_EDGE}: {NEW_DETAIL}"]


def test_a_first_check_seeds_no_exception() -> None:
    cfg = cfg_with(SPLIT_EDGE)
    m = make_m({"edges": {SPLIT_EDGE: 1}, EXCEPTION_SECTION: {SPLIT_EDGE: 1}})
    seeded, warns = seed_baseline(Baseline(sections={"edges": {}}), m, cfg)
    assert seeded.sections[EXCEPTION_SECTION] == {}
    assert f"seeded section {EXCEPTION_SECTION} (0 entries)" in [
        w.detail for w in warns
    ]
    found = [f.identity for f in compare(m, seeded, cfg) if f.severity == "fail"]
    assert found == [SPLIT_EDGE]


def test_a_stale_exception_warns() -> None:
    found = lines(cfg_with(SPLIT_EDGE), {}, SPLIT_EDGE)
    assert found == [
        f"warn exception {SPLIT_EDGE}: stale: this import no longer exists; "
        "remove its [[exception]] from agent-practice-sprawl.toml"
    ]


def test_no_stale_warning_while_the_graph_is_not_judged() -> None:
    m = make_m({EXCEPTION_SECTION: {SPLIT_EDGE: 1}}, unavailable={"graph": "timeout"})
    b = Baseline(sections={EXCEPTION_SECTION: {SPLIT_EDGE: Entry(1)}})
    kinds = {f.kind for f in compare(m, b, cfg_with(SPLIT_EDGE))}
    assert kinds == {"tool-unavailable"}


# End to end: a split in agent-practice-sprawl.toml makes an import inside a module cross ------

PKG = "src/app"
FILES = {
    "AGENTS.md": "# a\n",
    f"{PKG}/__init__.py": "",
    f"{PKG}/old/__init__.py": "",
    f"{PKG}/old/user.py": "from app.old import stays\nfrom app.lib import util\n",
    f"{PKG}/lib/__init__.py": "",
    f"{PKG}/lib/util.py": "VALUE = 1\n",
    f"{PKG}/old/stays.py": "STAYS = 1\n",
}
MODULE = (
    '\n[[module]]\nname = "{0}"\npaths = ["{1}"]\nbudget_lines = 500\nreason = "test"\n'
)
OLD, LIB = MODULE.format("old", f"{PKG}/old/**"), MODULE.format("lib", f"{PKG}/lib/**")
BEFORE = BASE_TOML + OLD + LIB
AFTER = MODULE.format("split", f"{PKG}/old/user.py") + BEFORE


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    code = main(list(argv))
    return code, capsys.readouterr().out


@pytest.fixture
def split(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Path:
    """A committed baseline, then ``old/user.py`` split into module ``split``."""
    root = git_repo({**FILES, "agent-practice-sprawl.toml": BEFORE})
    user = f"{PKG}/old/user.py"
    edges = [[user, f"{PKG}/old/stays.py"], [user, f"{PKG}/lib/util.py"]]
    fake_tools(tmp_path, monkeypatch, edges)
    _ = run(capsys, "check", "--update", "--root", str(root))
    git(root, "add", "-A")
    git(root, "commit", "-qm", "baseline")
    (root / "agent-practice-sprawl.toml").write_text(AFTER, encoding="utf-8")
    git(root, "commit", "-qam", "split user out of old")
    return root


def test_propose_prints_exactly_the_crossing_imports(
    split: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = run(capsys, "check", "--root", str(split), "--no-update")
    assert code == 1
    assert f"FAIL edges {SPLIT_EDGE}: new import across modules" in out
    assert OTHER_EDGE not in out  # crossed before the split, so not proposed
    args = ("exceptions", "--propose", "--reason", REASON, "--root", str(split))
    code, out = run(capsys, *args)
    assert code == 0
    today = datetime.date.today()
    exp = (today + datetime.timedelta(days=90)).isoformat()
    assert out == ENTRY.replace("2026-11-24", today.isoformat()) + f"expires = {exp}\n"


def test_a_proposed_exception_passes_once_its_raise_is_accepted(
    split: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exp = (datetime.date.today() + datetime.timedelta(days=60)).isoformat()
    with (split / "agent-practice-sprawl.toml").open("a", encoding="utf-8") as handle:
        _ = handle.write(ENTRY + f"expires = {exp}\n")
    code, out = run(capsys, "check", "--root", str(split), "--no-update")
    assert code == 1
    assert f"FAIL {EXCEPTION_SECTION} {SPLIT_EDGE}: {NEW_DETAIL}" in out
    assert "FAIL edges" not in out
    assert "INFO exceptions: 1 dated import exception, oldest 2026-11-24" in out
    # Keyed by edge, not position, so removing one changes only its own keys.
    assert f"WARN config-change exception.{SPLIT_EDGE}.since: none -> " in out
    # update first, as each split step does: it saves the traced edges, which
    # a baseline changed since its commit no longer traces.
    assert run(capsys, "update", "--root", str(split))[0] == 0
    assert run(capsys, "check", "--root", str(split), "--no-update")[0] == 1
    args = ("accept", EXCEPTION_SECTION, "--reason", "the split records its crossings")
    code, out = run(capsys, *args, "--root", str(split))
    assert (code, out.count("accepted")) == (0, 1)
    assert out.startswith(f"accepted {EXCEPTION_SECTION} {SPLIT_EDGE}: value 1, ")
    entry = load_baseline(split).sections[EXCEPTION_SECTION][SPLIT_EDGE]
    assert (entry.value, entry.reason) == (1, "the split records its crossings")
    # Uncommitted weakening against HEAD fails in enforce mode until explicitly approved.
    code, out = run(capsys, "check", "--root", str(split), "--no-update")
    assert code == 1
    assert f"FAIL limit-weakening exception.{SPLIT_EDGE}" in out
    digest = out.split("digest ")[1].split(";")[0]
    code, out = run(
        capsys,
        "check",
        "--root",
        str(split),
        "--no-update",
        "--approve-weakening",
        digest,
    )
    assert (code, "FAIL" in out) == (0, False), out
    _, out = run(capsys, "exceptions", "--root", str(split))
    assert out == f"2026-11-24 (expires {exp}) {SPLIT_EDGE}: {REASON}\n"


def test_accept_without_an_identity_only_takes_exceptions(
    split: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = ("accept", "edges", "--reason", "the split records its crossings")
    assert main([*args, "--root", str(split)]) == 2
    assert "needs an identity" in capsys.readouterr().err
    args = ("accept", EXCEPTION_SECTION, "--reason", "the split records its crossings")
    assert main([*args, "--root", str(split)]) == 2
    assert "no new identity" in capsys.readouterr().err
