"""Tests for one portfolio scan: the repos in, the snapshot body out."""

from __future__ import annotations

import json
from datetime import timedelta
from itertools import pairwise
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.portfolio import (
    code_steps,
    supply_steps,
)
from agent_practice_sprawl.portfolio.code_steps import commit_history
from agent_practice_sprawl.portfolio.deps.osv import Advisory
from agent_practice_sprawl.portfolio.deps.supply import CopiedFile, CopiedScan
from agent_practice_sprawl.portfolio.reuse.clones import groups_from_pairs
from agent_practice_sprawl.portfolio.reuse.helper_scan import HelperScan
from agent_practice_sprawl.portfolio.run_state import Clock
from agent_practice_sprawl.portfolio.scan import scan
from agent_practice_sprawl.portfolio.tools.repos import Portfolio, discover
from agent_practice_sprawl.readers.tool_result import ToolResult, failed
from conftest import FAKE_TOOL
from test_clones import BLOCK
from test_repos import NOW, cfg, clone, commit_in, git, make_repo

if TYPE_CHECKING:
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.portfolio.deps.packages import Candidate
    from agent_practice_sprawl.portfolio.reuse.clones import CloneGroup
    from agent_practice_sprawl.portfolio.tools.farm import Farm
    from agent_practice_sprawl.portfolio.tools.scancache import ScanCache

FIXTURES = Path(__file__).parents[1] / "fixtures"
SIZER_JSON = {
    "uniqueCommitSize": {"value": 1, "levelOfConcern": 0.1},
    "uniqueTreeSize": {"value": 2, "levelOfConcern": 0.1},
    "uniqueBlobSize": {"value": 3, "levelOfConcern": 0.1},
}
AGENT_PRACTICE_SPRAWL_TOML = '[growth]\nsource = ["**"]\ntests = ["tests/**"]\n'


def shared_pairs(_farm: Path, index: dict[str, tuple[str, str]]) -> list[CloneGroup]:
    """Stand-in for jscpd: every repo's ``lib/shared.py`` is one copied block."""
    shared = sorted(
        name for name, (_, path) in index.items() if path == "lib/shared.py"
    )
    pairs = [((a, 1, 20), (b, 1, 20)) for a, b in pairwise(shared)]
    return groups_from_pairs(pairs, index)


def no_helpers(_farm: Farm, _dest: Path) -> HelperScan:
    return HelperScan([], [])


