"""Tests for repo split candidates, undeclared links and history size."""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.config import Config, Module
from agent_practice_sprawl.config.model import Hygiene, Risk
from agent_practice_sprawl.portfolio.reuse.links import (
    LinkScan,
    Unresolved,
    undeclared_links,
)
from agent_practice_sprawl.portfolio.tools.farm import build_farm
from agent_practice_sprawl.portfolio.tools.repos import Repo, discover, find_repos
from agent_practice_sprawl.portfolio.tools.sizer import (
    GIT_SIZER_DEFAULT,
    GIT_SIZER_ENV,
    GIT_SIZER_VERSION,
    history_size,
)
from agent_practice_sprawl.portfolio.tools.splits import split_candidates
from agent_practice_sprawl.readers.astgrep import ASTGREP_ENV
from agent_practice_sprawl.readers.tool_result import ToolResult
from conftest import FAKE_TOOL
from test_repos import NOW, cfg, commit_in, git, make_repo

if TYPE_CHECKING:
    from agent_practice_sprawl.portfolio.tools.splits import SplitCandidate


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


FIXTURES = Path(__file__).parents[1] / "fixtures"
COMMON = {"requests": "import requests\n", "yaml": "import yaml\n"}


def config(*modules: tuple[str, Risk]) -> Config:
    return Config(
        mode="observe",
        source=("**",),
        tests=("tests/**", "**/tests/**"),
        modules=tuple(
            Module(
                name=name, paths=(f"{name}/**",), budget_lines=0, reason="t", risk=risk
            )
            for name, risk in modules
        ),
        cyclomatic_limit=15,
        warn_lines=800,
        dup_min_lines=12,
        rejected=(),
        boundaries=(),
        hygiene=Hygiene(
            require_files=(), pytest_timeout=False, max_unpushed_commits=None
        ),
    )


def one_repo(root: Path, name: str, files: dict[str, str]) -> Repo:
    make_repo(root / name, files)
    (repo,) = find_repos(cfg(root), NOW)
    return repo


def commits(
    first: str, second: str, each: int = 25, both: int = 0
) -> list[frozenset[str]]:
    sets = [frozenset({f"{first}/a{n}.py"}) for n in range(each)]
    sets += [frozenset({f"{second}/b{n}.py"}) for n in range(each)]
    sets += [frozenset({f"{first}/c{n}.py", f"{second}/d{n}.py"}) for n in range(both)]
    return sets


def two_folders(root: Path, left: dict[str, str], right: dict[str, str]) -> Repo:
    files = {f"crypto/{k}": v for k, v in left.items()}
    files |= {f"web/{k}": v for k, v in right.items()}
    return one_repo(root, "app", files)


def only(found: list[SplitCandidate] | ToolResult) -> SplitCandidate:
    assert not isinstance(found, ToolResult), found.error
    (candidate,) = found
    return candidate


def test_independent_groups_with_security_side_proposed(tmp_path: Path) -> None:
    repo = two_folders(
        tmp_path, {"a.py": "import requests\n"}, {"b.py": "import requests\n"}
    )
    modules = config(("crypto", "security"), ("web", "normal"))
    found = only(split_candidates(repo, modules, commits("crypto", "web")))
    assert found.groups == ("crypto", "web")
    assert found.share == 0.0
    assert (found.commits_a, found.commits_b) == (25, 25)
    assert found.divergences == ("security",)


def test_coupled_groups_not_proposed(tmp_path: Path) -> None:
    repo = two_folders(
        tmp_path, {"a.py": "import requests\n"}, {"b.py": "import requests\n"}
    )
    modules = config(("crypto", "security"), ("web", "normal"))
    assert split_candidates(repo, modules, commits("crypto", "web", both=20)) == []


def test_share_at_exactly_ten_percent_is_kept(tmp_path: Path) -> None:
    repo = two_folders(
        tmp_path, {"a.py": "import requests\n"}, {"b.py": "import requests\n"}
    )
    modules = config(("crypto", "security"))
    found = only(
        split_candidates(repo, modules, commits("crypto", "web", each=18, both=4))
    )
    assert found.share == 0.1  # 4 commits touch both, 40 touch either
    assert (found.commits_a, found.commits_b) == (22, 22)
    assert (
        split_candidates(repo, modules, commits("crypto", "web", each=18, both=5)) == []
    )


