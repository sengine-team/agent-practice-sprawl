"""TypeScript declaration drift against the merge-base, with fake and real ``tsc``."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import pytest
from agent_practice_sprawl.baseline import Baseline, Entry
from agent_practice_sprawl.checks.contract_sources import contract_drift_source
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.config import Contracts, parse_config
from agent_practice_sprawl.contracts.check import NO_BASE, Drift, contract_drift
from agent_practice_sprawl.contracts.ts_differences import compare_exports
from agent_practice_sprawl.contracts.ts_exports import file_exports
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.records import SourceResult

if TYPE_CHECKING:
    from collections.abc import Mapping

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
    found = contract_drift(repo, Contracts(ts_packages=("pkg",)), base)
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
    found = contract_drift(repo, Contracts(ts_packages=("pkg",)), base)
    assert found == Drift({}, ("contract-drift skipped for pkg: new since merge-base",))


def test_no_base_skips_typescript_and_carries(repo: Path) -> None:
    found = contract_drift(repo, Contracts(ts_packages=("pkg",)), None)
    assert found == Drift({}, (NO_BASE,), ("pkg::",))


@pytest.mark.parametrize("broken", ["FAKE_TSC_EXIT", "AGENT_PRACTICE_SPRAWL_TSC"])
def test_failing_or_missing_tsc_is_unavailable(
    repo: Path, monkeypatch: pytest.MonkeyPatch, broken: str
) -> None:
    base = commit(repo, package_files(BASE_DTS))
    monkeypatch.setenv(broken, "9")
    assert not isinstance(
        contract_drift(repo, Contracts(ts_packages=("pkg",)), base), Drift
    )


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


def built(exports: dict[str, object], options: dict[str, str]) -> dict[str, str]:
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


@pytest.mark.parametrize(
    "options",
    [
        {"outDir": "dist"},
        {"outDir": "dist", "rootDir": "."},
        {"outDir": "dist", "declarationDir": "types"},
        {},
    ],
)
def test_real_tsc_maps_dist_entries_to_sources(
    repo: Path, monkeypatch: pytest.MonkeyPatch, options: dict[str, str]
) -> None:
    real_tsc(monkeypatch)
    exports: dict[str, object] = {
        ".": "./dist/index.js",
        "./canvas": "./dist/canvas.js",
    }
    base = commit(repo, built(exports, options))
    gone = ("src/internal.ts", "stories/demo.ts", "src/canvas/index.ts")
    commit(repo, {f"pkg/{name}": "export {};\n" for name in gone})
    found = contract_drift(repo, Contracts(ts_packages=("pkg",)), base)
    assert isinstance(found, Drift)
    assert (found.counts, found.notes) == ({"pkg::draw: removed": 1}, ())
    assert not (repo / "pkg" / "types").exists()


INDEX = """\
export declare const a: 1;
export declare const shared: 1;
export default a;
"""
CANVAS = """\
export declare const draw: 1;
export declare const shared: 1;
export default draw;
"""
SERVER = """\
export declare const a: 1;
export declare const srv: 1;
"""


def shaped(manifest: Mapping[str, object]) -> dict[str, str]:
    """A package whose ``types`` folder plays both the sources and ``tsc``'s output."""
    return {
        "pkg/package.json": json.dumps({"name": "lib"} | dict(manifest)),
        "pkg/tsconfig.json": "{}",
        "pkg/types/index.d.ts": INDEX,
        "pkg/types/canvas.d.ts": CANVAS,
        "pkg/types/server.d.ts": SERVER,
    }


INDEX_JS, CANVAS_JS, SERVER_JS = (
    "./dist/index.js",
    "./dist/canvas.js",
    "./dist/server.js",
)
TWO: dict[str, object] = {".": INDEX_JS, "./canvas": CANVAS_JS}


class Shape(NamedTuple):
    """Manifests at the merge-base and HEAD; each offers ``canvas`` at the base."""

    base: Mapping[str, object]
    head: Mapping[str, object]
    lost: tuple[str, ...]
    noted: bool = False


def same(manifest: Mapping[str, object], *lost: str, noted: bool = False) -> Shape:
    return Shape(manifest, manifest, lost, noted)


def exp(value: object) -> dict[str, object]:
    return {"exports": value}


def moved(base: object, head: object, *lost: str, noted: bool = False) -> Shape:
    return Shape(exp(base), exp(head), lost, noted)


