"""Reliance on a library's internals, and low use of a dependency (plan 5, Task 2)."""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

import pytest
from agent_practice_sprawl.checks.details import RatchetValue, ratchet_detail
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.checks.registry import REGISTRY
from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.readers.astgrep import ASTGREP_ENV, SGCONFIG, run_astgrep
from agent_practice_sprawl.readers.matches import Match
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.records import Measurement
from agent_practice_sprawl.reuse.dependencies import (
    count_npm,
    count_tree,
    transitive_count,
)
from agent_practice_sprawl.reuse.internals import (
    FORK_OR_UPSTREAM,
    VENDOR_OR_CLEAN_ROOM,
    dependency_use,
    fork_candidates,
    internals_by_dependency,
    vendor_candidates,
    vendor_counts,
)
from agent_practice_sprawl.reuse.third_party import own_packages
from agent_practice_sprawl.sidecar import ConfigError

SAMPLE = Path(__file__).parents[1] / "fixtures" / "internals-sample"

ast_grep_needed = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


UV_TREE = """\
heavy v1.0.0
├── a v1.0
│   └── b v2.0
├── c v1.0
│   └── b v2.0 (*)
└── d-e v1.0
"""
CARGO_TREE = "heavy v1.0.0\n├── a v1.0\n│   └── b v2.0\n└── a v1.0 (*)\n"
NPM_TREE = (
    '{"dependencies": {"heavy": {"dependencies": '
    '{"a": {"dependencies": {"b": {}}}, "c": {"dependencies": {"b": {}}}}}}}'
)


def cfg() -> Config:
    return parse_config('[growth]\ntests = ["tests/**"]\n')


def imp(path: str, module: str, names: str | None = None) -> Match:
    captures = {"M": module} if names is None else {"M": module, "NAMES": names}
    return Match("import-python", path, 1, captures)


def patch(path: str, line: int, obj: str, rule: str = "internals-monkeypatch") -> Match:
    return Match(rule, path, line, {"OBJ": obj})


def test_four_monkeypatches_propose_fork() -> None:
    found = [
        imp("src/a.py", "requests.adapters"),
        *[patch("src/a.py", n, "requests.adapters") for n in (10, 11, 12, 13)],
        imp("src/b.py", "urllib3", "PoolManager"),
        patch("src/b.py", 5, "PoolManager"),
    ]
    sites = internals_by_dependency(found, cfg())
    assert sites == {"requests": 4, "urllib3": 1}
    assert fork_candidates(sites) == {"requests": 4}


def test_three_sites_stay_below_the_fork_line() -> None:
    found = [imp("a.py", "x"), *[patch("a.py", n, "x") for n in (1, 2, 3)]]
    assert fork_candidates(internals_by_dependency(found, cfg())) == {}


def test_monkeypatch_in_tests_ignored() -> None:
    found = [
        imp("tests/test_a.py", "requests"),
        *[patch("tests/test_a.py", n, "requests") for n in (1, 2, 3, 4, 5)],
    ]
    assert internals_by_dependency(found, cfg()) == {}
    assert dependency_use(found, cfg()) == {}


def test_own_and_standard_library_modules_are_not_dependencies() -> None:
    found = [
        imp("a.py", "os"),
        imp("a.py", "mypkg", "thing"),
        imp("a.py", ".", "sibling"),
        patch("a.py", 3, "os"),
        patch("a.py", 4, "thing"),
        patch("a.py", 5, "sibling"),
        patch("a.py", 6, "self"),
    ]
    assert internals_by_dependency(found, cfg(), own={"mypkg"}) == {}
    assert dependency_use(found, cfg(), own={"mypkg"}) == {}


def test_one_line_counts_once_and_an_alias_is_followed() -> None:
    found = [
        imp("a.py", "urllib3", "PoolManager as PM"),
        patch("a.py", 7, "PM"),
        patch("a.py", 7, "PM", "internals-private"),
    ]
    assert internals_by_dependency(found, cfg()) == {"urllib3": 1}