def test_independent_groups_without_divergence_not_proposed(tmp_path: Path) -> None:
    repo = two_folders(
        tmp_path, {"a.py": "import requests\n"}, {"b.py": "import requests\n"}
    )
    assert split_candidates(repo, config(), commits("crypto", "web")) == []


def test_too_few_commits_on_a_side_not_proposed(tmp_path: Path) -> None:
    repo = two_folders(
        tmp_path, {"a.py": "import requests\n"}, {"b.py": "import requests\n"}
    )
    modules = config(("crypto", "security"))
    few = commits("crypto", "web", each=19)
    assert split_candidates(repo, modules, few) == []


def test_different_toolchains_diverge(tmp_path: Path) -> None:
    repo = two_folders(
        tmp_path,
        {"a.py": "import requests\n", "Cargo.toml": ""},
        {"b.py": "import requests\n", "package.json": "{}"},
    )
    found = only(split_candidates(repo, config(), commits("crypto", "web")))
    assert found.divergences == ("toolchain",)


def test_few_shared_third_party_deps_diverge(tmp_path: Path) -> None:
    repo = two_folders(
        tmp_path,
        {"a.py": "import requests\nimport os\nfrom json import loads\n"},
        {"b.py": "import yaml\nimport sys\n"},
    )
    found = only(split_candidates(repo, config(), commits("crypto", "web")))
    assert found.divergences == ("dependencies",)
    assert found.shared_deps == 0.0


def test_own_packages_and_stdlib_are_not_third_party(tmp_path: Path) -> None:
    repo = one_repo(
        tmp_path,
        "app",
        {
            "core/__init__.py": "",
            "core/a.py": "import os\nfrom web import b\nimport requests\n",
            "web/__init__.py": "",
            "web/b.py": "import core.a\nimport requests\n",
        },
    )
    assert split_candidates(repo, config(), commits("core", "web")) == []


def test_packages_group_by_package_not_top_folder(tmp_path: Path) -> None:
    repo = one_repo(
        tmp_path,
        "app",
        {
            "src/pkg_a/__init__.py": "",
            "src/pkg_a/m.py": "import requests\n",
            "src/pkg_b/__init__.py": "",
            "src/pkg_b/m.py": "import yaml\n",
        },
    )
    found = only(split_candidates(repo, config(), commits("src/pkg_a", "src/pkg_b")))
    assert found.groups == ("src/pkg_a", "src/pkg_b")


def make_pair(root: Path, alpha: dict[str, str]) -> list[Repo]:
    make_repo(root / "alpha", alpha)
    make_repo(root / "beta", {"src/lib.py": "x = 1\n"})
    return find_repos(cfg(root), NOW)


def scan_of(repos: list[Repo], tmp_path: Path, name: str = "alpha") -> LinkScan:
    build_farm(repos, tmp_path / "farm")
    (repo,) = [r for r in repos if r.path.name == name]
    scan = undeclared_links(repo, repos, dest=tmp_path / "farm")
    assert scan.unavailable == []
    return scan


@pytest.mark.slow
def test_sys_path_into_other_repo_reported(tmp_path: Path) -> None:
    repos = make_pair(
        tmp_path / "w",
        {
            "tool/run.py": 'import sys\nsys.path.insert(0, "../beta/src")\n',
            "tool/own.py": 'import sys\nsys.path.append("tool")\n',
        },
    )
    scan = scan_of(repos, tmp_path)
    (link,) = scan.links
    assert (link.repo, link.path, link.line, link.kind) == (
        "alpha",
        "tool/run.py",
        2,
        "sys-path",
    )
    assert link.into == "beta"
    assert link.target == str(tmp_path / "w" / "beta" / "src")
    assert scan.unresolved == []


@pytest.mark.slow
def test_relative_literal_is_relative_to_the_repo_root(tmp_path: Path) -> None:
    """``../../beta/src`` from tool/ would be right only if it were file-relative."""
    repos = make_pair(
        tmp_path / "w",
        {"tool/run.py": 'import sys\nsys.path.insert(0, "../../beta/src")\n'},
    )
    scan = scan_of(repos, tmp_path)
    assert scan.links == []
    assert [u.line for u in scan.unresolved] == [2]