DTS = "./dist/canvas.d.ts"
UMD = "./dist/x.umd.cjs"
BOTH = {"import": CANVAS_JS, "require": CANVAS_JS}
BOTH_LOST = ("exports . (import)", "exports . (require)")
NO_CODE = {"./private/*": None, "./LICENSE": "./LICENSE", "./*.css": "./*.css"}
# fmt: off
SHAPES = {
    "string": same(exp(TWO), "exports ./canvas"),
    "nested": same(exp({".": {"node": {"import": CANVAS_JS}, "default": INDEX_JS}}), "exports . (node.import)"),
    "versioned": same(exp({".": {"types@>=5": DTS, "types": "./dist/index.d.ts"}}), "exports . (types@>=5)"),
    "array": same(exp({".": [{"node": CANVAS_JS, "browser": INDEX_JS}, INDEX_JS]}), "exports . (node)"),
    "null-and-non-code": same(exp(TWO | NO_CODE), "exports ./canvas"),
    "wildcard": same(exp(TWO | {"./*": "./dist/*.js"}), "exports ./canvas", noted=True),
    "reordered-subpaths": moved(TWO, {"./canvas": CANVAS_JS, ".": INDEX_JS}, "exports ./canvas"),
    "reordered-conditions": moved({".": {"node": CANVAS_JS, "default": INDEX_JS}}, {".": {"default": INDEX_JS, "node": CANVAS_JS}}, "exports . (node)"),
    "variants-added": moved({".": CANVAS_JS}, {".": BOTH}, *BOTH_LOST),
    "unmappable-variant-added": moved({".": CANVAS_JS}, {".": BOTH | {"require": UMD}}, *BOTH_LOST, noted=True),
    "variants-removed": moved({".": BOTH}, {".": CANVAS_JS}, "exports ."),
    "types-beside-javascript": same(exp({".": {"types": DTS, "require": UMD}}), "exports ."),
    "types-versions": same({"typesVersions": {">=5": {"canvas": [DTS]}}}, "typesVersions >=5 ./canvas"),
}
# fmt: on
def without(text: str, name: str) -> str:
    """``text`` with ``name`` still declared but no longer exported."""
    return text.replace(f"export declare const {name}:", f"declare const {name}:")


EXTRA_NAME = "export declare const extra: 1;\n"
CHANGES = {
    "unchanged": {},
    "removal": {"pkg/types/canvas.d.ts": without(CANVAS, "draw")},
    "addition": {"pkg/types/canvas.d.ts": CANVAS + EXTRA_NAME},
    # A second ``canvas`` source makes the entry ambiguous.
    "lost-mapping": {"pkg/types/canvas.ts": "export {};\n"},
}  # fmt: skip


@pytest.mark.parametrize("change", CHANGES)
@pytest.mark.parametrize("shape", SHAPES.values(), ids=SHAPES)
def test_manifest_shape(repo: Path, shape: Shape, change: str) -> None:
    base = commit(repo, shaped(shape.base))
    commit(repo, shaped(shape.head) | CHANGES[change])
    found = contract_drift(repo, Contracts(ts_packages=("pkg",)), base)
    assert isinstance(found, Drift)
    expected = {
        "removal": {"pkg::draw: removed"},
        "lost-mapping": {f"pkg::{label}: no longer maps to one source file" for label in shape.lost},
    }.get(change, set[str]())  # fmt: skip
    assert set(found.counts) == expected
    noted = shape.noted or change == "lost-mapping"
    assert (bool(found.notes), found.carry) == (noted, ("pkg::",) if noted else ())


LOST = "no longer maps to one source file"
ARRAY = {".": [{"browser": INDEX_JS, "node": SERVER_JS}, INDEX_JS]}
PLAIN = {".": INDEX_JS}
# fmt: off
EDITS = {
    "fallback-array": (ARRAY, ARRAY, "server", "srv", {"srv: removed"}),
    "one-condition-drops": (ARRAY, ARRAY, "server", "a", {"a: removed"}),
    "one-subpath-drops": (TWO, TWO, "canvas", "shared", {"shared: removed"}),
    "replaced-partly": (PLAIN, {".": {"import": INDEX_JS, "require": UMD}}, "index", "a", {"a: removed"}),
    "replaced-wholly": (PLAIN, {".": {"node": "./dist/x.js"}}, "index", "a", {f"exports . (node): {LOST}"}),
    "narrower-variant": (PLAIN, {".": {"default": INDEX_JS, "node": SERVER_JS}}, "index", "", {"shared: removed", "default: removed"}),
}
# fmt: on


@pytest.mark.parametrize("edit", EDITS.values(), ids=EDITS)
def test_manifest_edit(
    repo: Path,
    edit: tuple[dict[str, object], dict[str, object], str, str, set[str]],
) -> None:
    before, after, source, dropped, expected = edit
    base = commit(repo, shaped(exp(before)))
    files = shaped(exp(after))
    path = f"pkg/types/{source}.d.ts"
    commit(repo, files | ({path: without(files[path], dropped)} if dropped else {}))
    found = contract_drift(repo, Contracts(ts_packages=("pkg",)), base)
    assert isinstance(found, Drift)
    assert set(found.counts) == {f"pkg::{finding}" for finding in expected}


def test_restored_export_drops_its_stored_removal(repo: Path) -> None:
    commit(repo, shaped(exp(TWO | {"./*": "./dist/*.js"})))
    config = parse_config('[contracts]\nts_packages = ["pkg"]\n')
    stored = {"pkg::a: removed": Entry(1), "pkg::zz: removed": Entry(1)}
    shared = SharedInputs([], [], baseline=Baseline({"contract-drift": stored}))
    found = contract_drift_source(repo, config, shared)
    assert isinstance(found, SourceResult)
    assert set(found.counts["contract-drift"]) == {"pkg::zz: removed"}


def test_drift_ignores_inherited_git_dir(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = commit(repo, package_files(BASE_DTS))
    monkeypatch.setenv("GIT_DIR", str(repo / "other.git"))
    assert isinstance(
        contract_drift(repo, Contracts(ts_packages=("pkg",)), base), Drift
    )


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
    result = contract_drift(repo, Contracts(ts_packages=("pkg",)), base)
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
