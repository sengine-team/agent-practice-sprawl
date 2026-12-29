"""Tests for the weekly copied-file and vulnerability checks, on recorded tool output."""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.portfolio import supply_steps
from agent_practice_sprawl.portfolio.command import Outcome, run_portfolio
from agent_practice_sprawl.portfolio.deps import osv, supply
from agent_practice_sprawl.portfolio.deps.osv import (
    Advisory,
    stage_lockfiles,
    vulnerabilities,
)
from agent_practice_sprawl.portfolio.deps.supply import (
    CopiedFile,
    CopiedScan,
    copied_files,
)
from agent_practice_sprawl.portfolio.tools.repos import Repo, discover
from agent_practice_sprawl.portfolio.tools.scancache import (
    MAX_SCAN_ERRORS,
    ScanCache,
    Seen,
    blob_sha,
)
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.readers.tools import tool_deadline
from test_repos import NOW, cfg, git, make_repo

if TYPE_CHECKING:
    from collections.abc import Sequence

FIXTURES = Path(__file__).parents[1] / "fixtures"
FAKE_TOOL = f"{sys.executable} {FIXTURES / 'fake_tool.py'}"
SCANCODE_REPORT = FIXTURES / "scancode-two-files.json"
"""A real ScanCode 32.5.0 run on a folder named ``smoke``: ``a.py`` has an MIT
header and an Acme Widgets copyright line, ``b.py`` has neither."""
OSV_REPORT = FIXTURES / "osv-findings.json"
"""Written by hand to osv-scanner's JSON shape; osv-scanner is not installed here."""
NO_CONFIG = parse_config("")


def farm_folder(root: Path) -> Path:
    """A folder named ``smoke``, as the recorded run saw, with the two files."""
    folder = root / "smoke"
    folder.mkdir()
    (folder / "a.py").write_text("a = 1\n", encoding="utf-8")
    (folder / "b.py").write_text("b = 2\n", encoding="utf-8")
    return folder


def staged(args: Sequence[str], cwd: Path) -> list[str]:
    """The files ScanCode is asked to read: those under the folder named last in ``args``."""
    root = cwd / args[-1]
    return sorted(
        p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()
    )


@pytest.fixture
def scancode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(supply.SCANCODE_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(SCANCODE_REPORT))


def test_foreign_copyright_outside_vendor_flagged(
    tmp_path: Path, scancode: None
) -> None:
    found = copied_files(farm_folder(tmp_path), NO_CONFIG)
    assert found == CopiedScan([CopiedFile("a.py", ("Acme Widgets Inc.",), ("MIT",))])


def test_vendor_glob_exempt(tmp_path: Path, scancode: None) -> None:
    config = parse_config('[growth]\nvendor = ["a.py"]\n')
    assert copied_files(farm_folder(tmp_path), config) == CopiedScan([])


def test_own_copyright_holder_exempt(tmp_path: Path, scancode: None) -> None:
    config = parse_config('[reuse]\nown_copyright = ["acme widgets"]\n')
    assert copied_files(farm_folder(tmp_path), config) == CopiedScan([])


def test_license_header_without_a_holder_is_not_flagged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = json.loads(SCANCODE_REPORT.read_text(encoding="utf-8"))
    report["files"][1]["holders"] = []
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    monkeypatch.setenv(supply.SCANCODE_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(path))
    assert copied_files(farm_folder(tmp_path), NO_CONFIG) == CopiedScan([])


def test_vendor_files_are_not_sent_to_scancode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scancode: None
) -> None:
    argv = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    config = parse_config('[growth]\nvendor = ["a.py"]\n')
    copied_files(farm_folder(tmp_path), config)
    sent = json.loads(argv.read_text(encoding="utf-8"))
    assert "--" not in sent
    assert sent[-1] == "smoke"
    assert "a.py" not in sent
    assert "--copyright" in sent
    assert sent[sent.index("--json-pp") + 1] == "-"


