"""Deterministic cold vs warm cache, file-read, and AST-parse counts on real sprawl analysis."""

from __future__ import annotations

import ast
import json
import tempfile
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

from agent_practice_sprawl import files as sprawl_files, lines as sprawl_lines
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.portfolio.deps import supply
from agent_practice_sprawl.portfolio.tools.scancache import ScanCache
from agent_practice_sprawl.readers.matches import Match
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.scope import clustering
from agent_practice_sprawl.smells import explained, handlers, ruff

if TYPE_CHECKING:
    from collections.abc import Sequence

PACKAGES = 4
FILES_PER_PACKAGE = 5
SOURCE_FILE_COUNT = PACKAGES * (FILES_PER_PACKAGE + 1)
MODULE_FILE_COUNT = PACKAGES * FILES_PER_PACKAGE

_MOD_BODY = """# Copyright 2026 Other Corp
# SPDX-License-Identifier: MIT
import logging


def handle(flag: bool) -> int:
    try:
        return 1 if flag else 2
    except Exception as exc:
        logging.error(exc)
        return 0


def handle_again(flag: bool) -> int:
    try:
        return 3 if flag else 4
    except Exception as exc:
        logging.error(exc)
        return 0
"""

_SHELL_BODY = """#!/usr/bin/env bash
rm -f a.tmp || true # may fail: file may not exist yet
rm -f b.tmp || true # may fail: file may not exist yet
"""

_CFG_TEXT = """[growth]
source = ["pkg_*/**/*.py"]
tests = ["tests/**"]
vendor = ["vendor/**"]

[[module]]
name = "pkg0"
paths = ["pkg_0/**"]
budget_lines = 100
reason = "seeded fixture"

[[module]]
name = "pkg1"
paths = ["pkg_1/**"]
budget_lines = 100
reason = "seeded fixture"

[[module]]
name = "pkg2"
paths = ["pkg_2/**"]
budget_lines = 100
reason = "seeded fixture"

[[module]]
name = "pkg3"
paths = ["pkg_3/**"]
budget_lines = 100
reason = "seeded fixture"
"""