def test_dependency_use_names_and_bare_import() -> None:
    found = [
        imp("a.py", "requests", "get, post as send"),
        imp("a.py", "yaml"),
        imp("b.py", "requests.adapters"),
        imp("b.py", "rich", "*"),
    ]
    assert dependency_use(found, cfg()) == {
        "requests": {"get", "post", "requests.adapters"},
        "yaml": {"yaml"},
        "rich": set(),
    }


def test_count_tree_unique_entries() -> None:
    assert count_tree(UV_TREE, "heavy") == 4
    assert count_tree(CARGO_TREE, "heavy") == 2
    assert count_tree("other v1\n", "heavy") is None
    assert count_tree("", "heavy") is None


def test_count_npm_unique_packages() -> None:
    assert count_npm(NPM_TREE, "heavy") == 3
    assert count_npm("{}", "heavy") is None
    assert count_npm("not json", "heavy") is None


def fake_tool(folder: Path, name: str, output: str) -> Path:
    script = folder / name
    log = folder / f"{name}.argv"
    script.write_text(
        f"#!/bin/sh\necho \"$@\" > '{log}'\ncat <<'EOF'\n{output}\nEOF\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def test_transitive_count_runs_uv_tree_with_a_lockfile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_UV", str(fake_tool(tmp_path, "uv", UV_TREE))
    )
    assert transitive_count(repo, "heavy") == 4


def test_transitive_count_runs_npm_ls_with_a_lockfile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "package-lock.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_NPM", str(fake_tool(tmp_path, "npm", NPM_TREE))
    )
    assert transitive_count(repo, "heavy") == 3


def test_no_lockfile_skips_transitive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_UV", str(fake_tool(tmp_path, "uv", UV_TREE))
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    assert transitive_count(repo, "heavy") is None
    assert vendor_candidates(repo, {"heavy": {"x"}}) == {}


def test_a_failing_tool_gives_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_UV", "/nonexistent/uv")
    assert transitive_count(repo, "heavy") is None


def test_one_symbol_heavy_dep_proposes_vendor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    many = "heavy v1\n" + "".join(f"├── p{n} v1\n" for n in range(20))
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_UV", str(fake_tool(tmp_path, "uv", many)))
    uses = {"heavy": {"one"}, "wide": {"a", "b", "c"}}
    assert vendor_candidates(repo, uses) == {"heavy": 20}
    found = [imp("a.py", "heavy", "one")]
    assert vendor_counts(repo, cfg(), ["a.py"], found) == {"heavy": 20}


def test_few_transitive_packages_do_not_propose_vendor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_UV", str(fake_tool(tmp_path, "uv", UV_TREE))
    )
    assert vendor_candidates(repo, {"heavy": {"one"}}) == {}


def _measurement() -> Measurement:
    return Measurement({}, {}, {}, {}, {}, {})


def test_details_name_the_dependency_and_the_license_hook() -> None:
    fork_item = RatchetValue(FORK_OR_UPSTREAM, "requests", 4, None)
    fork = ratchet_detail(fork_item, _measurement(), cfg())
    assert "requests" in fork
    assert "4" in fork
    heavy = RatchetValue(VENDOR_OR_CLEAN_ROOM, "heavy", 25, None)
    vendor = ratchet_detail(heavy, _measurement(), cfg())
    assert "heavy" in vendor
    assert "license verdict not checked" in vendor
    report = {"python:heavy": {"license": "MIT", "verdict": "allow", "note": "n"}}
    measured = Measurement({}, {}, {"licenses:python": report}, {}, {}, {})
    checked = ratchet_detail(heavy, measured, cfg())
    assert "license MIT: allow" in checked


def test_the_reuse_sources_own_the_new_sections() -> None:
    cost = {s: src.cost for src in REGISTRY for s in src.sections}
    assert cost[FORK_OR_UPSTREAM] == "fast"
    assert cost[VENDOR_OR_CLEAN_ROOM] == "full"