def test_files_go_to_scancode_in_batches_of_500(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "many"
    folder.mkdir()
    for n in range(1001):
        (folder / f"f{n:04d}.py").write_text("x = 1\n", encoding="utf-8")
    sizes: list[int] = []

    def fake_run(
        _env: str,
        _default: tuple[str, ...],
        args: Sequence[str],
        cwd: Path,
        _timeout: float,
        **_kwargs: object,
    ) -> ToolResult:
        sizes.append(len(staged(args, cwd)))
        return ToolResult(ok=True, stdout='{"files": []}', error="")

    monkeypatch.setattr(supply, "run_tool", fake_run)
    assert copied_files(folder, NO_CONFIG) == CopiedScan([])
    assert sizes == [500, 500, 1]


def test_missing_or_broken_scancode_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = farm_folder(tmp_path)
    monkeypatch.setenv(supply.SCANCODE_ENV, str(tmp_path / "no-such-tool"))
    missing = copied_files(folder, NO_CONFIG)
    assert isinstance(missing, ToolResult)
    assert "not found" in missing.error
    garbage = tmp_path / "garbage.json"
    garbage.write_text("[1, 2]", encoding="utf-8")
    monkeypatch.setenv(supply.SCANCODE_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(garbage))
    broken = copied_files(folder, NO_CONFIG)
    assert isinstance(broken, ToolResult)
    assert broken.error == supply.UNPARSEABLE_SCANCODE


def test_scancode_default_is_pinned() -> None:
    assert f"scancode-toolkit=={supply.SCANCODE_VERSION}" in supply.SCANCODE_DEFAULT
    assert supply.SCANCODE_VERSION == "32.5.0"


@pytest.fixture
def osv_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(osv.OSV_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(OSV_REPORT))
    monkeypatch.setenv("FAKE_TOOL_EXIT", "1")  # osv-scanner exits 1 on findings


def test_osv_findings_listed(tmp_path: Path, osv_tool: None) -> None:
    folder = tmp_path / "app"
    folder.mkdir()
    found = vulnerabilities(folder)
    assert isinstance(found, list)
    assert [(a.package, a.version, a.ident) for a in found] == [
        ("jinja2", "3.1.2", "GHSA-h5c8-rqwp-cp95"),
        ("jinja2", "3.1.2", "GHSA-q2x7-8rv6-6q7h"),
    ]
    assert found[0] == Advisory(
        "PyPI",
        "jinja2",
        "3.1.2",
        "GHSA-h5c8-rqwp-cp95",
        "Jinja2 sandbox escape through the xmlattr filter",
        "uv.lock",
    )


def test_osv_scans_the_folder_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, osv_tool: None
) -> None:
    argv = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    folder = tmp_path / "app"
    folder.mkdir()
    vulnerabilities(folder)
    sent = json.loads(argv.read_text(encoding="utf-8"))
    assert sent[:3] == ["scan", "source", "-r"]
    assert "--no-resolve" in sent
    for flag in (
        "--offline",
        "--offline-vulnerabilities",
        "--download-offline-databases",
    ):
        assert flag not in sent
    assert sent[-1] == str(folder)