@pytest.mark.slow
def test_file_relative_path_expressions_resolve(tmp_path: Path) -> None:
    source = (
        "import importlib.util\nimport sys\nfrom pathlib import Path\n"
        'sys.path.append(str(Path(__file__).parent / "../../beta"))\n'
        "sys.path.append(str(Path(__file__).parents[1] / '..' / 'beta'))\n"
        'spec = importlib.util.spec_from_file_location("m", "~/nowhere.py")\n'
        'dyn = importlib.util.spec_from_file_location("m", f"{HOME}/x.py")\n'
    )
    repos = make_pair(tmp_path / "w", {"tool/run.py": source})
    scan = scan_of(repos, tmp_path)
    assert [(k.kind, k.line, k.into) for k in scan.links] == [
        ("sys-path", 4, "beta"),
        ("sys-path", 5, "beta"),
    ]
    assert [u.line for u in scan.unresolved] == [6, 7]


@pytest.mark.slow
def test_variable_based_sys_path_resolves(tmp_path: Path) -> None:
    beta = tmp_path / "w" / "beta"
    source = (
        "import sys\nfrom pathlib import Path\n"
        f"LGS = Path({str(beta)!r})\n"
        "SRC = LGS / 'src'\n"
        "sys.path.insert(0, str(LGS / 'src'))\n"
        "sys.path.append(str(SRC))\n"
    )
    repos = make_pair(tmp_path / "w", {"run.py": source})
    scan = scan_of(repos, tmp_path)
    assert [(k.line, k.into, k.target) for k in scan.links] == [
        (5, "beta", str(beta / "src")),
        (6, "beta", str(beta / "src")),
    ]
    assert scan.unresolved == []


@pytest.mark.slow
def test_unreadable_expression_is_counted_not_dropped(tmp_path: Path) -> None:
    source = 'import sys\nbase = "x"\nsys.path.insert(0, f"{base}/y")\n'
    repos = make_pair(tmp_path / "w", {"run.py": source})
    scan = scan_of(repos, tmp_path)
    assert scan.links == []
    assert [(u.repo, u.path, u.line) for u in scan.unresolved] == [
        ("alpha", "run.py", 3)
    ]


@pytest.mark.slow
def test_alias_of_another_repo_matches_by_inode(tmp_path: Path) -> None:
    repos = make_pair(tmp_path / "w", {})
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path / "w", target_is_directory=True)
    source = f"import sys\nsys.path.insert(0, {str(alias / 'beta' / 'src')!r})\n"
    alpha = tmp_path / "w" / "alpha"
    (alpha / "run.py").write_text(source, encoding="utf-8")
    git(alpha, "add", "-A")
    git(alpha, "commit", "-q", "-m", "run")
    scan = scan_of(find_repos(cfg(tmp_path / "w"), NOW), tmp_path)
    assert [(k.into, k.target) for k in scan.links] == [
        ("beta", str(tmp_path / "w" / "beta" / "src"))
    ]
    assert repos


@pytest.mark.slow
def test_importlib_load_absolute_path_reported(tmp_path: Path) -> None:
    beta = tmp_path / "w" / "beta" / "src" / "lib.py"
    source = (
        "import importlib.util\n"
        f'spec = importlib.util.spec_from_file_location("m", {str(beta)!r})\n'
    )
    repos = make_pair(tmp_path / "w", {"run.py": source})
    (link,) = scan_of(repos, tmp_path).links
    assert (link.kind, link.into) == ("importlib", "beta")


@pytest.mark.slow
def test_repo_missing_from_farm_is_unavailable(tmp_path: Path) -> None:
    repos = make_pair(tmp_path / "w", {"run.py": "x = 1\n"})
    scan = undeclared_links(repos[0], repos, dest=tmp_path / "no-farm")
    assert [u.tool for u in scan.unavailable] == ["ast-grep"]


