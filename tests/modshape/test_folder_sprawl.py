"""Tests for the ``folder-sprawl`` directory-hygiene check."""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline, Entry
from agent_practice_sprawl.checks.details import section_severity
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.modshape.folders import (
    FOLDER_SPRAWL,
    folder_sprawl,
    folder_sprawl_detail,
)
from agent_practice_sprawl.records import Measurement
from agent_practice_sprawl.sidecar import ConfigError
from agent_practice_sprawl.weakening.config_diff import config_weakenings

if TYPE_CHECKING:
    from pathlib import Path

BASE_TOML = """
[growth]
mode = "enforce"
"""


def _init_git_repo(root: Path, files: dict[str, str]) -> Path:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    return root


def test_crowded_dir_and_repo_root_and_ignored_sprawl_dir(tmp_path: Path) -> None:
    files = {
        "a.txt": "1",
        "b.txt": "2",
        "c.txt": "3",
        "pkg/f1.py": "x = 1\n",
        "pkg/f2.py": "x = 2\n",
        "pkg/f3.py": "x = 3\n",
        "pkg/sub/only.py": "x = 0\n",
        ".agent-practice-sprawl/a.json": "{}",
        ".agent-practice-sprawl/b.json": "{}",
        ".agent-practice-sprawl/c.json": "{}",
    }
    _init_git_repo(tmp_path, files)
    cfg = parse_config(BASE_TOML + "\n[hygiene]\nmax_files_per_dir = 2\n")
    counts = folder_sprawl(tmp_path, cfg)
    assert counts == {"dir:.": 3, "dir:pkg": 3}


def test_max_files_per_dir_zero_disables_crowded_dir_check(tmp_path: Path) -> None:
    files = {f"pkg/f{i}.py": "" for i in range(5)}
    _init_git_repo(tmp_path, files)
    cfg = parse_config(BASE_TOML + "\n[hygiene]\nmax_files_per_dir = 0\n")
    assert folder_sprawl(tmp_path, cfg) == {}


def test_negative_max_files_per_dir_rejected() -> None:
    with pytest.raises(ConfigError, match="max_files_per_dir"):
        parse_config(BASE_TOML + "\n[hygiene]\nmax_files_per_dir = -1\n")


def test_allowed_top_dirs_unset_vs_set_and_ignores_dot_dirs(tmp_path: Path) -> None:
    files = {
        "README.md": "hi",
        "src/app.py": "",
        "tests/test_app.py": "",
        "scratch/tmp.txt": "",
        ".github/workflows/ci.yml": "",
        ".agent-practice-sprawl/baseline.json": "{}",
    }
    _init_git_repo(tmp_path, files)

    cfg_unset = parse_config(BASE_TOML)
    assert folder_sprawl(tmp_path, cfg_unset) == {}

    cfg_set = parse_config(
        BASE_TOML + '\n[hygiene]\nallowed_top_dirs = ["src", "tests"]\n'
    )
    assert folder_sprawl(tmp_path, cfg_set) == {"top-dir:scratch": 1}


def test_baseline_stay_grow_tighten_and_detail() -> None:
    cfg = parse_config(
        BASE_TOML + '\n[hygiene]\nmax_files_per_dir = 2\nallowed_top_dirs = ["src"]\n'
    )
    assert section_severity(FOLDER_SPRAWL, cfg) == "warn"
    base = Baseline(
        sections={
            FOLDER_SPRAWL: {
                "dir:pkg": Entry(value=4),
                "top-dir:legacy": Entry(value=1),
            }
        }
    )

    def _meas(counts: dict[str, int]) -> Measurement:
        return Measurement(
            module_lines={},
            counts={FOLDER_SPRAWL: counts},
            extra={},
            large_files={},
            unavailable={},
            sections_by_source={FOLDER_SPRAWL: [FOLDER_SPRAWL]},
        )

    # Stay at baseline: no findings.
    stay = _meas({"dir:pkg": 4, "top-dir:legacy": 1})
    assert compare(stay, base, cfg) == []

    # Tighten below baseline: no findings.
    tighten = _meas({"dir:pkg": 3})
    assert compare(tighten, base, cfg) == []

    # Grow above baseline + new disallowed top-dir: warn findings.
    grow = _meas({"dir:pkg": 5, "top-dir:legacy": 1, "top-dir:extra": 1})
    findings = compare(grow, base, cfg)
    assert [(f.kind, f.identity, f.severity) for f in findings] == [
        (FOLDER_SPRAWL, "dir:pkg", "warn"),
        (FOLDER_SPRAWL, "top-dir:extra", "warn"),
    ]
    assert findings[0].detail == "5 files (baseline 4, limit 2)"
    assert (
        findings[1].detail
        == "top-level directory not in [hygiene] allowed_top_dirs (baseline none)"
    )
    assert folder_sprawl_detail("other", "dir:pkg", 5, "4", cfg) is None


def test_config_diff_weakening_for_max_files_per_dir() -> None:
    head_text = BASE_TOML + "\n[hygiene]\nmax_files_per_dir = 25\n"
    head = parse_config(head_text)

    raised_text = BASE_TOML + "\n[hygiene]\nmax_files_per_dir = 30\n"
    weakenings, _, _, _ = config_weakenings(
        head, parse_config(raised_text), head_text, raised_text
    )
    assert [(w.identity, w.before, w.after) for w in weakenings] == [
        ("hygiene.max_files_per_dir", "25", "30")
    ]

    disabled_text = BASE_TOML + "\n[hygiene]\nmax_files_per_dir = 0\n"
    weakenings, _, _, _ = config_weakenings(
        head, parse_config(disabled_text), head_text, disabled_text
    )
    assert [(w.identity, w.before, w.after) for w in weakenings] == [
        ("hygiene.max_files_per_dir", "25", "0")
    ]

    tighter_text = BASE_TOML + "\n[hygiene]\nmax_files_per_dir = 10\n"
    weakenings, _, _, _ = config_weakenings(
        head, parse_config(tighter_text), head_text, tighter_text
    )
    assert weakenings == []

    # Enabling from 0 to a positive limit is tightening, not weakening.
    weakenings, _, _, _ = config_weakenings(
        parse_config(disabled_text), head, disabled_text, head_text
    )
    assert weakenings == []