def test_osv_with_nothing_to_scan_is_no_findings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(osv.OSV_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_EXIT", "128")
    assert vulnerabilities(tmp_path) == []


def test_missing_osv_scanner_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(osv.OSV_ENV, str(tmp_path / "no-such-osv"))
    result = vulnerabilities(tmp_path)
    assert isinstance(result, ToolResult)
    assert not result.ok
    assert "not found" in result.error


def test_osv_failure_exit_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(osv.OSV_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_EXIT", "127")
    assert isinstance(vulnerabilities(tmp_path), ToolResult)


def test_lockfiles_are_copied_from_head_not_the_working_tree(tmp_path: Path) -> None:
    root = tmp_path / "w"
    repo = make_repo(
        root / "app",
        {"uv.lock": "committed\n", "src/package-lock.json": "{}\n", "a.py": "a = 1\n"},
    )
    (repo / "uv.lock").write_text("edited\n", encoding="utf-8")
    (repo / "Cargo.lock").write_text("untracked\n", encoding="utf-8")
    (found,) = discover(cfg(root), NOW).repos
    folder = tmp_path / "farm" / "app"
    assert stage_lockfiles(found, folder) == ["src/package-lock.json", "uv.lock"]
    assert (folder / "uv.lock").read_text(encoding="utf-8") == "committed\n"
    assert (folder / "src" / "package-lock.json").is_file()
    assert not (folder / "Cargo.lock").exists()
    assert not (folder / "a.py").exists()


@pytest.mark.slow
def test_real_scancode_reads_a_two_file_folder(tmp_path: Path) -> None:
    if shutil.which("uvx") is None:
        pytest.skip("uvx is not installed")
    folder = tmp_path / "smoke"
    folder.mkdir()
    (folder / "a.py").write_text(
        "# Copyright (c) 2015 Acme Widgets Inc.\n# Licensed under the MIT License\n",
        encoding="utf-8",
    )
    (folder / "b.py").write_text("b = 2\n", encoding="utf-8")
    found = copied_files(folder, replace(NO_CONFIG))
    if isinstance(found, ToolResult) and "libmagic" in found.error:
        pytest.skip("libmagic is not installed")
    assert found == CopiedScan([CopiedFile("a.py", ("Acme Widgets Inc.",), ("MIT",))])


@pytest.mark.slow
def test_real_scancode_reads_every_file_of_a_batch(tmp_path: Path) -> None:
    if shutil.which("uvx") is None:
        pytest.skip("uvx is not installed")
    folder = tmp_path / "batch"
    (folder / "pkg" / "deep" / "er").mkdir(parents=True)
    plain = "x = 1\n"
    canary = "# Copyright (c) 2015 {} Inc.\n# Licensed under the MIT License\n"
    files = {
        "a.py": plain,
        "b.py": canary.format("Second"),
        "c.py": plain,
        "pkg/deep/er/d.py": canary.format("Deep"),
    }
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")
    found = copied_files(folder, NO_CONFIG)
    if isinstance(found, ToolResult) and "libmagic" in found.error:
        pytest.skip("libmagic is not installed")
    assert found == CopiedScan(
        [
            CopiedFile("b.py", ("Second Inc.",), ("MIT",)),
            CopiedFile("pkg/deep/er/d.py", ("Deep Inc.",), ("MIT",)),
        ]
    )
    assert sorted(p.name for p in tmp_path.iterdir()) == ["batch"]


def test_second_run_on_unchanged_blobs_runs_no_scancode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scancode: None
) -> None:
    argv = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    folder = farm_folder(tmp_path)
    store = tmp_path / "cache.json"
    first = copied_files(folder, NO_CONFIG, ScanCache(store, supply.SCANCODE_VERSION))
    assert argv.is_file()
    argv.unlink()
    second = copied_files(folder, NO_CONFIG, ScanCache(store, supply.SCANCODE_VERSION))
    assert not argv.exists()
    assert second == first
    assert first == CopiedScan([CopiedFile("a.py", ("Acme Widgets Inc.",), ("MIT",))])
    if os.name == "posix":
        assert store.stat().st_mode & 0o777 == 0o644


def test_only_changed_files_are_scanned_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scancode: None
) -> None:
    real = supply.run_tool
    sent: list[list[str]] = []

    def spy(
        env: str,
        default: tuple[str, ...],
        args: Sequence[str],
        cwd: Path,
        timeout: float,
        **kwargs: object,
    ) -> ToolResult:
        sent.append(staged(args, cwd))
        return real(env, default, args, cwd, timeout)

    monkeypatch.setattr(supply, "run_tool", spy)
    folder = farm_folder(tmp_path)
    store = tmp_path / "cache.json"
    copied_files(folder, NO_CONFIG, ScanCache(store, supply.SCANCODE_VERSION))
    (folder / "b.py").write_text("b = 3\n", encoding="utf-8")
    copied_files(folder, NO_CONFIG, ScanCache(store, supply.SCANCODE_VERSION))
    assert sent == [["a.py", "b.py"], ["b.py"]]