def _seed_mini_repo(
    root: Path, sh_root: Path
) -> tuple[list[str], list[str], list[str]]:
    all_py: list[str] = []
    mod_py: list[str] = []
    sh_files: list[str] = []
    for p in range(PACKAGES):
        pkg = root / f"pkg_{p}"
        pkg.mkdir(parents=True)
        init = pkg / "__init__.py"
        init.write_text(f'"""Package {p}."""\n', encoding="utf-8")
        all_py.append(f"pkg_{p}/__init__.py")
        sh_pkg = sh_root / f"pkg_{p}"
        sh_pkg.mkdir(parents=True)
        for m in range(FILES_PER_PACKAGE):
            mod = pkg / f"mod_{m}.py"
            mod.write_text(_MOD_BODY + f"# seed {p}-{m}\n", encoding="utf-8")
            rel = f"pkg_{p}/mod_{m}.py"
            all_py.append(rel)
            mod_py.append(rel)
            sh = sh_pkg / f"job_{m}.sh"
            sh.write_text(_SHELL_BODY, encoding="utf-8")
            sh_files.append(f"pkg_{p}/job_{m}.sh")
    (root / "vendor").mkdir()
    (root / "vendor" / "dep.py").write_text("# Copyright Vendor\n", encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_app.py").write_text("assert True\n", encoding="utf-8")
    return sorted(all_py), sorted(mod_py), sorted(sh_files)


def _measure_scancode_cache(root: Path, state: Path, counts: Counter[str]) -> None:
    cfg = parse_config(_CFG_TEXT)
    cache_path = state / "scancode-cache.json"
    phase = ["cold"]
    real_blob_sha = supply.blob_sha

    def counted_blob_sha(path: Path) -> str:
        counts[f"scancode.{phase[0]}.blob_reads"] += 1
        return real_blob_sha(path)

    def fake_scancode(
        _env: str,
        _default: Sequence[str],
        args: Sequence[str],
        cwd: Path,
        _timeout: float,
    ) -> ToolResult:
        counts[f"scancode.{phase[0]}.batches"] += 1
        staged = cwd / args[-1]
        entries = []
        for path in sorted(staged.rglob("*")):
            if path.is_file():
                counts[f"scancode.{phase[0]}.files"] += 1
                rel = path.relative_to(cwd).as_posix()
                entries.append(
                    {
                        "path": rel,
                        "type": "file",
                        "holders": [{"holder": "Other Corp"}],
                        "detected_license_expression_spdx": "MIT",
                        "scan_errors": [],
                    }
                )
        return ToolResult(ok=True, stdout=json.dumps({"files": entries}), error="")

    with ExitStack() as stack:
        stack.enter_context(
            patch.object(supply, "blob_sha", side_effect=counted_blob_sha)
        )
        stack.enter_context(patch.object(supply, "run_tool", side_effect=fake_scancode))
        cold_cache = ScanCache(cache_path, supply.SCANCODE_VERSION)
        cold = supply.copied_files(root, cfg, cold_cache)
        assert not isinstance(cold, ToolResult), cold
        assert len(cold.files) == SOURCE_FILE_COUNT

        phase[0] = "warm"
        warm_cache = ScanCache(cache_path, supply.SCANCODE_VERSION)
        warm = supply.copied_files(root, cfg, warm_cache)
        assert not isinstance(warm, ToolResult), warm
        assert len(warm.files) == SOURCE_FILE_COUNT

        phase[0] = "edit"
        target = root / "pkg_0" / "mod_0.py"
        target.write_text(
            target.read_text(encoding="utf-8") + "# changed\n", encoding="utf-8"
        )
        edit_cache = ScanCache(cache_path, supply.SCANCODE_VERSION)
        edited = supply.copied_files(root, cfg, edit_cache)
        assert not isinstance(edited, ToolResult), edited
        assert len(edited.files) == SOURCE_FILE_COUNT


def _measure_module_cache(all_py: list[str], counts: Counter[str]) -> None:
    cfg = parse_config(_CFG_TEXT)
    sprawl_files._glob_union.cache_clear()
    sprawl_files._posix_text.cache_clear()
    sprawl_lines._MODULE_OF_CACHE.clear()
    phase = ["cold"]
    real_translate = sprawl_files.glob.translate
    real_matches = sprawl_lines.matches

    def counted_translate(*args: object, **kwargs: object) -> str:
        counts[f"module_cache.{phase[0]}.glob_compiles"] += 1
        return real_translate(*args, **kwargs)  # pyright: ignore[reportArgumentType]

    def counted_matches(path: str, globs: Sequence[str]) -> bool:
        counts[f"module_cache.{phase[0]}.matches"] += 1
        return real_matches(path, globs)

    with ExitStack() as stack:
        stack.enter_context(
            patch.object(sprawl_files.glob, "translate", side_effect=counted_translate)
        )
        stack.enter_context(
            patch.object(sprawl_lines, "matches", side_effect=counted_matches)
        )
        cold_owners = [sprawl_lines.module_of(cfg, path) for path in all_py]
        assert all(owner.startswith("pkg") for owner in cold_owners)
        phase[0] = "warm"
        warm_owners = [sprawl_lines.module_of(cfg, path) for path in all_py]
        assert warm_owners == cold_owners


def _measure_ast_and_reads(
    root: Path,
    sh_root: Path,
    all_py: list[str],
    mod_py: list[str],
    sh_files: list[str],
    counts: Counter[str],
) -> None:
    real_parse = ast.parse

    def counted_handler_parse(
        source: str | bytes, *args: object, **kwargs: object
    ) -> ast.AST:
        counts["ast.ruff_handlers.parses"] += 1
        return real_parse(source, *args, **kwargs)  # pyright: ignore[reportArgumentType]

    def counted_init_parse(
        source: str | bytes, *args: object, **kwargs: object
    ) -> ast.AST:
        counts["ast.trivial_inits.parses"] += 1
        return real_parse(source, *args, **kwargs)  # pyright: ignore[reportArgumentType]

    findings = [(path, line, ruff.BROAD_EXCEPT) for path in mod_py for line in (9, 17)]
    with patch.object(handlers.ast, "parse", side_effect=counted_handler_parse):
        remaining = ruff._without_reported(root, findings)
    assert remaining == []

    with patch.object(clustering.ast, "parse", side_effect=counted_init_parse):
        inits = clustering.trivial_inits(root, all_py)
    assert len(inits) == PACKAGES

    matches: list[Match] = []
    for path in sh_files:
        raw = (sh_root / path).read_bytes()
        pos = 0
        for line_no in (2, 3):
            idx = raw.index(b"|| true", pos)
            matches.append(
                Match(explained.RULE, path, line_no, {}, byte_range=(idx, idx + 7))
            )
            pos = idx + 7

    real_read_bytes = Path.read_bytes

    def counted_read_bytes(self: Path) -> bytes:
        counts["reads.explained.files"] += 1
        return real_read_bytes(self)

    with patch.object(Path, "read_bytes", counted_read_bytes):
        kept = explained.without_explained(sh_root, matches)
    assert kept == []


def measure() -> dict[str, int]:
    counts: Counter[str] = Counter(
        {
            "scancode.cold.batches": 0,
            "scancode.cold.files": 0,
            "scancode.cold.blob_reads": 0,
            "scancode.warm.batches": 0,
            "scancode.warm.files": 0,
            "scancode.edit.batches": 0,
            "scancode.edit.files": 0,
            "module_cache.cold.glob_compiles": 0,
            "module_cache.cold.matches": 0,
            "module_cache.warm.glob_compiles": 0,
            "module_cache.warm.matches": 0,
            "ast.ruff_handlers.parses": 0,
            "ast.trivial_inits.parses": 0,
            "reads.explained.files": 0,
        }
    )
    with tempfile.TemporaryDirectory(prefix="sprawl-analysis-work-") as tmp:
        base = Path(tmp)
        repo = base / "repo"
        sh_repo = base / "sh_repo"
        state = base / "state"
        repo.mkdir()
        sh_repo.mkdir()
        state.mkdir()
        all_py, mod_py, sh_files = _seed_mini_repo(repo, sh_repo)
        _measure_scancode_cache(repo, state, counts)
        _measure_module_cache(all_py, counts)
        _measure_ast_and_reads(repo, sh_repo, all_py, mod_py, sh_files, counts)
    return {key: counts[key] for key in sorted(counts)}


if __name__ == "__main__":
    print(json.dumps(measure()))