def test_symlink_into_other_repo_reported(tmp_path: Path) -> None:
    root = tmp_path / "w"
    make_repo(root / "beta", {"src/lib.py": "x = 1\n"})
    alpha = make_repo(root / "alpha", {"a.py": "x = 1\n"})
    (alpha / "docs").mkdir()
    (alpha / "docs" / "lib").symlink_to("../../beta/src")
    (alpha / "inner").symlink_to("a.py")
    git(alpha, "add", "-A")
    git(alpha, "commit", "-q", "-m", "links")
    (alpha / "staged").symlink_to("../beta/src")
    git(alpha, "add", "-A")  # in the index, not committed
    repos = find_repos(cfg(root), NOW)
    (link,) = scan_of(repos, tmp_path).links
    assert (link.repo, link.path, link.kind, link.into) == (
        "alpha",
        "docs/lib",
        "symlink",
        "beta",
    )
    assert link.line is None


def test_dangling_symlink_is_counted_unresolved(tmp_path: Path) -> None:
    root = tmp_path / "w"
    make_repo(root / "beta", {"src/lib.py": "x = 1\n"})
    alpha = make_repo(root / "alpha", {"a.py": "x = 1\n"})
    (alpha / "gone").symlink_to("../beta/missing")
    git(alpha, "add", "-A")
    git(alpha, "commit", "-q", "-m", "dangling")
    scan = scan_of(find_repos(cfg(root), NOW), tmp_path)
    assert scan.links == []
    assert scan.unresolved == [Unresolved("alpha", "gone", None, "../beta/missing")]


@pytest.mark.slow
def test_absurdly_deep_expression_does_not_crash_the_scan(tmp_path: Path) -> None:
    chain = " / ".join(['"a"'] * 5000)
    source = f"import sys\nDEEP = {chain}\nsys.path.insert(0, DEEP)\nsys.path.insert(0, {chain})\n"
    repos = make_pair(tmp_path / "w", {"run.py": source})
    scan = scan_of(repos, tmp_path)
    assert scan.links == []
    assert [u.line for u in scan.unresolved] == [3, 4]


def test_split_candidates_report_git_failure(tmp_path: Path) -> None:
    repo = one_repo(tmp_path, "app", {"a.py": "x = 1\n"})
    gone = replace(repo, path=tmp_path / "missing")
    result = split_candidates(gone, config(), commits("crypto", "web"))
    assert isinstance(result, ToolResult)
    assert not result.ok


def test_dependency_divergence_needs_imports_on_both_sides(tmp_path: Path) -> None:
    repo = two_folders(tmp_path, {"a.py": "import requests\n"}, {"b.py": "x = 1\n"})
    assert split_candidates(repo, config(), commits("crypto", "web")) == []


def test_test_files_do_not_count_as_dependencies(tmp_path: Path) -> None:
    repo = one_repo(
        tmp_path,
        "app",
        {
            "crypto/a.py": "import requests\n",
            "web/b.py": "import requests\n",
            "web/tests/t.py": "import pytest\nimport yaml\n",
        },
    )
    assert split_candidates(repo, config(), commits("crypto", "web")) == []


def test_git_sizer_missing_reports_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = one_repo(tmp_path, "app", {"a.py": "x = 1\n"})
    monkeypatch.setenv(GIT_SIZER_ENV, str(tmp_path / "no-such-git-sizer"))
    result = history_size(repo)
    assert isinstance(result, ToolResult)
    assert not result.ok
    assert "not found" in result.error


# Shape of ``git-sizer --json --json-version=2`` in v1.5.0: one flat object keyed
# by item name (``sizes/output.go`` at v1.5.0: ``HistorySize.JSON`` collects every item
# into one map, and ``item.MarshalJSON`` writes ``value`` and ``levelOfConcern``,
# beside ``description``, ``unit``, ``prefixes`` and ``referenceValue``).
SIZER_JSON = {
    "uniqueCommitSize": {"value": 1000, "levelOfConcern": 0.1},
    "uniqueTreeSize": {"value": 2000, "levelOfConcern": 0.5},
    "uniqueBlobSize": {"value": 7000, "levelOfConcern": 2.5},
    "maxPathDepth": {"value": 4, "levelOfConcern": 0.4},
}


