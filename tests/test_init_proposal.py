"""init --paths, and the modules init proposes for Python packages and hooks."""

from __future__ import annotations

import shlex
import sys
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import load_baseline
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.config import load_config, parse_config
from agent_practice_sprawl.files import SOURCE_SUFFIXES, TEST_GLOBS
from agent_practice_sprawl.init.path_scope import PathScope, PathsError, parse_paths
from agent_practice_sprawl.init.proposal import ProposedModule, propose
from agent_practice_sprawl.init.scaffold import agent_practice_sprawl_toml
from agent_practice_sprawl.lines import module_of
from agent_practice_sprawl.readers.package_coverage import python_packages

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from agent_practice_sprawl.init.proposal import Layout

    type GitRepo = Callable[[dict[str, str]], Path]

PLUGIN = Path(__file__).resolve().parents[1]
FAKE_TOOL = f"{sys.executable} {PLUGIN / 'tests' / 'fixtures' / 'fake_tool.py'}"
CODE = "x = 1\n"
# A grimp stand-in that finds no imports.
NO_EDGES = shlex.join([sys.executable, "-c", "print('{\"edges\": []}')"])


def write(root: Path, files: Mapping[str, str]) -> list[str]:
    for rel, text in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return sorted(files)


def layout_of(root: Path, files: Mapping[str, str], scope: PathScope) -> Layout:
    paths = write(root, files)
    held = python_packages(root, paths).held
    return propose(paths, scope, held, scope.test_globs(TEST_GLOBS))


def by_name(layout: Layout) -> dict[str, ProposedModule]:
    return {module.name: module for module in layout.modules}


def assert_module_of_agrees(layout: Layout, paths: list[str]) -> None:
    """``module_of`` (first match, in agent-practice-sprawl.toml order) gives each file the
    module whose ``files`` hold it."""
    text = agent_practice_sprawl_toml(layout, dict.fromkeys(paths, 1), date(2026, 1, 1))
    cfg = parse_config(text)
    for path in paths:
        expected = [m.name for m in layout.modules if path in m.files]
        assert len(expected) <= 1, path
        assert module_of(cfg, path) == (expected or ["unassigned"])[0], path


def shape(layout: Layout) -> list[tuple[str, tuple[str, ...]]]:
    return [(m.name, m.paths) for m in layout.modules]


PACKAGE_TREE = {
    "src/app/__init__.py": CODE,
    "src/app/main.py": CODE,
    "src/app/util.py": CODE,
    "src/app/db/__init__.py": CODE,
    "src/app/db/models.py": CODE,
    "src/app/db/queries.py": CODE,
    "src/app/web/__init__.py": CODE,
    "src/app/web/routes.py": CODE,
    "src/app/web/views.py": CODE,
    "src/app/web/forms/__init__.py": CODE,
    "src/app/tiny/__init__.py": CODE,
    "src/app/tiny/one.py": CODE,
    "hooks/a.py": CODE,
    "hooks/b.py": CODE,
    "hooks/c.sh": "echo c\n",
    "tools/run.py": CODE,
    "setup.py": CODE,
}


def test_package_with_subpackages_and_hooks(tmp_path: Path) -> None:
    layout = layout_of(tmp_path, PACKAGE_TREE, PathScope())
    # Each module comes before the module whose folder holds it.
    assert shape(layout) == [
        ("hooks", ("hooks/**",)),
        ("app.db", ("src/app/db/**",)),
        ("app.web", ("src/app/web/**",)),
        ("app", ("src/app/**", "src/**")),
        ("tools", ("tools/**",)),
    ]
    assert by_name(layout)["app.web"].files == (
        "src/app/web/__init__.py",
        "src/app/web/forms/__init__.py",
        "src/app/web/routes.py",
        "src/app/web/views.py",
    )
    assert layout.unassigned == ("setup.py",)
    assert_module_of_agrees(layout, sorted(PACKAGE_TREE))