def test_a_batch_of_three_files_gives_results_for_all_three(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "trio"
    (folder / "sub" / "deep").mkdir(parents=True)
    names = ("a.py", "b.py", "sub/deep/c.py")
    for name in names:
        (folder / name).write_text(f"x = '{name}'\n", encoding="utf-8")
    report = {
        "files": [
            {
                "path": f"trio/{name}",
                "type": "file",
                "holders": [{"holder": f"Holder {n}"}],
                "detected_license_expression_spdx": None,
                "scan_errors": [],
            }
            for n, name in enumerate(names)
        ]
    }
    seen_stage: list[list[str]] = []
    stages: list[Path] = []

    def fake_run(
        _env: str,
        _default: tuple[str, ...],
        args: Sequence[str],
        cwd: Path,
        _timeout: float,
        **_kwargs: object,
    ) -> ToolResult:
        seen_stage.append(staged(args, cwd))
        stages.append(cwd)
        return ToolResult(ok=True, stdout=json.dumps(report), error="")

    monkeypatch.setattr(supply, "run_tool", fake_run)
    found = copied_files(folder, NO_CONFIG)
    assert found == CopiedScan(
        [
            CopiedFile("a.py", ("Holder 0",), ()),
            CopiedFile("b.py", ("Holder 1",), ()),
            CopiedFile("sub/deep/c.py", ("Holder 2",), ()),
        ]
    )
    assert seen_stage == [sorted(names)]
    assert not stages[0].exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["trio"]


def test_cache_from_another_scancode_version_is_ignored(tmp_path: Path) -> None:
    store = tmp_path / "cache.json"
    old = ScanCache(store, "1.0.0")
    old.put("abc", Seen(("X",), ()))
    old.save()
    assert ScanCache(store, "1.0.0").entries.get("abc") == Seen(("X",), ())
    assert ScanCache(store, "2.0.0").entries.get("abc") is None


def test_a_failed_batch_keeps_the_batches_before_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "many"
    folder.mkdir()
    for name in ("a.py", "b.py", "c.py"):
        (folder / name).write_text(f"{name[0]} = 1\n", encoding="utf-8")
    monkeypatch.setattr(supply, "BATCH_SIZE", 2)
    report = {
        "files": [
            {
                "path": f"many/{name}",
                "type": "file",
                "holders": [{"holder": "Acme"}],
                "detected_license_expression_spdx": None,
            }
            for name in ("a.py", "b.py")
        ]
    }
    replies = iter(
        [
            ToolResult(ok=True, stdout=json.dumps(report), error=""),
            ToolResult(ok=False, stdout="", error="scancode: timeout after 900s"),
        ]
    )

    def fake_run(*_args: object, **_kwargs: object) -> ToolResult:
        return next(replies)

    monkeypatch.setattr(supply, "run_tool", fake_run)
    store = tmp_path / "cache.json"
    result = copied_files(folder, NO_CONFIG, ScanCache(store, supply.SCANCODE_VERSION))
    assert isinstance(result, ToolResult)
    kept = ScanCache(store, supply.SCANCODE_VERSION)
    assert kept.entries.get(blob_sha(folder / "a.py")) == Seen(("Acme",), ())
    assert kept.entries.get(blob_sha(folder / "b.py")) == Seen(("Acme",), ())
    assert kept.entries.get(blob_sha(folder / "c.py")) is None


def _entry(name: str, holder: str, errors: list[str]) -> dict[str, object]:
    """One ScanCode file entry under the folder ``many``."""
    return {
        "path": f"many/{name}",
        "type": "file",
        "holders": [{"holder": holder}],
        "detected_license_expression_spdx": None,
        "scan_errors": errors,
    }


def test_files_omitted_or_errored_are_not_cached_as_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "many"
    folder.mkdir()
    for name in ("a.py", "b.py", "c.py"):
        (folder / name).write_text(f"{name[0]} = 1\n", encoding="utf-8")
    timeout = "ERROR: for scanner: copyrights:\nERROR: Processing interrupted: timeout"
    report = {"files": [_entry("a.py", "Acme", []), _entry("b.py", "Other", [timeout])]}
    sent: list[list[str]] = []

    def fake_run(
        _env: str,
        _default: tuple[str, ...],
        args: Sequence[str],
        cwd: Path,
        _timeout: float,
        **_kwargs: object,
    ) -> ToolResult:
        sent.append(staged(args, cwd))
        return ToolResult(ok=True, stdout=json.dumps(report), error="")

    monkeypatch.setattr(supply, "run_tool", fake_run)
    store = tmp_path / "cache.json"
    first = copied_files(folder, NO_CONFIG, ScanCache(store, supply.SCANCODE_VERSION))
    assert first == CopiedScan([CopiedFile("a.py", ("Acme",), ())])
    kept = ScanCache(store, supply.SCANCODE_VERSION)
    assert kept.entries.get(blob_sha(folder / "a.py")) == Seen(("Acme",), ())
    assert kept.entries.get(blob_sha(folder / "b.py")) is None
    assert kept.entries.get(blob_sha(folder / "c.py")) is None
    copied_files(folder, NO_CONFIG, ScanCache(store, supply.SCANCODE_VERSION))
    assert sent == [["a.py", "b.py", "c.py"], ["b.py", "c.py"]]


def test_blob_sha_matches_git(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "r", {"a.py": "a = 1\n"})
    expected = git(repo, "rev-parse", "HEAD:a.py").strip()
    assert blob_sha(repo / "a.py") == expected


def test_osv_relative_lockfile_path_is_read_under_the_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = json.loads(OSV_REPORT.read_text(encoding="utf-8"))
    report["results"][0]["source"]["path"] = "./sub/../uv.lock"
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    monkeypatch.setenv(osv.OSV_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(path))
    found = vulnerabilities(tmp_path)
    assert isinstance(found, list)
    assert {a.source for a in found} == {"uv.lock"}


def test_osv_that_cannot_reach_osv_dev_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(osv.OSV_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_EXIT", "127")
    monkeypatch.setenv(
        "FAKE_TOOL_STDERR",
        'failed to query osv.dev: Post "https://api.osv.dev/v1/querybatch": '
        "dial tcp: lookup api.osv.dev: no such host",
    )
    result = vulnerabilities(tmp_path)
    assert isinstance(result, ToolResult)
    assert not result.ok
    assert osv.UNREACHABLE_NOTE in result.error


def test_osv_other_failure_does_not_blame_the_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(osv.OSV_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_EXIT", "127")
    monkeypatch.setenv("FAKE_TOOL_STDERR", "could not parse lockfile")
    result = vulnerabilities(tmp_path)
    assert isinstance(result, ToolResult)
    assert not result.ok
    assert "could not parse lockfile" in result.error
    assert osv.UNREACHABLE_NOTE not in result.error


def test_osv_unparseable_output_does_not_blame_the_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(osv.OSV_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_EXIT", "1")  # exit 1 with no report is not "findings"
    result = vulnerabilities(tmp_path)
    assert isinstance(result, ToolResult)
    assert osv.UNREACHABLE_NOTE not in result.error


def test_files_scancode_fails_on_every_run_are_counted_not_resent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "many"
    folder.mkdir()
    for name in ("a.py", "b.py"):
        (folder / name).write_text(f"{name[0]} = 1\n", encoding="utf-8")
    timeout = "ERROR: Processing interrupted: timeout"
    report = {"files": [_entry("a.py", "Acme", []), _entry("b.py", "Other", [timeout])]}
    sent: list[list[str]] = []

    def fake_run(
        _env: str,
        _default: tuple[str, ...],
        args: Sequence[str],
        cwd: Path,
        _timeout: float,
        **_kwargs: object,
    ) -> ToolResult:
        sent.append(staged(args, cwd))
        return ToolResult(ok=True, stdout=json.dumps(report), error="")

    monkeypatch.setattr(supply, "run_tool", fake_run)
    store = tmp_path / "cache.json"
    results = [
        copied_files(folder, NO_CONFIG, ScanCache(store, supply.SCANCODE_VERSION))
        for _ in range(MAX_SCAN_ERRORS + 1)
    ]
    assert sent == [["a.py", "b.py"], ["b.py"]]
    assert [r.unreadable for r in results if isinstance(r, CopiedScan)] == [0, 1, 1]


def test_tests_and_generated_files_are_not_sent_to_scancode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "many"
    for relative in ("src/a.py", "tests/test_a.py", "gen/out.py"):
        (folder / relative).parent.mkdir(parents=True, exist_ok=True)
        (folder / relative).write_text("x = 1\n", encoding="utf-8")
    sent: list[list[str]] = []

    def fake_run(
        _env: str,
        _default: tuple[str, ...],
        args: Sequence[str],
        cwd: Path,
        _timeout: float,
        **_kwargs: object,
    ) -> ToolResult:
        sent.append(staged(args, cwd))
        return ToolResult(ok=True, stdout=json.dumps({"files": []}), error="")

    monkeypatch.setattr(supply, "run_tool", fake_run)
    config = parse_config('[growth]\ntests = ["tests/**"]\ngenerated = ["gen/**"]\n')
    copied_files(folder, config)
    assert sent == [["src/a.py"]]


def test_a_spent_budget_hashes_and_stages_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = farm_folder(tmp_path)

    def never(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("hashed or scanned after the budget was spent")

    monkeypatch.setattr(supply, "blob_sha", never)
    monkeypatch.setattr(supply, "run_tool", never)
    with tool_deadline(time.monotonic() - 1):
        result = copied_files(folder, NO_CONFIG)
    assert isinstance(result, ToolResult)
    assert "no time left" in result.error
    assert sorted(p.name for p in tmp_path.iterdir()) == ["smoke"]


def lookup_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, setting: str
) -> tuple[Outcome, bool, list[str]]:
    """A portfolio run with a recording ``osv-scanner`` on PATH, and what it staged."""
    make_repo(tmp_path / "src" / "alpha", {"uv.lock": "version = 1\n"})
    config = tmp_path / "portfolio.toml"
    config.write_text(f'roots = ["{tmp_path / "src"}"]\n{setting}', encoding="utf-8")
    fake, mark = tmp_path / "bin" / "osv-scanner", tmp_path / "called"
    fake.parent.mkdir()
    script = f"""#!/bin/sh\n: >'{mark}'\necho '{{"results": []}}'\n"""
    fake.write_text(script, encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv(osv.OSV_ENV, raising=False)
    for tool in ("JSCPD", "GIT_SIZER", "SCANCODE", "ASTGREP"):
        monkeypatch.setenv(f"AGENT_PRACTICE_SPRAWL_{tool}", "no-such-tool-here")
    staged: list[str] = []

    def stage(repo: Repo, folder: Path) -> list[str] | ToolResult:
        staged.append(repo.name)
        return stage_lockfiles(repo, folder)

    monkeypatch.setattr(supply_steps, "stage_lockfiles", stage)
    outcome = run_portfolio(config=config, state=tmp_path / "state", day=NOW.date())
    return outcome, mark.exists(), staged


posix = pytest.mark.skipif(os.name != "posix", reason="needs fcntl and a shell fake")


@posix
@pytest.mark.parametrize(("setting", "runs"), [("", True), ("vulnerability_lookup = false\n", False)])  # fmt: skip
def test_the_lookup_setting_controls_osv_scanner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, setting: str, runs: bool
) -> None:
    _, called, staged = lookup_run(tmp_path, monkeypatch, setting)
    assert (called, staged) == (runs, ["alpha"] if runs else [])


@posix
def test_the_report_says_the_lookup_is_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outcome, _, _ = lookup_run(tmp_path, monkeypatch, "vulnerability_lookup = false\n")
    assert "- vulnerability lookup turned off in portfolio.toml" in outcome.markdown
    assert "osv-scanner" not in outcome.markdown
    assert outcome.snapshot["scanned"]["vulnerabilities"] is False