def test_git_sizer_output_gives_size_and_top_concern(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = one_repo(tmp_path, "app", {"a.py": "x = 1\n"})
    output = tmp_path / "sizer.json"
    output.write_text(json.dumps(SIZER_JSON), encoding="utf-8")
    argv = tmp_path / "argv.json"
    monkeypatch.setenv(GIT_SIZER_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(output))
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    result = history_size(repo)
    assert result == {"size_bytes": 10000, "max_concern": 2.5}
    assert json.loads(argv.read_text(encoding="utf-8")) == [
        "--json",
        "--json-version=2",
        "--no-progress",
    ]


def test_git_sizer_default_runs_the_pinned_version_through_mise() -> None:
    assert GIT_SIZER_VERSION == "1.5.0"
    assert GIT_SIZER_DEFAULT == (
        "mise",
        "x",
        "aqua:github/git-sizer@1.5.0",
        "--",
        "git-sizer",
    )


def test_git_sizer_env_stub_script_is_run_and_parsed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = one_repo(tmp_path, "app", {"a.py": "x = 1\n"})
    argv = tmp_path / "argv.json"
    stub = tmp_path / "stub-sizer"
    stub.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"open({str(argv)!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
        f"print(json.dumps({SIZER_JSON!r}))\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    monkeypatch.setenv(GIT_SIZER_ENV, str(stub))
    assert history_size(repo) == {"size_bytes": 10000, "max_concern": 2.5}
    assert json.loads(argv.read_text(encoding="utf-8")) == [
        "--json",
        "--json-version=2",
        "--no-progress",
    ]


def test_git_sizer_unparseable_output_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = one_repo(tmp_path, "app", {"a.py": "x = 1\n"})
    output = tmp_path / "sizer.json"
    output.write_text("[]", encoding="utf-8")
    monkeypatch.setenv(GIT_SIZER_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(output))
    assert isinstance(history_size(repo), ToolResult)


def test_split_candidate_carries_the_stable_name(tmp_path: Path) -> None:
    files = {"crypto/a.py": "import requests\n", "web/b.py": "import requests\n"}
    work = make_repo(tmp_path / "app-work", files)
    git(work, "remote", "add", "origin", "https://example.invalid/me/app.git")
    (repo,) = find_repos(cfg(tmp_path), NOW)
    modules = config(("crypto", "security"), ("web", "normal"))
    found = only(split_candidates(repo, modules, commits("crypto", "web")))
    assert found.repo == "app"


def symlink_into(alpha: Path, targets: dict[str, str]) -> None:
    for name, target in targets.items():
        (alpha / name).symlink_to(target)
    git(alpha, "add", "-A")
    git(alpha, "commit", "-q", "-m", "links")


def test_link_into_a_clone_not_read_names_the_repo(tmp_path: Path) -> None:
    root = tmp_path / "w"
    beta = make_repo(root / "beta", {"src/lib.py": "x = 1\n"}, NOW - timedelta(days=5))
    git(root, "clone", "-q", str(beta), str(root / "beta-old"))
    commit_in(beta, "new.py", NOW - timedelta(days=1))
    alpha = make_repo(root / "alpha", {"a.py": "x = 1\n"})
    symlink_into(alpha, {"lib": "../beta-old/src"})
    found = discover(cfg(root), NOW)
    assert [r.path.name for r in found.repos] == ["alpha", "beta"]
    build_farm(found.repos, tmp_path / "farm")
    scan = undeclared_links(
        found.repos[0], found.repos, dest=tmp_path / "farm", owners=found.owners
    )
    (link,) = scan.links
    assert (link.into, link.outside) == ("beta", False)
    assert link.target == str(root / "beta-old" / "src")


def test_links_into_excluded_and_inactive_repos_are_outside(tmp_path: Path) -> None:
    root = tmp_path / "w"
    make_repo(root / "gamma", {"src/g.py": "g = 1\n"})
    make_repo(root / "delta", {"src/d.py": "d = 1\n"}, NOW - timedelta(days=90))
    alpha = make_repo(root / "alpha", {"a.py": "x = 1\n"})
    symlink_into(alpha, {"g": "../gamma/src", "d": "../delta/src"})
    found = discover(cfg(root, "gamma"), NOW)
    assert [r.name for r in found.repos] == ["alpha"]
    build_farm(found.repos, tmp_path / "farm")
    scan = undeclared_links(
        found.repos[0], found.repos, dest=tmp_path / "farm", owners=found.owners
    )
    assert sorted((link.path, link.into, link.outside) for link in scan.links) == [
        ("d", "delta", True),
        ("g", "gamma", True),
    ]
