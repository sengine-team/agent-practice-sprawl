"""Generated-artifact drift: each declared generator reruns in a scratch worktree."""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING, NamedTuple

import pytest
from agent_practice_sprawl.contracts.check import contract_detail, contract_drift
from agent_practice_sprawl.contracts.generated import Drift, generated_drift

if TYPE_CHECKING:
    from pathlib import Path


class Generator(NamedTuple):
    name: str
    command: tuple[str, ...]
    outputs: tuple[str, ...]
    inputs: tuple[str, ...] = ()
    tier: str = "fast"


GEN = """\
import pathlib, sys
out = pathlib.Path("gen")
out.mkdir(exist_ok=True)
for name in pathlib.Path("spec.txt").read_text().split():
    (out / f"{name}.txt").write_text(f"generated {name}\\n")
"""


def git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True)  # fmt: skip
    return done.stdout.strip()


def commit_all(root: Path) -> str:
    git(root, "add", "-A")
    git(root, "commit", "-qm", "c")
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "master")
    git(repo, "config", "user.email", "t@example.invalid")
    git(repo, "config", "user.name", "t")
    (repo / "gen.py").write_text(GEN, encoding="utf-8")
    (repo / "spec.txt").write_text("a b\n", encoding="utf-8")
    (repo / "gen").mkdir()
    for name in ("a", "b"):
        (repo / "gen" / f"{name}.txt").write_text(
            f"generated {name}\n", encoding="utf-8"
        )
    commit_all(repo)
    return repo


def make(*command: str, inputs: tuple[str, ...] = (), tier: str = "fast") -> Generator:
    return Generator("client", command or (sys.executable, "gen.py"), ("gen/**",), inputs, tier)  # fmt: skip


def run(
    root: Path, gen: Generator, base: str | None = None, *, full: bool = True
) -> Drift:
    found = generated_drift(root, (gen,), 30, base, full=full)
    assert isinstance(found, Drift)
    return found


def test_fresh_output_is_clean(root: Path) -> None:
    assert run(root, make()).counts == {}


def test_stale_missing_and_orphan_fire(root: Path) -> None:
    (root / "gen" / "a.txt").write_text("hand edit\n", encoding="utf-8")
    (root / "gen" / "zombie.txt").write_text("old\n", encoding="utf-8")
    (root / "spec.txt").write_text("a b c\n", encoding="utf-8")
    assert run(root, make()).counts == {
        "generated:client::gen/a.txt: stale": 1,
        "generated:client::gen/c.txt: missing": 1,
        "generated:client::gen/zombie.txt: orphan": 1,
    }


def test_line_endings_are_normalized(root: Path) -> None:
    (root / "gen" / "a.txt").write_bytes(b"generated a\r\n")
    assert run(root, make()).counts == {}


def test_checkout_is_unchanged(root: Path) -> None:
    (root / "spec.txt").write_text("a b c\n", encoding="utf-8")
    before = git(root, "status", "--porcelain")
    run(root, make())
    assert git(root, "status", "--porcelain") == before
    assert not (root / "gen" / "c.txt").exists()
    assert git(root, "worktree", "list").count("\n") == 0


@pytest.mark.parametrize(
    ("command", "expect"),
    [((sys.executable, "-c", "raise SystemExit(3)"), "exit 3"),
     ((sys.executable, "-c", "import time; time.sleep(5)"), "timed out")],
)  # fmt: skip
def test_failure_is_tool_unavailable(
    root: Path, command: tuple[str, ...], expect: str
) -> None:
    found = generated_drift(root, (make(*command),), 1, None)
    assert not isinstance(found, Drift)
    assert not found.ok
    assert expect in found.error
    assert "client" in found.error


def test_missing_tool_is_tool_unavailable(root: Path) -> None:
    found = generated_drift(root, (make("no-such-generator-tool"),), 5, None)
    assert not isinstance(found, Drift)
    assert not found.ok


def test_inputs_skip_an_untouched_entry(root: Path) -> None:
    base = git(root, "rev-parse", "HEAD")
    (root / "gen" / "a.txt").write_text("hand edit\n", encoding="utf-8")
    commit_all(root)
    (root / "other.txt").write_text("x\n", encoding="utf-8")
    head = git(root, "rev-parse", "HEAD")
    skipped = run(root, make(inputs=("spec.txt",)), head)
    assert skipped.counts == {}
    assert skipped.carry == ("generated:client::",)
    touched = run(root, make(inputs=("spec.txt",)), base)
    assert touched.counts == {"generated:client::gen/a.txt: stale": 1}


def test_full_tier_is_skipped_in_fast_tier(root: Path) -> None:
    (root / "gen" / "a.txt").write_text("hand edit\n", encoding="utf-8")
    fast = run(root, make(tier="full"), full=False)
    assert fast.counts == {}
    assert fast.carry == ("generated:client::",)
    assert run(root, make(tier="full")).counts == {
        "generated:client::gen/a.txt: stale": 1
    }


def test_contract_drift_joins_generated_findings(root: Path) -> None:
    (root / "gen" / "a.txt").write_text("hand edit\n", encoding="utf-8")
    found = contract_drift(root, (), (), None, (make(),), 30)
    assert isinstance(found, Drift)
    assert found.counts == {"generated:client::gen/a.txt: stale": 1}
    detail = contract_detail("contract-drift", "generated:client::gen/a.txt: stale")
    assert detail is not None
    assert "regenerate" in detail
