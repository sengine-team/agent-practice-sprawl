"""A new module's scope signals are reported as warnings on its first check."""

from __future__ import annotations

from itertools import pairwise
from typing import TYPE_CHECKING

from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.ratchet.seeding import seed_baseline
from agent_practice_sprawl.readers.graph import FileEdge
from agent_practice_sprawl.scope.findings import REFACTOR_ADVICE
from test_scope_compare import (
    CHARTER,
    EMPTY_SCOPE,
    add_module,
    export,
    git,
    imports,
    make_cfg,
    module,
    run_cli,
    scope_m,
    scoped_repo,
)

if TYPE_CHECKING:
    from pathlib import Path

    import pytest
    from test_scope_compare import GitRepo

PRICES = [f"prices/{n}.py" for n in "abcde"]  # 5 isolated files: ratio 1.00


def test_new_module_reports_its_scope_signals_as_warns_on_first_check() -> None:
    cfg = make_cfg(
        module("svc", owns=CHARTER),
        module("web", owns=CHARTER),
        module("prices", owns=CHARTER),
        mode="enforce",
    )
    m = scope_m(
        cfg,
        files=["svc/a.py", "web/v.py", *PRICES],
        edges=[FileEdge("web/v.py", "prices/a.py")],
        matches=[imports("prices/b.py", "subprocess"), export("prices/c.py")],
    )
    seeded, found = seed_baseline(EMPTY_SCOPE, m, cfg)
    # The new public surface is left out: it only fires on growth.
    assert [f.detail for f in found if f.identity == "prices"] == [
        "seeded new module prices; scope signals on its first check: "
        "clusters (2): 5 clusters over 5 files (ratio 1.00), "
        "capability subprocess (2), consumer web (1); "
        f"score 5; refactor-due starts at 3. {REFACTOR_ADVICE}"
    ]
    assert {f.severity for f in found} == {"warn"}
    assert [f for f in compare(m, seeded, cfg) if f.severity == "fail"] == []


def test_new_module_with_no_signals_is_only_seeded() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER), module("prices", owns=CHARTER))
    m = scope_m(cfg, files=["svc/a.py", "prices/a.py"])
    _seeded, found = seed_baseline(EMPTY_SCOPE, m, cfg)
    assert [f.detail for f in found if f.identity == "prices"] == [
        "seeded new module prices"
    ]


def test_two_big_clusters_in_a_new_module_are_a_signal() -> None:
    cfg = make_cfg(module("svc", owns=CHARTER), module("prices", owns=CHARTER))
    files = [f"prices/{n}.py" for n in "abcdefghij"]  # ratio 0.20 does not fire
    edges = [FileEdge(a, b) for a, b in pairwise(files)]
    edges.remove(FileEdge("prices/e.py", "prices/f.py"))
    m = scope_m(cfg, files=["svc/a.py", *files], edges=edges)
    _seeded, found = seed_baseline(EMPTY_SCOPE, m, cfg)
    assert [f.detail for f in found if f.identity == "prices"] == [
        "seeded new module prices; scope signals on its first check: "
        "clusters (2): 2 clusters of 3+ files; score 2; refactor-due starts at 3."
    ]


def test_first_check_warns_once_and_never_fails(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = scoped_repo(git_repo, monkeypatch)
    assert run_cli(capsys, "init", "--root", str(root))[0] == 0
    toml = root / "agent-practice-sprawl.toml"
    text = toml.read_text(encoding="utf-8")
    toml.write_text(text.replace('"observe"', '"enforce"'), encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "agent-practice-sprawl")
    write_prices(root)
    add_module(root, "prices")
    code, out = run_cli(capsys, "check", "--update", "--root", str(root))
    assert code == 0
    assert "FAIL" not in out
    assert (
        "WARN scope prices: seeded new module prices; scope signals on its "
        "first check: clusters (2): 5 clusters over 5 files (ratio 1.00); "
        "score 2"
    ) in out
    _code, out = run_cli(capsys, "check", "--root", str(root))
    assert "first check" not in out


def write_prices(root: Path) -> None:
    (root / "prices").mkdir()
    (root / "prices" / "__init__.py").write_text("", encoding="utf-8")
    for path in PRICES:
        (root / path).write_text("x = 1\n", encoding="utf-8")