def test_small_subpackage_merges_into_its_package(tmp_path: Path) -> None:
    layout = layout_of(tmp_path, PACKAGE_TREE, PathScope())
    # tiny/ holds 2 files, under the 3-file minimum, so app keeps it.
    assert by_name(layout)["app"].files == (
        "src/app/__init__.py",
        "src/app/main.py",
        "src/app/tiny/__init__.py",
        "src/app/tiny/one.py",
        "src/app/util.py",
    )


def test_small_leftover_merges_into_its_largest_child(tmp_path: Path) -> None:
    files = {
        "lib/pkg/__init__.py": CODE,
        "lib/pkg/a.py": CODE,
        "lib/pkg/b.py": CODE,
        "lib/run.py": CODE,
    }
    layout = layout_of(tmp_path, files, PathScope())
    # lib keeps 1 file once pkg is carved out, so pkg takes it and lib/**.
    assert shape(layout) == [("pkg", ("lib/pkg/**", "lib/**"))]
    assert by_name(layout)["pkg"].files == tuple(sorted(files))
    assert_module_of_agrees(layout, sorted(files))


def test_leftover_of_three_files_stays_the_parent(tmp_path: Path) -> None:
    files = {
        "lib/pkg/__init__.py": CODE,
        "lib/pkg/a.py": CODE,
        "lib/pkg/b.py": CODE,
        "lib/run.py": CODE,
        "lib/x.py": CODE,
        "lib/extra/y.py": CODE,
    }
    layout = layout_of(tmp_path, files, PathScope())
    assert shape(layout) == [("pkg", ("lib/pkg/**",)), ("lib", ("lib/**",))]
    assert by_name(layout)["lib"].files == ("lib/extra/y.py", "lib/run.py", "lib/x.py")
    assert_module_of_agrees(layout, sorted(files))


def test_small_package_stays_in_its_folder(tmp_path: Path) -> None:
    files = {"lib/pkg/__init__.py": CODE, "lib/pkg/a.py": CODE, "lib/run.py": CODE}
    layout = layout_of(tmp_path, files, PathScope())
    assert shape(layout) == [("lib", ("lib/**",))]


def test_top_folder_that_is_a_package_takes_its_name(tmp_path: Path) -> None:
    files = {
        "pkg/__init__.py": CODE,
        "pkg/a.py": CODE,
        "pkg/b.py": CODE,
        "pkg/sub/__init__.py": CODE,
        "pkg/sub/b.py": CODE,
        "pkg/sub/c.py": CODE,
    }
    layout = layout_of(tmp_path, files, PathScope())
    assert shape(layout) == [("pkg.sub", ("pkg/sub/**",)), ("pkg", ("pkg/**",))]
    assert_module_of_agrees(layout, sorted(files))


def test_nested_hooks_folder_is_its_own_module(tmp_path: Path) -> None:
    files = {
        "web/app.ts": "x\n",
        "web/ui/hooks/a.ts": "x\n",
        "web/ui/hooks/b.ts": "x\n",
        "web/ui/hooks/c.ts": "x\n",
        "web/ui/button.ts": "x\n",
        "web/ui/menu.ts": "x\n",
    }
    layout = layout_of(tmp_path, files, PathScope())
    assert shape(layout) == [
        ("web-ui-hooks", ("web/ui/hooks/**",)),
        ("web", ("web/**",)),
    ]
    assert_module_of_agrees(layout, sorted(files))


def test_package_left_with_few_files_merges_into_largest_subpackage(
    tmp_path: Path,
) -> None:
    files = {
        "lib/pkg/__init__.py": CODE,
        "lib/pkg/one/__init__.py": CODE,
        "lib/pkg/one/a.py": CODE,
        "lib/pkg/one/b.py": CODE,
        "lib/pkg/one/c.py": CODE,
        "lib/pkg/two/__init__.py": CODE,
        "lib/pkg/two/d.py": CODE,
        "lib/pkg/two/e.py": CODE,
    }
    layout = layout_of(tmp_path, files, PathScope())
    # pkg keeps only __init__.py once its subpackages are carved out, so it
    # stays with lib, and lib's 1 file merges into the larger pkg.one.
    assert shape(layout) == [
        ("pkg.two", ("lib/pkg/two/**",)),
        ("pkg.one", ("lib/pkg/one/**", "lib/**")),
    ]
    assert_module_of_agrees(layout, sorted(files))


