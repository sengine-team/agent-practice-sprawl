"""Tests for reading import edges from a plain farm folder."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.portfolio.deps.edges import farm_scan_args, folder_files

if TYPE_CHECKING:
    from pathlib import Path

BASE = ["--no-config", "--ts-config", "tsconfig.json", "--output-type", "json"]


def test_farm_scan_args_add_tests_folder_and_top_file_beside_src() -> None:
    listed = ["src/a.ts", "tests/a.test.ts", "tests/deep/b.test.ts", "top.test.ts"]
    assert farm_scan_args(".", "tsconfig.json", listed) == [
        *BASE,
        "src",
        "tests",
        "top.test.ts",
    ]


def test_farm_scan_args_in_a_subfolder_keep_the_folder_prefix() -> None:
    listed = ["web/src/a.ts", "web/tests/a.test.ts"]
    assert farm_scan_args("web", "web/tsconfig.json", listed)[-2:] == [
        "web/src",
        "web/tests",
    ]


def test_farm_scan_args_without_src_scan_the_whole_folder() -> None:
    args = farm_scan_args(".", "tsconfig.json", ["lib/a.ts", "tests/a.test.ts"])
    assert args == [*BASE, "--exclude", "node_modules", "."]


def test_folder_files_skip_git_and_installed_packages(tmp_path: Path) -> None:
    for name in ("a.py", "pkg/b.py", ".git/HEAD", "node_modules/x/i.js"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("", encoding="utf-8")
    assert folder_files(tmp_path) == ["a.py", "pkg/b.py"]