def test_the_low_use_source_runs_the_lockfile_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    many = "heavy v1\n" + "".join(f"├── p{n} v1\n" for n in range(20))
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_UV", str(fake_tool(tmp_path, "uv", many)))
    source = next(src for src in REGISTRY if src.name == "reuse-low-use")
    shared = SharedInputs(files=["a.py"], test_files=[])
    shared.matches = [imp("a.py", "heavy", "one")]
    result = source.run(repo, cfg(), shared)
    assert not isinstance(result, ToolResult)
    assert result.counts == {VENDOR_OR_CLEAN_ROOM: {"heavy": 20}}


@ast_grep_needed
def test_rules_find_patches_and_private_reads_on_the_fixture() -> None:
    found = run_astgrep(SAMPLE, ["src/patches.py", "tests/check_patches.py"], SGCONFIG)
    assert not isinstance(found, ToolResult), found
    lines = {
        (m.rule, m.line)
        for m in found
        if m.path == "src/patches.py" and m.rule.startswith("internals-")
    }
    assert ("internals-monkeypatch", 10) in lines
    assert ("internals-monkeypatch", 12) in lines
    assert ("internals-private", 13) in lines
    assert ("internals-private", 21) in lines
    sites = internals_by_dependency(found, cfg(), own={"mypkg"})
    assert sites == {"requests": 4, "urllib3": 1, "numpy": 1}


def alias(path: str, module: str, name: str) -> Match:
    return Match("internals-alias", path, 1, {"X": module, "Y": name})


def test_four_private_reads_through_an_alias_propose_fork() -> None:
    found = [
        imp("a.py", "requests"),
        alias("a.py", "requests", "y"),
        *[patch("a.py", n, "y", "internals-private") for n in (1, 2, 3, 4)],
        alias("a.py", "a.b", "c"),
        imp("a.py", "a.b"),
        patch("a.py", 9, "c"),
    ]
    sites = internals_by_dependency(found, cfg())
    assert sites == {"requests": 4, "a": 1}
    assert fork_candidates(sites) == {"requests": 4}


def test_an_alias_of_an_own_module_is_not_a_dependency() -> None:
    found = [alias("a.py", "mypkg.x", "m"), patch("a.py", 2, "m")]
    assert internals_by_dependency(found, cfg(), own={"mypkg"}) == {}


def test_sibling_modules_and_namespace_folders_are_own(tmp_path: Path) -> None:
    files = [
        "helpers.py",
        "tools/run.py",
        "src/shared.py",
        "src/ns/deep/x.py",
        "scripts/lib/y.py",
        "README.md",
    ]
    config = parse_config('[graph]\npython_roots = ["scripts", "src"]\n')
    own = own_packages(tmp_path, config, files)
    assert {"helpers", "tools", "shared", "ns", "lib"} <= own
    assert "README" not in own
    found = [
        imp("a.py", "helpers", "cfg"),
        *[patch("a.py", n, "cfg") for n in (1, 2, 3, 4)],
    ]
    assert fork_candidates(internals_by_dependency(found, cfg(), own)) == {}


def repo_with_uv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tree: str) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_UV", str(fake_tool(tmp_path, "uv", tree)))
    return repo


def tree_of(count: int) -> str:
    return "heavy v1\n" + "".join(f"├── p{n} v1\n" for n in range(count))


@pytest.mark.parametrize(("count", "proposed"), [(19, False), (20, True)])
def test_transitive_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, count: int, proposed: bool
) -> None:
    repo = repo_with_uv(tmp_path, monkeypatch, tree_of(count))
    assert bool(vendor_candidates(repo, {"heavy": {"a"}})) is proposed


@pytest.mark.parametrize(("names", "proposed"), [(2, True), (3, False)])
def test_imported_names_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, names: int, proposed: bool
) -> None:
    repo = repo_with_uv(tmp_path, monkeypatch, tree_of(25))
    uses = {"heavy": {f"n{i}" for i in range(names)}}
    assert bool(vendor_candidates(repo, uses)) is proposed