def test_other_languages_keep_one_module_per_top_folder(tmp_path: Path) -> None:
    files = {"web/a.ts": "x\n", "web/lib/b.ts": "x\n", "web/lib/c.ts": "x\n"}
    layout = layout_of(tmp_path, files, PathScope())
    assert [(m.name, m.paths) for m in layout.modules] == [("web", ("web/**",))]


def test_folder_named_unassigned_is_renamed(tmp_path: Path) -> None:
    layout = layout_of(tmp_path, {"unassigned/a.py": CODE}, PathScope())
    assert [m.name for m in layout.modules] == ["unassigned-dir"]


MONOREPO = {
    "plugins/alpha/scripts/alpha/__init__.py": CODE,
    "plugins/alpha/scripts/alpha/core.py": CODE * 4,
    "plugins/alpha/scripts/alpha/cli.py": CODE * 2,
    "plugins/alpha/scripts/alpha/sub/__init__.py": CODE,
    "plugins/alpha/scripts/alpha/sub/x.py": CODE,
    "plugins/alpha/scripts/alpha/sub/y.py": CODE,
    "plugins/alpha/scripts/run_alpha.py": CODE,
    "plugins/alpha/hooks/stop.py": CODE,
    "plugins/alpha/hooks/install.sh": "echo a\n",
    "plugins/alpha/tests/test_core.py": "t = 1\n" * 5,
    "plugins/beta/scripts/beta/__init__.py": CODE,
    "plugins/beta/scripts/beta/big.py": CODE * 50,
    "plugins/beta/tests/test_big.py": "t = 1\n" * 40,
    "top.py": CODE * 3,
    "AGENTS.md": "# a\n",
    "pyproject.toml": "[tool.pytest.ini_options]\ntimeout = 60\n",
}


