"""TypeScript declaration drift against the merge-base, with fake and real ``tsc``."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from agent_practice_sprawl.contracts.check import NO_BASE, Drift, contract_drift
from agent_practice_sprawl.contracts.tsdecl import compare_exports, file_exports
from agent_practice_sprawl.tools import ToolResult

FAKE_TSC = f"{sys.executable} {Path(__file__).parent / 'fake_tsc.py'}"
MANIFEST = json.dumps({"name": "lib", "types": "dist/index.d.ts"})
BASE_DTS = """\
/** Adds. */
export declare function add(a: number, b: number): number;
export declare function gone(): void;
export interface Options {
    verbose?: boolean;
}
export declare function make(opts?: Options): void;
export * from "./extra";
"""
EXTRA_DTS = "export declare const size: number;\n"


def git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)  # fmt: skip
    return done.stdout.strip()


def commit(root: Path, files: dict[str, str]) -> str:
    for rel, text in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", "c")
    return git(root, "rev-parse", "HEAD")


def package_files(index: str) -> dict[str, str]:
    return {
        "pkg/package.json": MANIFEST,
        "pkg/tsconfig.json": "{}",
        "pkg/types/index.d.ts": index,
        "pkg/types/extra.d.ts": EXTRA_DTS,
    }


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "master")
    git(root, "config", "user.email", "t@t")
    git(root, "config", "user.name", "t")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_TSC", FAKE_TSC)
    return root


def drift_after(repo: Path, index: str) -> Drift:
    base = commit(repo, package_files(BASE_DTS))
    commit(repo, package_files(index))
    found = contract_drift(repo, ("pkg",), (), base)
    assert isinstance(found, Drift)
    assert not (repo / ".git" / "worktrees").exists() or not any((repo / ".git" / "worktrees").iterdir())  # fmt: skip
    return found


def test_removed_changed_and_now_required_fire(repo: Path) -> None:
    index = (
        "export declare function add(a: number, b: string): number;\n"
        "export interface Options {\n    verbose: boolean;\n}\n"
        "export declare function make(opts?: Options): void;\n"
        "export declare function added(): void;\n"
    )
    found = drift_after(repo, index)
    assert found.counts == {
        "pkg::add: changed: function add(a: number, b: number): number; -> function add(a: number, b: string): number;": 1,
        "pkg::gone: removed": 1,
        "pkg::Options: now required": 1,
        "pkg::size: removed": 1,
    }


def test_whitespace_comments_and_additions_are_quiet(repo: Path) -> None:
    index = "// moved\n" + BASE_DTS.replace("(a: number, b: number)", "(a: number,  b: number)") + "export type Extra = string;\n"  # fmt: skip
    assert drift_after(repo, index).counts == {}


def test_package_new_since_base_is_a_note(repo: Path) -> None:
    base = commit(repo, {"README": "x"})
    commit(repo, package_files(BASE_DTS))
    found = contract_drift(repo, ("pkg",), (), base)
    assert found == Drift({}, ("contract-drift skipped for pkg: new since merge-base",))


def test_no_base_skips_typescript_and_carries(repo: Path) -> None:
    found = contract_drift(repo, ("pkg",), (), None)
    assert found == Drift({}, (NO_BASE,), ("pkg::",))


def test_failing_tsc_is_unavailable(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = commit(repo, package_files(BASE_DTS))
    monkeypatch.setenv("FAKE_TSC_EXIT", "9")
    assert not isinstance(contract_drift(repo, ("pkg",), (), base), Drift)  # fmt: skip


def test_missing_tsc_is_unavailable(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = commit(repo, package_files(BASE_DTS))
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_TSC", str(repo / "no-such-tsc"))
    assert not isinstance(contract_drift(repo, ("pkg",), (), base), Drift)  # fmt: skip


def test_local_export_list_and_default(tmp_path: Path) -> None:
    dts = tmp_path / "index.d.ts"
    dts.write_text(
        "declare function f(x: string): void;\ndeclare const k = 1;\n"
        "export { f, k as K };\nexport default f;\n",
        encoding="utf-8",
    )
    assert file_exports(dts) == {
        "f": "function f(x: string): void;",
        "K": "const k = 1;",
        "default": "function f(x: string): void;",
    }
    assert compare_exports("p", {"f": "x" * 200}, {"f": "y"})["p::f: changed: " + "x" * 151] == 1  # fmt: skip


def test_real_tsc_reports_a_removed_export(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    real_tsc(monkeypatch)
    config = json.dumps({"compilerOptions": {"rootDir": "src", "skipLibCheck": True}, "include": ["src"]})  # fmt: skip
    files = {"pkg/package.json": MANIFEST, "pkg/tsconfig.json": config}
    base = commit(repo, files | {"pkg/src/index.ts": "export function a(): void {}\nexport function b(): void {}\n"})  # fmt: skip
    commit(repo, {"pkg/src/index.ts": "export function a(): void {}\n"})
    found = contract_drift(repo, ("pkg",), (), base)
    assert isinstance(found, Drift)
    assert found.counts == {"pkg::b: removed": 1}


def real_tsc(monkeypatch: pytest.MonkeyPatch) -> None:
    if shutil.which("mise"):
        tools = ["node", "npm:typescript"]
        tool_path = subprocess.run(
            ["mise", "exec", *tools, "--", "mise", "bin-paths", *tools],
            cwd=Path(__file__).resolve().parents[2],
            check=True,
            stdout=subprocess.PIPE,
            text=True,
        )
        bins = os.pathsep.join(tool_path.stdout.splitlines())
        monkeypatch.setenv("PATH", bins, prepend=os.pathsep)
    assert shutil.which("tsc"), "Install TypeScript, or mise to provide it."
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_TSC", "tsc")


def dist_package(exports: dict[str, object], options: dict[str, str]) -> dict[str, str]:
    """A built package whose tsconfig also includes stories, so ``src`` is nested."""
    config = {"compilerOptions": {"skipLibCheck": True} | options, "include": ["src", "stories"]}  # fmt: skip
    return {
        "pkg/package.json": json.dumps({"name": "lib", "exports": exports}),
        "pkg/tsconfig.json": "// jsonc\n" + json.dumps(config),
        "pkg/src/index.ts": "export function a(): void {}\n",
        "pkg/src/canvas/index.ts": "export function draw(): void {}\n",
        "pkg/src/internal.ts": "export function hidden(): void {}\n",
        "pkg/stories/demo.ts": "export const Demo = 1;\n",
    }


def entry(name: str) -> dict[str, str]:
    return {"import": f"./dist/{name}.js", "types": f"./dist/{name}.d.ts"}


INTERNAL_GONE = {
    "pkg/src/internal.ts": "export {};\n",
    "pkg/stories/demo.ts": "export {};\n",
}


@pytest.mark.parametrize(
    "options",
    [{"outDir": "dist"}, {"outDir": "dist", "rootDir": "."}, {}],
)
def test_dist_entries_map_to_source_declarations(
    repo: Path, monkeypatch: pytest.MonkeyPatch, options: dict[str, str]
) -> None:
    real_tsc(monkeypatch)
    exports: dict[str, object] = {
        ".": entry("index"),
        "./canvas": entry("canvas"),
        "./theme.css": "./theme.css",
    }
    base = commit(repo, dist_package(exports, options))
    commit(repo, INTERNAL_GONE | {"pkg/src/canvas/index.ts": "export {};\n"})
    found = contract_drift(repo, ("pkg",), (), base)
    assert isinstance(found, Drift)
    assert (found.counts, found.notes) == ({"pkg::draw: removed": 1}, ())


@pytest.mark.parametrize(
    ("exports", "extra"),
    [
        ({".": entry("index"), "./cli": entry("cli")}, {}),
        ({".": entry("index")}, {"pkg/src/index.tsx": "export const b = 1;\n"}),
        ({"./*": "./dist/*.js"}, {}),
    ],
    ids=["no-source", "two-sources", "pattern"],
)
def test_unmapped_entry_is_noted_and_keeps_stored_entries(
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    exports: dict[str, object],
    extra: dict[str, str],
) -> None:
    real_tsc(monkeypatch)
    base = commit(repo, dist_package(exports, {"outDir": "dist"}) | extra)
    commit(repo, INTERNAL_GONE)
    found = contract_drift(repo, ("pkg",), (), base)
    assert isinstance(found, Drift)
    assert (found.counts, found.carry) == ({}, ("pkg::",))
    assert "covered for pkg: cannot map exports " in found.notes[0]


def test_drift_ignores_inherited_git_dir(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = commit(repo, package_files(BASE_DTS))
    monkeypatch.setenv("GIT_DIR", str(repo / "other.git"))
    assert isinstance(contract_drift(repo, ("pkg",), (), base), Drift)


def test_manifest_lookup_failure_is_not_a_new_package(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = commit(repo, package_files(BASE_DTS))
    run = subprocess.run

    def interrupted(args, **kwargs):
        if "ls-tree" in args or "cat-file" in args:
            raise subprocess.TimeoutExpired(args, 10)
        return run(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", interrupted)
    result = contract_drift(repo, ("pkg",), (), base)
    assert isinstance(result, ToolResult)
    assert "manifest" in result.error
    assert git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1


def test_comments_inside_an_export_list_do_not_hide_names(tmp_path: Path) -> None:
    dts = tmp_path / "index.d.ts"
    dts.write_text(
        "export { A, // first\nB, /* second */ C, } from 'icons';\n"
        'export type Url = "http://x//y"; // trailing\n',
        encoding="utf-8",
    )
    assert file_exports(dts) == {
        "A": "A from icons",
        "B": "B from icons",
        "C": "C from icons",
        "Url": 'type Url = "http://x//y";',
    }


def drift_between(
    repo: Path, files: dict[str, str], change: dict[str, str], gone: str = ""
) -> Drift:
    base = commit(repo, files)
    if gone:
        (repo / gone).unlink()
    commit(repo, change)
    found = contract_drift(repo, ("pkg",), (), base)
    assert isinstance(found, Drift)
    return found


def built(exports: dict[str, object]) -> dict[str, str]:
    files = dist_package(exports, {"outDir": "dist", "rootDir": "."})
    return files | {"pkg/src/server.ts": "export function srv(): void {}\n"}


@pytest.mark.parametrize(
    "root_export",
    [
        {"browser": "./dist/index.js", "node": "./dist/node/entry.js"},
        {
            "browser": {"types": "./dist/index.d.ts"},
            "node": {"types": "./dist/node/entry.d.ts"},
        },
    ],
    ids=["javascript", "types"],
)
def test_each_condition_that_does_not_map_is_noted(
    repo: Path, monkeypatch: pytest.MonkeyPatch, root_export: dict[str, object]
) -> None:
    real_tsc(monkeypatch)
    change = {"pkg/src/index.ts": "export {};\n", "pkg/src/server.ts": "export {};\n"}
    found = drift_between(repo, built({".": root_export}), change)
    assert found.counts == {"pkg::a: removed": 1}
    assert found.carry == ("pkg::",)
    assert "partly covered for pkg: cannot map exports . (node" in found.notes[0]


def test_types_condition_answers_for_its_javascript(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_tsc(monkeypatch)
    root_export = {"types": "./dist/index.d.ts", "require": "./dist/index.umd.cjs"}
    found = drift_between(repo, built({".": root_export}), INTERNAL_GONE)
    assert (found.counts, found.notes, found.carry) == ({}, (), ())


LOST = "no longer maps to one source file"


@pytest.mark.parametrize(
    ("change", "gone", "label"),
    [
        ({}, "pkg/src/canvas/index.ts", "exports ./canvas"),
        ({"pkg/src/index.tsx": "export const b = 1;\n"}, "", "exports ."),
    ],
    ids=["source-deleted", "second-source"],
)
def test_entry_that_stops_mapping_is_a_finding(
    *,
    repo: Path,
    monkeypatch: pytest.MonkeyPatch,
    change: dict[str, str],
    gone: str,
    label: str,
) -> None:
    real_tsc(monkeypatch)
    exports: dict[str, object] = {".": entry("index"), "./canvas": entry("canvas")}
    found = drift_between(repo, built(exports), change, gone)
    assert found.counts == {f"pkg::{label}: {LOST}": 1}


def test_entry_restructured_into_an_unmappable_one_is_a_finding(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_tsc(monkeypatch)
    after = built({".": {"node": "./dist/node/entry.js"}})
    found = drift_between(repo, built({".": entry("index")}), after)
    assert found.counts == {f"pkg::exports . (node): {LOST}": 1}


def test_new_wildcard_does_not_hide_a_removal(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_tsc(monkeypatch)
    after = built({".": entry("index"), "./*": "./dist/*.js"})
    after["pkg/src/index.ts"] = "export {};\n"
    found = drift_between(repo, built({".": entry("index")}), after)
    assert found.counts == {"pkg::a: removed": 1}
    assert "exports ./* -> dist/*.js" in found.notes[0]


def test_non_code_targets_need_no_note(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_tsc(monkeypatch)
    exports: dict[str, object] = {
        ".": entry("index"),
        "./LICENSE": "./LICENSE",
        "./package.json": "./package.json",
        "./*.css": "./theme/*.css",
    }
    after = built(exports) | {"pkg/src/index.ts": "export {};\n"}
    found = drift_between(repo, built(exports), after)
    assert (found.counts, found.notes) == ({"pkg::a: removed": 1}, ())


def test_declaration_dir_does_not_write_into_the_checkout(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_tsc(monkeypatch)
    options = {"outDir": "dist", "declarationDir": "types"}
    files = dist_package({".": entry("index")}, options)
    change = {"pkg/src/index.ts": "export {};\n"}
    found = drift_between(repo, files, change)
    assert found.counts == {"pkg::a: removed": 1}
    assert not (repo / "pkg" / "types").exists()