def test_star_import_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = repo_with_uv(tmp_path, monkeypatch, tree_of(25))
    assert vendor_candidates(repo, {"heavy": set()}) == {}


def test_tools_run_frozen_and_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = repo_with_uv(tmp_path, monkeypatch, UV_TREE)
    (repo / "Cargo.lock").write_text("", encoding="utf-8")
    (repo / "package-lock.json").write_text("{}", encoding="utf-8")
    assert transitive_count(repo, "heavy") == 4
    assert "--frozen" in (tmp_path / "uv.argv").read_text(encoding="utf-8")
    assert "--offline" in (tmp_path / "uv.argv").read_text(encoding="utf-8")
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_CARGO", str(fake_tool(tmp_path, "cargo", CARGO_TREE))
    )
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_NPM", str(fake_tool(tmp_path, "npm", NPM_TREE))
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_UV", "/nonexistent/uv")
    assert transitive_count(repo, "heavy") == 2
    assert "--frozen" in (tmp_path / "cargo.argv").read_text(encoding="utf-8")
    (repo / "Cargo.lock").unlink()
    assert transitive_count(repo, "heavy") == 3
    assert "--offline" in (tmp_path / "npm.argv").read_text(encoding="utf-8")


@ast_grep_needed
def test_self_and_cls_are_not_internals_sites(tmp_path: Path) -> None:
    (tmp_path / "own.py").write_text(
        "class A:\n"
        "    def f(self):\n"
        "        self._cache = 1\n"
        "        self.box.size = 2\n"
        "        setattr(self, 'x', 3)\n"
        "        return self._cache + self.box._inner\n"
        "\n"
        "    @classmethod\n"
        "    def g(cls):\n"
        "        cls._count = 1\n"
        "        return cls._count\n"
        "\n"
        "requests.adapters.DEFAULT_RETRIES = 5\n",
        encoding="utf-8",
    )
    found = run_astgrep(tmp_path, ["own.py"], SGCONFIG)
    assert not isinstance(found, ToolResult), found
    sites = sorted((m.rule, m.line) for m in found if m.rule.startswith("internals-"))
    assert sites == [("internals-monkeypatch", 13)]


def _tree_tool(folder: Path, sizes: dict[str, int]) -> Path:
    """A fake ``uv tree`` that prints ``sizes[<package>]`` children for the asked package."""
    cases = "".join(f"  {dep}) n={n} ;;\n" for dep, n in sizes.items())
    script = folder / "uv-tree"
    script.write_text(
        "#!/bin/sh\n"
        'dep="$3"\n'
        f'case "$dep" in\n{cases}  *) exit 1 ;;\nesac\n'
        'echo "$dep v1"\n'
        'i=0\nwhile [ "$i" -lt "$n" ]; do echo "├── p$i v1"; i=$((i + 1)); done\n',
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script


def test_known_frameworks_are_never_proposed_for_vendoring(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Example import surfaces for torch, huggingface_hub and modal."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    sizes = {"torch": 28, "huggingface_hub": 24, "modal": 28, "tinylib": 20}
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_UV", str(_tree_tool(tmp_path, sizes)))
    uses = {
        "torch": {"nn", "tensor"},
        "huggingface_hub": {"hf_hub_download"},
        "modal": {"App", "Image"},
        "tinylib": {"one", "two"},
    }
    assert vendor_candidates(repo, uses) == {"tinylib": 20}
    config = parse_config('[reuse]\nframeworks = ["TinyLib"]\n')
    assert vendor_candidates(repo, uses, config.reuse.frameworks) == {}
    found = [imp("a.py", "tinylib", "one"), imp("a.py", "torch", "nn")]
    assert vendor_counts(repo, cfg(), ["a.py"], found) == {"tinylib": 20}
    with pytest.raises(ConfigError, match="frameworks"):
        parse_config("[reuse]\nframeworks = 3\n")