@pytest.fixture
def monorepo(
    git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Two plugins in one repo, with fake lizard and jscpd."""
    root = git_repo(MONOREPO)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(tmp_path / "lizard.csv"))
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_REPORT", str(tmp_path / "jscpd.json"))
    (tmp_path / "jscpd.json").write_text('{"duplicates": []}', encoding="utf-8")
    (tmp_path / "lizard.csv").write_text("", encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_GRIMP", NO_EDGES)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_DEPCRUISE", "/nonexistent")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", "true")
    return root


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_init_paths_measures_only_the_chosen_plugin(
    monorepo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(
        capsys, "init", "--root", str(monorepo), "--paths", "plugins/alpha/**"
    )
    assert code == 0, err
    cfg = load_config(monorepo)
    assert cfg.source == ("plugins/alpha/**/*.py", "plugins/alpha/**/*.sh")
    assert all(glob.startswith("plugins/alpha/") for glob in cfg.tests)
    modules = {m.name: m for m in cfg.modules}
    assert "tests.alpha" in modules
    source = [name for name in modules if not name.startswith("tests.")]
    assert source == ["tests", "alpha-hooks", "alpha.sub", "alpha", "unassigned"]
    # run_alpha.py alone is left in scripts/, so alpha takes it.
    assert modules["alpha"].paths == (
        "plugins/alpha/scripts/alpha/**",
        "plugins/alpha/scripts/**",
    )
    assert modules["alpha"].budget_lines == 10  # 8 lines + 15%
    # alpha's 5 test lines + 15% now sit in tests.alpha, so the catch-all is empty.
    assert modules["tests.alpha"].budget_lines == 6
    assert modules["tests"].budget_lines == 0
    assert modules["unassigned"].budget_lines == 0
    baseline = load_baseline(monorepo)
    every = [ident for ids in baseline.sections.values() for ident in ids]
    assert not [i for i in every if "beta" in i or "top.py" in i]
    code, out, _ = run(capsys, "check", "--root", str(monorepo))
    assert code == 0
    assert "0 fail" in out.splitlines()[-1], out


def test_init_paths_takes_a_wildcard_folder(
    monorepo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(
        capsys, "init", "--root", str(monorepo), "--paths", "plugins/*/**"
    )
    assert code == 0, err
    cfg = load_config(monorepo)
    names = [m.name for m in cfg.modules if not m.name.startswith("tests.")]
    # beta's package has 2 files, under the minimum, so its folder keeps it.
    assert names == [
        "tests",
        "alpha-hooks",
        "alpha.sub",
        "alpha",
        "beta-scripts",
        "unassigned",
    ]
    assert cfg.source == ("plugins/*/**/*.py", "plugins/*/**/*.sh")


def test_unscoped_init_covers_every_supported_source_suffix(
    monorepo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(capsys, "init", "--root", str(monorepo))[0] == 0
    cfg = load_config(monorepo)
    assert cfg.source == tuple(f"**/*{suffix}" for suffix in sorted(SOURCE_SUFFIXES))
    assert cfg.tests == TEST_GLOBS


@pytest.mark.parametrize(
    ("given", "message"),
    [
        ("plugins/alpha/*.py", "a glob that matches only folders"),
        ("plugins/alpha/scripts/run_alpha.py", "must be a folder"),
        ("plugins/gamma", "does not exist"),
        ("../x/**", "inside the repo"),
        ("plugins/**/hooks/**", "no ** before the final /**"),
        ("docs/**", "holds no source files"),
    ],
)
def test_init_rejects_bad_paths(
    monorepo: Path, capsys: pytest.CaptureFixture[str], given: str, message: str
) -> None:
    code, _, err = run(capsys, "init", "--root", str(monorepo), "--paths", given)
    assert code == 2
    assert len(err.splitlines()) == 1
    assert message in err
    assert not (monorepo / "agent-practice-sprawl.toml").exists()


def test_init_rejects_nested_paths(
    monorepo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(
        capsys,
        "init",
        "--root",
        str(monorepo),
        "--paths",
        "plugins/**",
        "plugins/alpha/**",
    )
    assert code == 2
    assert (
        "--paths plugins/** and plugins/alpha/** overlap: folder plugins holds "
        "plugins/alpha" in err
    )


def test_init_drops_a_path_another_already_covers(
    monorepo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(
        capsys,
        "init",
        "--root",
        str(monorepo),
        "--paths",
        "plugins/*/**",
        "plugins/alpha/**",
    )
    assert code == 0, err
    assert load_config(monorepo).source == ("plugins/*/**/*.py", "plugins/*/**/*.sh")


def test_init_takes_a_glob_of_folders_without_slash_stars(
    monorepo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, err = run(capsys, "init", "--root", str(monorepo), "--paths", "plugins/*")
    assert code == 0, err
    assert load_config(monorepo).source == ("plugins/*/**/*.py", "plugins/*/**/*.sh")


def test_new_folder_after_init_lands_in_the_module_around_it(
    monorepo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        run(capsys, "init", "--root", str(monorepo), "--paths", "plugins/*/**")[0] == 0
    )
    cfg = load_config(monorepo)
    assert module_of(cfg, "plugins/alpha/scripts/newdir/z.py") == "alpha"
    assert module_of(cfg, "plugins/alpha/scripts/alpha/newsub/z.py") == "alpha"
    assert module_of(cfg, "plugins/alpha/scripts/alpha/sub/new.py") == "alpha.sub"
    assert module_of(cfg, "plugins/beta/newdir/z.py") == "unassigned"


def test_parse_paths_accepts_a_folder_name(tmp_path: Path) -> None:
    (tmp_path / "lib").mkdir()
    assert parse_paths(tmp_path, ["./lib/"]) == PathScope(("lib",))
    assert parse_paths(tmp_path, ["**"]) == PathScope()
    with pytest.raises(PathsError):
        parse_paths(tmp_path, ["missing"])


def test_same_folder_name_under_two_roots_gets_unique_names(tmp_path: Path) -> None:
    files = {"a/x/lib/m.ts": "x\n", "b/x/lib/n.ts": "x\n"}
    scope = PathScope(("a/x", "b/x"))
    layout = layout_of(tmp_path, files, scope)
    assert [m.name for m in layout.modules] == ["a-x-lib", "b-x-lib"]
