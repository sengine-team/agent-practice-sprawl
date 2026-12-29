from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from agent_practice_sprawl.baseline import Baseline
from agent_practice_sprawl.checks.code_sources import repo_checks_source
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.checks.repo_checks import (
    hygiene_check,
    rejected_present,
    run_boundaries,
)
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.commands.report import info_notes
from agent_practice_sprawl.config import Config, Rejected
from agent_practice_sprawl.config.model import Boundary, Hygiene
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.records import Measurement
from agent_practice_sprawl.shscan.scan import UNRESOLVED_KEY

if TYPE_CHECKING:
    from collections.abc import Callable


def make_config(
    *,
    rejected: tuple[Rejected, ...] = (),
    boundaries: tuple[Boundary, ...] = (),
    hygiene: Hygiene | None = None,
) -> Config:
    return Config(
        mode="observe",
        source=("**",),
        tests=("tests/**",),
        modules=(),
        cyclomatic_limit=15,
        warn_lines=800,
        dup_min_lines=12,
        rejected=rejected,
        boundaries=boundaries,
        hygiene=hygiene or Hygiene((), False, None),
    )


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def git_out(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def commit(root: Path, message: str) -> None:
    git(root, "commit", "-q", "--allow-empty", "-m", message)


def test_rejected_path_reported(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = git_repo(
        {"src/ok.py": "x = 1\n", "src/plugins/a.py": "", "tests/plugins/t.py": ""}
    )
    (root / "src/plugins/untracked.py").write_text("", encoding="utf-8")
    rejected = Rejected("plugins", ("**/plugins/**",), "no plugin system")
    other = Rejected("gone", ("**/nothing/**",), "never")
    found = rejected_present(root, make_config(rejected=(rejected, other)))
    assert found == {
        "plugins": [
            "src/plugins/a.py",
            "src/plugins/untracked.py",
            "tests/plugins/t.py",
        ]
    }


def test_boundary_fail_and_error(tmp_path: Path) -> None:
    cfg = make_config(
        boundaries=(
            Boundary("good", (sys.executable, "-c", "raise SystemExit(0)")),
            Boundary("bad", (sys.executable, "-c", "raise SystemExit(1)")),
            Boundary("missing", ("/nonexistent",)),
        )
    )
    result = run_boundaries(tmp_path, cfg)
    assert result["good"] == "pass"
    assert result["bad"] == "fail"
    assert result["missing"].startswith("error: ")
    assert "\n" not in result["missing"]


def test_boundary_timeout_is_error(tmp_path: Path) -> None:
    cfg = make_config(
        boundaries=(
            Boundary("slow", (sys.executable, "-c", "import time; time.sleep(5)")),
        )
    )
    result = run_boundaries(tmp_path, cfg, timeout=0.2)
    assert result["slow"].startswith("error: ")
    assert "timeout" in result["slow"]


def test_missing_required_file(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = git_repo({"README.md": "hi\n"})
    cfg = make_config(hygiene=Hygiene(("AGENTS.md", "README.md"), False, None))
    assert hygiene_check(root, cfg).failures == ["missing AGENTS.md"]


def test_pytest_timeout_detected_in_addopts(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    cfg = make_config(hygiene=Hygiene((), True, None))
    root = git_repo(
        {
            "tests/test_a.py": "",
            "pyproject.toml": '[tool.pytest.ini_options]\naddopts = "-q --timeout=30"\n',
        }
    )
    assert hygiene_check(root, cfg).failures == []


def test_pytest_timeout_missing_reported(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    cfg = make_config(hygiene=Hygiene((), True, None))
    root = git_repo(
        {"tests/test_a.py": "", "pyproject.toml": "[tool.pytest.ini_options]\n"}
    )
    assert hygiene_check(root, cfg).failures == ["pytest has no timeout"]


def _timeout_failures(
    git_repo: Callable[[dict[str, str]], Path], files: dict[str, str]
) -> list[str]:
    cfg = make_config(hygiene=Hygiene((), True, None))
    return hygiene_check(git_repo({"test_a.py": "", **files}), cfg).failures


NO_TIMEOUT = ["pytest has no timeout"]


def test_pytest_timeout_dependency_alone_fails(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {"pyproject.toml": 'dependencies = ["pytest-timeout>=2"]\n'}
    assert _timeout_failures(git_repo, files) == NO_TIMEOUT


def test_pytest_timeout_zero_fails(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {"pyproject.toml": "[tool.pytest.ini_options]\ntimeout = 0\n"}
    assert _timeout_failures(git_repo, files) == NO_TIMEOUT


def test_pytest_timeout_in_pyproject_table(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {"pyproject.toml": "[tool.pytest.ini_options]\ntimeout = 120\n"}
    assert _timeout_failures(git_repo, files) == []


def test_pytest_timeout_in_pytest_ini(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    assert _timeout_failures(git_repo, {"pytest.ini": "[pytest]\ntimeout = 20\n"}) == []


def test_pytest_timeout_in_tox_ini(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    assert _timeout_failures(git_repo, {"tox.ini": "[pytest]\ntimeout = 20\n"}) == []


def test_pytest_timeout_in_setup_cfg(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {"setup.cfg": "[tool:pytest]\ntimeout = 20\n"}
    assert _timeout_failures(git_repo, files) == []


def test_pytest_timeout_addopts_with_space(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    spaced = {"pytest.ini": "[pytest]\naddopts = -q --timeout 30\n"}
    assert _timeout_failures(git_repo, spaced) == []


def test_pytest_timeout_addopts_zero_overrides_ini(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    zero = {"pytest.ini": "[pytest]\ntimeout = 30\naddopts = --timeout=0\n"}
    assert _timeout_failures(git_repo, zero) == NO_TIMEOUT


def test_pytest_timeout_follows_pytest_precedence(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {
        "pytest.ini": "[pytest]\n",
        "tox.ini": "[pytest]\ntimeout = 20\n",
    }
    assert _timeout_failures(git_repo, files) == NO_TIMEOUT


def test_pytest_timeout_non_numeric_fails(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {"pytest.ini": "[pytest]\ntimeout = soon\n"}
    assert _timeout_failures(git_repo, files) == NO_TIMEOUT


def test_pytest_toml_sets_timeout(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    assert _timeout_failures(git_repo, {"pytest.toml": "[pytest]\ntimeout = 5\n"}) == []


def test_dot_pytest_ini_and_toml_are_read(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {".pytest.toml": "[pytest]\ntimeout = 5\n"}
    assert _timeout_failures(git_repo, files) == []


def test_dot_pytest_ini_sets_timeout(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {".pytest.ini": "[pytest]\ntimeout = 5\n"}
    assert _timeout_failures(git_repo, files) == []


def test_pytest_toml_without_timeout_beats_pyproject(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {
        "pytest.toml": "[pytest]\n",
        "pyproject.toml": "[tool.pytest.ini_options]\ntimeout = 120\n",
    }
    assert _timeout_failures(git_repo, files) == NO_TIMEOUT


def test_native_tool_pytest_table(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {"pyproject.toml": "[tool.pytest]\ntimeout = 9\n"}
    assert _timeout_failures(git_repo, files) == []


def test_addopts_as_toml_list(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {
        "pyproject.toml": '[tool.pytest.ini_options]\naddopts = ["-q", "--timeout=30"]\n'
    }
    assert _timeout_failures(git_repo, files) == []


def test_timeout_flag_in_tox_ini(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {"tox.ini": "[pytest]\naddopts = --timeout=30\n"}
    assert _timeout_failures(git_repo, files) == []


def test_timeout_flag_in_setup_cfg(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {"setup.cfg": "[tool:pytest]\naddopts = --timeout=30\n"}
    assert _timeout_failures(git_repo, files) == []


def test_negative_timeout_fails(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {"pytest.ini": "[pytest]\ntimeout = -5\n"}
    assert _timeout_failures(git_repo, files) == NO_TIMEOUT


def test_boolean_timeout_fails(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    assert (
        _timeout_failures(git_repo, {"pytest.toml": "[pytest]\ntimeout = true\n"})
        == NO_TIMEOUT
    )


def test_malformed_pytest_ini_stops_the_search(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {
        "pytest.ini": "[pytest\ntimeout = 5\n",
        "tox.ini": "[pytest]\ntimeout = 20\n",
    }
    assert _timeout_failures(git_repo, files) == NO_TIMEOUT


def test_malformed_pytest_toml_stops_the_search(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {
        "pytest.toml": "not [ valid",
        "pyproject.toml": "[tool.pytest.ini_options]\ntimeout = 120\n",
    }
    assert _timeout_failures(git_repo, files) == NO_TIMEOUT


def test_malformed_tox_ini_stops_the_search(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    files = {
        "tox.ini": "[pytest\ntimeout = 5\n",
        "setup.cfg": "[tool:pytest]\ntimeout = 20\n",
    }
    assert _timeout_failures(git_repo, files) == NO_TIMEOUT


def test_malformed_setup_cfg_gives_no_timeout(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    assert _timeout_failures(git_repo, {"setup.cfg": "[tool:pytest\n"}) == NO_TIMEOUT


def test_non_utf8_config_stops_the_search(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"test_a.py": "", "tox.ini": "[pytest]\ntimeout = 20\n"})
    (root / "pytest.ini").write_bytes(b"[pytest]\ntimeout = 5\n\xff\xfe\n")
    cfg = make_config(hygiene=Hygiene((), True, None))
    assert hygiene_check(root, cfg).failures == NO_TIMEOUT


def test_repo_root_timeout_passes(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root_pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    files = {"pyproject.toml": root_pyproject.read_text(encoding="utf-8")}
    assert _timeout_failures(git_repo, files) == []


def test_pytest_timeout_skipped_without_tests(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    cfg = make_config(hygiene=Hygiene((), True, None))
    root = git_repo({"README.md": "hi\n"})
    assert hygiene_check(root, cfg).failures == []


def test_pytest_timeout_off_is_skipped(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    cfg = make_config(hygiene=Hygiene((), False, None))
    root = git_repo({"test_a.py": "", "pyproject.toml": "[tool.pytest.ini_options]\n"})
    assert hygiene_check(root, cfg).failures == []


def test_malformed_pyproject_does_not_raise(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    cfg = make_config(hygiene=Hygiene((), True, None))
    root = git_repo({"test_a.py": "", "pyproject.toml": "not [ valid toml"})
    assert hygiene_check(root, cfg).failures == ["pytest has no timeout"]


def _with_upstream(root: Path, bare: Path) -> None:
    git(bare.parent, "init", "-q", "--bare", str(bare))
    git(root, "remote", "add", "origin", str(bare))
    git(root, "push", "-q", "-u", "origin", "HEAD")


def test_unpushed_skipped_without_a_remote(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"a.txt": "a\n"})
    for index in range(39):
        commit(root, f"c{index}")
    cfg = make_config(hygiene=Hygiene((), False, 30))
    result = hygiene_check(root, cfg)
    assert result.failures == []
    assert result.note == "unpushed-commits check skipped: no remote"


def test_unpushed_skipped_with_a_remote_but_no_upstream(
    git_repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    root = git_repo({"a.txt": "a\n"})
    git(tmp_path, "init", "-q", "--bare", str(tmp_path / "remote.git"))
    git(root, "remote", "add", "origin", str(tmp_path / "remote.git"))
    for index in range(40):
        commit(root, f"c{index}")
    branch = git_out(root, "branch", "--show-current")
    cfg = make_config(hygiene=Hygiene((), False, 30))
    result = hygiene_check(root, cfg)
    assert result.failures == []
    assert result.note == f"unpushed-commits check skipped: no upstream for {branch}"


def test_unpushed_fails_past_the_limit_and_passes_under_it(
    git_repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    root = git_repo({"a.txt": "a\n"})
    _with_upstream(root, tmp_path / "remote.git")
    for index in range(3):
        commit(root, f"c{index}")
    cfg = make_config(hygiene=Hygiene((), False, 30))
    assert hygiene_check(root, cfg) == ([], None)
    for index in range(28):
        commit(root, f"d{index}")
    assert hygiene_check(root, cfg).failures == ["31 unpushed commits (limit 30)"]


def test_unpushed_note_reaches_info_notes(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"a.txt": "a\n"})
    cfg = make_config(hygiene=Hygiene((), False, 30))
    extra = repo_checks_source(root, cfg, SharedInputs([], [])).extra
    m = Measurement({}, {}, extra, {}, {}, {})
    assert info_notes(m) == ["unpushed-commits check skipped: no remote"]


def test_unpushed_counts_against_upstream(
    git_repo: Callable[[dict[str, str]], Path], tmp_path: Path
) -> None:
    root = git_repo({"a.txt": "a\n"})
    _with_upstream(root, tmp_path / "remote.git")
    commit(root, "two")
    commit(root, "three")
    cfg = make_config(hygiene=Hygiene((), False, 1))
    assert hygiene_check(root, cfg).failures == ["2 unpushed commits (limit 1)"]


def test_detached_head_is_skipped_with_a_note(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"a.txt": "a\n"})
    commit(root, "two")
    git(root, "checkout", "-q", "--detach")
    cfg = make_config(hygiene=Hygiene((), False, 1))
    result = hygiene_check(root, cfg)
    assert result.failures == []
    assert result.note == "unpushed-commits check skipped: detached HEAD"


def test_unpushed_skipped_when_git_fails(tmp_path: Path) -> None:
    cfg = make_config(hygiene=Hygiene((), False, 0))
    assert hygiene_check(tmp_path, cfg).failures == []


def test_root_source_files_limit_and_allowlist(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo(
        {
            "a.py": "x = 1\n",
            "b.py": "y = 2\n",
            "src/c.py": "z = 3\n",
            "README.md": "# hi\n",
        }
    )
    cfg = make_config(hygiene=Hygiene((), False, None, max_root_source_files=1))
    assert hygiene_check(root, cfg).failures == [
        "2 source files at repo root (max 1): a.py, b.py; move project code into folders"
    ]
    cfg_allow = make_config(
        hygiene=Hygiene(
            (), False, None, max_root_source_files=1, root_source_allow=("a.py",)
        )
    )
    assert hygiene_check(root, cfg_allow).failures == []


def test_unresolved_shell_source_is_graph_coverage_warning(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    script = '#!/bin/bash\nsource "$LIB/x.sh"\n. ./lib.sh\n'
    root = git_repo({"run.sh": script, "lib.sh": "true\n", "skip.sh": script})
    shared = SharedInputs(["run.sh", "lib.sh"], [])
    extra = repo_checks_source(root, make_config(), shared).extra
    detail = (
        'unresolved shell source "$LIB/x.sh"; its edge is not in the graph. '
        "Add a # shellcheck source= directive"
    )
    assert extra[UNRESOLVED_KEY] == {"run.sh:2": detail}
    m = Measurement({}, {}, extra, {}, {}, {})
    assert Finding("graph-coverage", "run.sh:2", detail, "warn") in compare(
        m, Baseline(sections={}), make_config()
    )


def test_resolved_shell_sources_leave_no_extra(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"run.sh": "#!/bin/sh\n. ./lib.sh\n", "lib.sh": "true\n"})
    shared = SharedInputs(["run.sh", "lib.sh"], [])
    assert UNRESOLVED_KEY not in repo_checks_source(root, make_config(), shared).extra