@pytest.fixture
def quiet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fast stand-ins for jscpd, the helper scan and git-sizer."""
    monkeypatch.setattr(code_steps, "cross_repo_groups", shared_pairs)
    monkeypatch.setattr(code_steps, "scan_helpers", no_helpers)
    monkeypatch.setattr(supply_steps, "copied_files", lambda *_args: CopiedScan([]))
    monkeypatch.setattr(supply_steps, "vulnerabilities", lambda *_args: [])
    output = tmp_path / "sizer.json"
    output.write_text(json.dumps(SIZER_JSON), encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_GIT_SIZER", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(output))


def run_scan(found: Portfolio, farm: Path) -> dict[str, object]:
    farm.mkdir()
    return scan(found, NOW, farm, Clock())


def ids(snapshot: dict[str, object], key: str) -> list[object]:
    items = snapshot[key]
    assert isinstance(items, list)
    return [item["id"] for item in items if isinstance(item, dict)]


def test_ids_stay_put_when_another_clone_becomes_newest(
    tmp_path: Path, quiet: None
) -> None:
    root = tmp_path / "w"
    old = NOW - timedelta(days=9)
    first = make_repo(
        root / "story-tool", {"lib/shared.py": BLOCK, "a.py": "a = 1\n"}, old
    )
    draft = clone(first, root / "story-tool-draft")
    audit = clone(first, root / "story-tool-audit")
    make_repo(root / "other", {"lib/shared.py": BLOCK, "o.py": "o = 1\n"})
    commit_in(draft, "draft.py", NOW - timedelta(days=3))
    before = run_scan(discover(cfg(root), NOW), tmp_path / "farm1")
    commit_in(audit, "audit.py", NOW - timedelta(days=2))
    after = run_scan(discover(cfg(root), NOW), tmp_path / "farm2")
    for key in ("repos", "clone_groups", "history"):
        assert ids(before, key) == ids(after, key), key
    assert ids(after, "repos") == ["other", "story-tool"]
    assert len(ids(after, "clone_groups")) == 1
    repos = after["repos"]
    assert isinstance(repos, list)
    entry = repos[1]
    assert isinstance(entry, dict)
    assert entry["path"] == str(audit)
    assert entry["clones"] == 3
    assert entry["root_commit"] == git(first, "rev-list", "--max-parents=0", "HEAD")


def test_link_outside_the_scanned_repos_is_in_the_snapshot(
    tmp_path: Path, quiet: None
) -> None:
    root = tmp_path / "w"
    make_repo(root / "gamma", {"src/g.py": "g = 1\n"})
    alpha = make_repo(root / "alpha", {"a.py": "x = 1\n"})
    (alpha / "g").symlink_to("../gamma/src")
    git(alpha, "add", "-A")
    git(alpha, "commit", "-q", "-m", "link")
    snapshot = run_scan(discover(cfg(root, "gamma"), NOW), tmp_path / "farm")
    links = snapshot["links"]
    assert isinstance(links, list)
    (link,) = links
    assert isinstance(link, dict)
    assert (link["into"], link["outside"]) == ("gamma", True)


def many_commits(path: Path, count: int) -> Path:
    repo = make_repo(path, {"a/x.py": "x = 0\n"})
    for n in range(count):
        commit_in(repo, f"f{n}.py", NOW - timedelta(days=1))
    return repo


def test_commit_history_tells_failure_from_too_little(tmp_path: Path) -> None:
    busy = many_commits(tmp_path / "busy", 21)
    commits = commit_history(busy)
    assert isinstance(commits, list)
    assert len(commits) == 22
    assert commit_history(make_repo(tmp_path / "young")) is None
    shallow = tmp_path / "shallow"
    git(tmp_path, "clone", "-q", "--depth", "1", f"file://{busy}", str(shallow))
    assert commit_history(shallow) is None
    (tmp_path / "plain").mkdir()
    assert isinstance(commit_history(tmp_path / "plain"), ToolResult)


def test_commit_history_failure_after_the_count_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    busy = many_commits(tmp_path / "busy", 21)
    monkeypatch.setattr(code_steps, "commit_file_sets", lambda *_args, **_kwargs: None)
    failed = commit_history(busy)
    assert isinstance(failed, ToolResult)
    assert "git log" in failed.error


def test_split_history_failure_marks_splits_unscanned(
    tmp_path: Path, quiet: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "w"
    many_commits(root / "busy", 21)
    make_repo(root / "young", {"y.py": "y = 1\n"})
    monkeypatch.setattr(code_steps, "commit_file_sets", lambda *_args, **_kwargs: None)
    snapshot = run_scan(discover(cfg(root), NOW), tmp_path / "farm")
    scanned = snapshot["scanned"]
    assert isinstance(scanned, dict)
    assert scanned["splits"] is False
    unavailable = snapshot["unavailable"]
    assert isinstance(unavailable, list)
    assert [(u["repo"], u["tool"]) for u in unavailable if isinstance(u, dict)] == [
        ("busy", "git")
    ]


def test_too_few_commits_leaves_splits_scanned(tmp_path: Path, quiet: None) -> None:
    root = tmp_path / "w"
    make_repo(root / "young", {"y.py": "y = 1\n"})
    snapshot = run_scan(discover(cfg(root), NOW), tmp_path / "farm")
    assert snapshot["scanned"] == {
        "clone_groups": True,
        "helper_groups": True,
        "package_candidates": True,
        "splits": True,
        "links": True,
        "history": True,
        "copied_files": True,
        "vulnerabilities": True,
    }


def test_size_cap_is_a_note_and_a_failed_listing_pauses(
    tmp_path: Path, quiet: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "w"
    make_repo(root / "big", {"big.py": "x = 1\n" * 100})
    make_repo(root / "small", {"s.py": "s = 1\n"})
    monkeypatch.setattr(
        "agent_practice_sprawl.portfolio.tools.farm.MAX_REPO_BYTES", 100
    )
    found = discover(cfg(root), NOW)
    snapshot = run_scan(found, tmp_path / "farm")
    assert snapshot["skipped"] == [
        {"repo": "big", "reason": "source over 0 MB", "transient": False}
    ]
    scanned = snapshot["scanned"]
    assert isinstance(scanned, dict)
    assert scanned["clone_groups"] is True
    assert scanned["package_candidates"] is True

    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_GIT", "agent-practice-sprawl-test-no-git")
    paused = run_scan(found, tmp_path / "farm2")
    scanned = paused["scanned"]
    assert isinstance(scanned, dict)
    assert scanned["clone_groups"] is False
    assert scanned["helper_groups"] is False
    assert scanned["package_candidates"] is False


def test_tsconfig_files_reach_the_farm(
    tmp_path: Path, quiet: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "w"
    make_repo(
        root / "web",
        {
            "agent-practice-sprawl.toml": AGENT_PRACTICE_SPRAWL_TOML,
            "tsconfig.json": '{"extends": "./tsconfig.base.json"}\n',
            "tsconfig.base.json": "{}\n",
            "app/tsconfig.app.json": "{}\n",
            "app/main.ts": "export const x = 1;\n",
            "node_modules/dep/tsconfig.json": "{}\n",
            "notes.json": "{}\n",
        },
    )
    seen: list[dict[str, str]] = []

    def record(folder: Path, _cfg: Config) -> list[Candidate]:
        seen.append(
            {
                p.relative_to(folder).as_posix(): p.read_text(encoding="utf-8")
                for p in folder.rglob("*.json")
                if p.is_file()
            }
        )
        return []

    monkeypatch.setattr(code_steps, "package_candidates", record)
    run_scan(discover(cfg(root), NOW), tmp_path / "farm")
    assert seen == [
        {
            "app/tsconfig.app.json": "{}\n",
            "tsconfig.base.json": "{}\n",
            "tsconfig.json": '{"extends": "./tsconfig.base.json"}\n',
        }
    ]


def test_supply_findings_are_in_the_snapshot_with_timings(
    tmp_path: Path, quiet: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "w"
    make_repo(root / "app", {"a.py": "a = 1\n", "uv.lock": "locked\n"})
    seen: list[Path] = []

    def copies(
        folder: Path, _cfg: Config, _cache: ScanCache | None = None
    ) -> CopiedScan:
        seen.append(folder)
        return CopiedScan([CopiedFile("a.py", ("Acme",), ("MIT",))], unreadable=2)

    def advisories(folder: Path) -> list[Advisory]:
        assert (folder / "uv.lock").read_text(encoding="utf-8") == "locked\n"
        return [Advisory("PyPI", "jinja2", "3.1.2", "GHSA-1", "bad", "uv.lock")]

    monkeypatch.setattr(supply_steps, "copied_files", copies)
    monkeypatch.setattr(supply_steps, "vulnerabilities", advisories)
    clock = Clock()
    farm = tmp_path / "farm"
    farm.mkdir()
    found = discover(cfg(root), NOW)
    snapshot = scan(found, NOW, farm, clock)
    assert snapshot["copied_files"] == [
        {
            "id": "app",
            "repo": "app",
            "files": [["a.py", ["Acme"], ["MIT"]]],
            "unreadable": 2,
        }
    ]
    assert snapshot["vulnerabilities"] == [
        {
            "id": "app",
            "repo": "app",
            "advisories": [["PyPI", "jinja2", "3.1.2", "GHSA-1", "bad", "uv.lock"]],
        }
    ]
    assert seen == [farm.resolve() / "app"]
    assert {"scancode", "osv-scanner"} <= set(clock.spent)


def test_failed_supply_tools_pause_instead_of_reset(
    tmp_path: Path, quiet: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "w"
    make_repo(root / "app", {"a.py": "a = 1\n", "uv.lock": "locked\n"})
    monkeypatch.setattr(
        supply_steps, "copied_files", lambda *_args: failed("scancode: timeout")
    )
    monkeypatch.setattr(
        supply_steps, "vulnerabilities", lambda *_args: failed("osv-scanner: not found")
    )
    snapshot = run_scan(discover(cfg(root), NOW), tmp_path / "farm")
    scanned = snapshot["scanned"]
    assert isinstance(scanned, dict)
    assert scanned["copied_files"] is False
    assert scanned["vulnerabilities"] is False
    assert scanned["links"] is True
    unavailable = snapshot["unavailable"]
    assert isinstance(unavailable, list)
    assert sorted(u["tool"] for u in unavailable if isinstance(u, dict)) == [
        "osv-scanner",
        "scancode",
    ]
    assert snapshot["copied_files"] == []
    assert snapshot["vulnerabilities"] == []


def test_missing_tools_are_tried_once_and_noted_once(
    tmp_path: Path, quiet: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "w"
    for name in ("one", "two", "three"):
        make_repo(root / name, {"a.py": f"a = '{name}'\n", "uv.lock": "locked\n"})
    calls: list[str] = []

    def no_scancode(folder: Path, *_args: object) -> ToolResult:
        calls.append(f"scancode {folder.name}")
        return failed("uvx: not found")

    def no_osv(folder: Path) -> ToolResult:
        calls.append(f"osv {folder.name}")
        return failed("osv-scanner: not found")

    monkeypatch.setattr(supply_steps, "copied_files", no_scancode)
    monkeypatch.setattr(supply_steps, "vulnerabilities", no_osv)
    snapshot = run_scan(discover(cfg(root), NOW), tmp_path / "farm")
    assert len(calls) == 2
    unavailable = snapshot["unavailable"]
    assert isinstance(unavailable, list)
    assert sorted(
        (u["repo"], u["tool"]) for u in unavailable if isinstance(u, dict)
    ) == [
        ("all repos", "osv-scanner"),
        ("all repos", "scancode"),
    ]


def test_repo_without_a_lockfile_is_not_sent_to_osv(
    tmp_path: Path, quiet: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "w"
    make_repo(root / "app", {"a.py": "a = 1\n"})

    def never(_folder: Path) -> list[Advisory]:
        raise AssertionError("osv-scanner was started for a repo with no lockfile")

    monkeypatch.setattr(supply_steps, "vulnerabilities", never)
    snapshot = run_scan(discover(cfg(root), NOW), tmp_path / "farm")
    assert snapshot["unavailable"] == []
    assert snapshot["vulnerabilities"] == []


def test_scancode_budget_spent_marks_the_rest_unscanned(
    tmp_path: Path, quiet: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "w"
    for name in ("one", "two"):
        make_repo(root / name, {"a.py": f"a = '{name}'\n"})
    monkeypatch.setattr(supply_steps, "SCANCODE_BUDGET", 0.05)
    now = [100.0]
    monkeypatch.setattr(supply_steps, "time", SimpleNamespace(monotonic=lambda: now[0]))

    def slow(folder: Path, *_args: object) -> CopiedScan | ToolResult:
        if folder.name == "one":
            now[0] += 0.1
            return CopiedScan([])
        return failed("scancode: timeout, no time left in the source's slice")

    monkeypatch.setattr(supply_steps, "copied_files", slow)
    snapshot = run_scan(discover(cfg(root), NOW), tmp_path / "farm")
    scanned = snapshot["scanned"]
    assert isinstance(scanned, dict)
    assert scanned["copied_files"] is False
    unavailable = snapshot["unavailable"]
    assert isinstance(unavailable, list)
    (entry,) = unavailable
    assert isinstance(entry, dict)
    assert entry["repo"] == "two"
    assert "budget for this run is spent" in entry["error"]


def test_scancode_results_are_cached_in_the_state_folder(
    tmp_path: Path, quiet: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "w"
    make_repo(root / "app", {"a.py": "a = 1\n"})
    monkeypatch.undo()  # drop the stubs: the real copied_files, a fake ScanCode
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_SCANCODE", FAKE_TOOL)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_OSV_SCANNER", FAKE_TOOL)
    report = tmp_path / "scancode.json"
    entry = {"path": "app/a.py", "type": "file", "holders": [], "scan_errors": []}
    report.write_text(json.dumps({"files": [entry]}), encoding="utf-8")
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(report))
    argv = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    state = tmp_path / "state"
    state.mkdir()
    for number in (1, 2):
        farm = state / f"farm{number}"
        farm.mkdir()
        found = discover(cfg(root), NOW)
        scan(found, NOW, farm, Clock())
        if number == 1:
            assert argv.is_file()
            argv.unlink()
    assert not argv.exists()  # the second run read every blob from the cache
    assert (state / "scancode-cache.json").is_file()
