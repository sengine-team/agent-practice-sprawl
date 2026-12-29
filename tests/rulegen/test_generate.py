"""Generated native rule files, their staleness, and the native tools' findings."""

from __future__ import annotations

import json
import shlex
import sys
from datetime import date
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.edgecheck.findings import boundary_findings
from agent_practice_sprawl.edgecheck.rust import parse_dot
from agent_practice_sprawl.rulegen.charter import HEADER
from agent_practice_sprawl.rulegen.generate import render_rules, stale_rules
from agent_practice_sprawl.rulegen.native import native_findings
from agent_practice_sprawl.rulegen.pypackages import dotted
from agent_practice_sprawl.rulegen.python import only_unmatched

if TYPE_CHECKING:
    from pathlib import Path

    from agent_practice_sprawl.config import Config

PY = ("app/__init__", "app/cli", "store/__init__", "store/db", "util/__init__")
TS = ("app/main", "util/index", "util/inner")
FILES = tuple(f"pkg/{p}.py" for p in PY) + tuple(f"web/{p}.ts" for p in TS)
EXPIRES = date(2099, 1, 1).isoformat()


def _toml(app_extra: str = "", util_extra: str = "") -> str:
    modules = (
        ("app", '"pkg/app/**", "web/app/**"', 'may_import = ["util"]\n' + app_extra),
        ("store", '"pkg/store/**", "crates/store/**"', ""),
        ("util", '"pkg/util/**", "web/util/**", "crates/util/**"', util_extra),
    )
    return "[growth]\n" + "".join(
        f'[[module]]\nname = "{name}"\npaths = [{paths}]\nbudget_lines = 9\n'
        f'reason = "r"\nowns = "The {name} job."\n{extra}'
        for name, paths, extra in modules
    )


def _cfg(app_extra: str = "", util_extra: str = "") -> Config:
    return parse_config(_toml(app_extra, util_extra))


def _repo(root: Path, toml: str) -> None:
    (root / "agent-practice-sprawl.toml").write_text(toml, encoding="utf-8")
    for path in FILES:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text("x = 1\n", encoding="utf-8")


def _git(root: Path) -> None:
    import subprocess

    subprocess.run(["git", "init", "-q", str(root)], check=True)


def test_render_is_byte_stable() -> None:
    first = render_rules(_cfg(), FILES)
    assert first == render_rules(_cfg(), FILES)
    assert sorted(first) == ["dependency-cruiser.cjs", "importlinter.ini"]
    assert first["importlinter.ini"].startswith(HEADER + "\n")
    assert first["dependency-cruiser.cjs"].startswith("//" + HEADER[1:] + "\n")


def test_module_without_new_keys_gives_no_rule_file() -> None:
    plain = parse_config(_toml().replace('may_import = ["util"]\n', ""))
    assert render_rules(plain, FILES) == {}


def test_importlinter_forbidden_contract_per_module() -> None:
    text = render_rules(_cfg(), FILES)["importlinter.ini"]
    assert "root_packages =\n    app\n    store\n    util\n" in text
    assert "[importlinter:contract:app]\n" in text
    assert (
        "forbidden\nallow_indirect_imports = true\nsource_modules =\n    app\n" in text
    )
    assert "forbidden_modules =\n    store\n" in text
    assert "contract:store" not in text
    assert "contract:util" not in text


def test_exceptions_become_ignore_imports_with_unmatched_alerting_error() -> None:
    reason = "reason = 'the legacy loader still needs it'"
    extra = (
        f"exceptions = [{{ import = 'store.db', {reason}, expires = '{EXPIRES}' }},"
        f" {{ import = 'store', {reason}, expires = '{EXPIRES}',"
        " from = 'pkg/app/cli.py' }]\n"
    )
    text = render_rules(_cfg(extra), FILES)["importlinter.ini"]
    assert "ignore_imports =\n    app.** -> store.db\n    app.cli -> store\n" in text
    assert "unmatched_ignore_imports_alerting = error\n" in text


SPLIT = {
    "pkg/__init__.py": "",
    "pkg/low.py": "",
    "pkg/high.py": "import pkg.low\n",
    "pkg/sub/__init__.py": "",
    "pkg/sub/deep.py": "",
    "user/__init__.py": "",
    "user/go.py": "import pkg.sub.deep\n",
}


def _split_findings(
    root: Path, monkeypatch: pytest.MonkeyPatch, changed: dict[str, str]
) -> set[str]:
    """What the real import-linter says of a package three modules share."""
    charters = {
        "marker": ("pkg/__init__.py", "[]"),
        "low": ("pkg/low.py", "[]"),
        "high": ("pkg/high.py", '["low"]'),
        "sub": ("pkg/sub/**", "[]"),
        "user": ("user/**", '["sub"]'),
    }
    cfg = parse_config(
        "[growth]\n"
        + "".join(
            f'[[module]]\nname = "{name}"\npaths = ["{path}"]\nbudget_lines = 9\n'
            f'reason = "r"\nowns = "One job."\nmay_import = {may}\n'
            for name, (path, may) in charters.items()
        )
    )
    for path, text in {**SPLIT, **changed}.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    for path, text in render_rules(cfg, tuple(SPLIT)).items():
        rules = root / ".agent-practice-sprawl/rules" / path
        rules.parent.mkdir(parents=True, exist_ok=True)
        rules.write_text(text, encoding="utf-8")
    lint = f"{sys.executable} -c 'from importlinter.cli import lint_imports_command as c; c()'"
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_LINT_IMPORTS", f"env PYTHONPATH={root} {lint}"
    )
    found = native_findings(root, cfg, tuple(SPLIT))
    assert {f.kind for f in found} <= {"boundary"}, found
    return {f.identity.removeprefix("lint-imports: ").split(" (")[0] for f in found}


def test_a_rule_on_a_package_marker_does_not_cover_other_modules_below_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _split_findings(tmp_path, monkeypatch, {}) == set()


@pytest.mark.parametrize(
    ("path", "text", "broken"),
    [
        ("pkg/low.py", "import pkg.high\n", "pkg.low -> pkg.high"),
        ("pkg/__init__.py", "import pkg.low\n", "pkg -> pkg.low"),
        ("user/go.py", "import pkg.low\n", "user.go -> pkg.low"),
        ("user/go.py", "import pkg\n", "user.go -> pkg"),
        ("pkg/high.py", "import pkg.sub.deep\n", "pkg.high -> pkg.sub.deep"),
        ("pkg/sub/deep.py", "import user.go\n", "pkg.sub.deep -> user.go"),
    ],
)
def test_a_real_break_in_a_shared_package_is_still_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, text: str, broken: str
) -> None:
    assert _split_findings(tmp_path, monkeypatch, {path: text}) == {broken}


def test_an_exception_of_a_split_package_names_each_file_itself() -> None:
    until = f"expires = '{EXPIRES}'"
    cfg = parse_config(
        "[growth]\n"
        "[[module]]\nname = 'marker'\npaths = ['pkg/__init__.py', 'pkg/util.py']\n"
        "budget_lines = 9\nreason = 'r'\nmay_import = []\n"
        f"exceptions = [{{ import = 'pkg.low', reason = 'the loader still needs it', {until} }}]\n"
        "[[module]]\nname = 'low'\npaths = ['pkg/low.py']\nbudget_lines = 9\nreason = 'r'\n"
    )
    files = ("pkg/__init__.py", "pkg/util.py", "pkg/low.py")
    text = render_rules(cfg, files)["importlinter.ini"]
    lines = "    pkg -> pkg.low\n    pkg.util -> pkg.low\n"
    assert f"ignore_imports =\n{lines}" in text


def test_broken_contract_guidance_quotes_owns() -> None:
    """import-linter 2.17 has no ``broken_contract_guidance``; the name carries it."""
    text = render_rules(_cfg(), FILES)["importlinter.ini"]
    assert "broken_contract_guidance" not in text
    assert 'name = app (owns "The app job.") may import only util;' in text
    assert "or ask the accountable overseer to change the charter" in text
    odd = parse_config(_toml().replace("The app job.", "The app job, 100%\\nsure."))
    assert "100%% sure." in render_rules(odd, FILES)["importlinter.ini"]


def test_depcruise_rule_uses_pathnot_for_public() -> None:
    cjs = render_rules(_cfg(util_extra='public = ["web/util/index.ts"]\n'), FILES)[
        "dependency-cruiser.cjs"
    ]
    assert '"name": "app"' in cjs
    assert '"pathNot": "^(?:web/util/index\\\\.ts)$"' in cjs
    assert "module.exports = " in cjs


def test_deny_bans_from_may_import() -> None:
    crates = {
        "crates/app/Cargo.toml": "app-core",
        "crates/store/Cargo.toml": "store",
        "crates/util/Cargo.toml": "util",
    }
    cfg = parse_config(_toml().replace('"web/app/**"', '"web/app/**", "crates/app/**"'))
    rendered = render_rules(cfg, FILES, crates)
    deny = rendered["deny/app-core.toml"]
    assert deny.startswith(HEADER + "\n")
    assert '[bans]\ndeny = [\n    { crate = "store", reason = ' in deny
    assert '"util"' not in deny
    assert "deny/store.toml" not in rendered


def test_hand_edit_is_rules_stale(tmp_path: Path) -> None:
    _repo(tmp_path, _toml())
    _git(tmp_path)
    assert main(["rules", "generate", "--root", str(tmp_path)]) == 0
    assert stale_rules(tmp_path, _cfg()) == []
    ini = tmp_path / ".agent-practice-sprawl/rules/importlinter.ini"
    ini.write_text(ini.read_text(encoding="utf-8") + "# widened\n", encoding="utf-8")
    [found] = stale_rules(tmp_path, _cfg())
    assert (found.kind, found.identity) == (
        "rules-stale",
        ".agent-practice-sprawl/rules/importlinter.ini",
    )
    assert main(["rules", "generate", "--root", str(tmp_path)]) == 0
    assert stale_rules(tmp_path, _cfg()) == []


def test_diff_prints_unified_diff_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo(tmp_path, _toml())
    _git(tmp_path)
    assert main(["rules", "generate", "--diff", "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "+++ .agent-practice-sprawl/rules/importlinter.ini" in out
    assert "+[importlinter:contract:app]" in out
    assert not (tmp_path / ".agent-practice-sprawl").exists()


def test_diff_against_proposed_charters_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _repo(tmp_path, _toml())
    _git(tmp_path)
    assert main(["rules", "generate", "--root", str(tmp_path)]) == 0
    capsys.readouterr()
    proposed = tmp_path / "proposed.toml"
    proposed.write_text(_toml().replace('["util"]', "[]"), "utf-8")
    args = ["rules", "generate", "--diff", "--charters", str(proposed)]
    assert main([*args, "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "+    util\n" in out
    assert "may import no other module" in out
    on_disk = (tmp_path / ".agent-practice-sprawl/rules/importlinter.ini").read_text(
        "utf-8"
    )
    assert "may import only util;" in on_disk


def _fake(tmp_path: Path, name: str, script: str) -> str:
    tool = tmp_path / name
    tool.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8", newline="\n")
    tool.chmod(0o755)
    return str(tool)


def test_rust_cycle_is_boundary_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for path in ("Cargo.toml", "src/lib.rs", "src/a.rs"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("\n", encoding="utf-8")
    lib = {"kind": ["lib"], "name": "core", "src_path": f"{tmp_path}/src/lib.rs"}
    package = {
        "name": "core",
        "manifest_path": f"{tmp_path}/Cargo.toml",
        "targets": [lib],
    }
    (tmp_path / "meta.json").write_text(json.dumps({"packages": [package]}), "utf-8")
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_CARGO",
        _fake(
            tmp_path, "cargo", f"cat {shlex.quote((tmp_path / 'meta.json').as_posix())}"
        ),
    )
    modules = 'case "$*" in *--acyclic*) echo "Error: circular dependency between \\`core::a\\` and \\`core::b\\`." >&2; exit 1;; esac'
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_CARGO_MODULES", _fake(tmp_path, "modules", modules)
    )
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_CARGO_DENY", _fake(tmp_path, "deny", "exit 0")
    )
    cfg = parse_config(
        '[growth]\n[sections.redesign-due]\nseverity = "warn"\n'
        '[[module]]\nname = "core"\npaths = ["src/**", "Cargo.toml"]\n'
        'budget_lines = 9\nreason = "r"\nowns = "The core job."\nmay_import = []\n'
    )
    found = native_findings(tmp_path, cfg, ["Cargo.toml", "src/lib.rs", "src/a.rs"])
    [cycle] = [f for f in found if f.kind == "boundary"]
    assert cycle.severity == "fail"
    assert "circular dependency between `core::a` and `core::b`" in cycle.identity
    assert "cargo modules dependencies --acyclic" in cycle.identity
    assert 'core (owns "The core job.")' in cycle.detail


def test_native_tool_missing_is_tool_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repo(tmp_path, _toml())
    for path, text in render_rules(_cfg(), FILES).items():
        (tmp_path / ".agent-practice-sprawl/rules" / path).parent.mkdir(
            parents=True, exist_ok=True
        )
        (tmp_path / ".agent-practice-sprawl/rules" / path).write_text(
            text, encoding="utf-8"
        )
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_LINT_IMPORTS", "/nonexistent/lint-imports"
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_DEPCRUISE", "/nonexistent/depcruise")
    found = native_findings(tmp_path, _cfg(), FILES)
    assert {(f.kind, f.identity, f.severity) for f in found} == {
        ("tool-unavailable", "python", "warn"),
        ("tool-unavailable", "ts", "warn"),
    }


REAL_DOT = """digraph {
    "a" -> "a::x" [label="owns", color="#000000", style="solid"] [constraint=true]; // "owns" edge
    "a::x" -> "a::y::G" [label="uses", color="#7f7f7f", style="dashed"] [constraint=false]; // "uses" edge
    "a::y" -> "a::x::F" [label="uses", color="#7f7f7f", style="dashed"] [constraint=false]; // "uses" edge
}
"""
"""Recorded from ``cargo modules dependencies --no-externs --no-sysroot`` 0.28.0."""


def test_real_cargo_modules_dot_lines_parse() -> None:
    assert parse_dot(REAL_DOT) == [("a::x", "a::y::G"), ("a::y", "a::x::F")]


def test_native_findings_quote_owns_and_leave_unmatched_to_the_edge_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lines recorded from import-linter 2.17 and dependency-cruiser 18.9."""
    _repo(tmp_path, _toml())
    (tmp_path / ".agent-practice-sprawl/rules").mkdir(parents=True)
    for name in ("importlinter.ini", "dependency-cruiser.cjs"):
        (tmp_path / ".agent-practice-sprawl/rules" / name).write_text(
            "x\n", encoding="utf-8"
        )
    out = "No matches for ignored import app.** -> store.gone.\n-   app.cli -> store.db (l.1)"
    lint = _fake(tmp_path, "lint", f"printf '%s\\n' '{out}'; exit 1")
    ts = "error app: web/app/main.ts → web/store/s.ts"
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LINT_IMPORTS", lint)
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_DEPCRUISE", _fake(tmp_path, "dc", f"echo '{ts}'; exit 1")
    )
    found = native_findings(tmp_path, _cfg(), FILES)
    assert [(f.kind, f.identity) for f in found] == [
        ("boundary", "lint-imports: app.cli -> store.db (l.1)"),
        ("boundary", f"depcruise: {ts}"),
    ]
    assert all('app (owns "The app job.")' in f.detail for f in found)
    assert all(
        f.detail.endswith("ask the accountable overseer to change the charter")
        for f in found
    )


def test_unsafe_or_shared_crate_names_get_a_finding_not_a_file(tmp_path: Path) -> None:
    names = {
        "crates/app/Cargo.toml": "../../../.cargo/config",
        "crates/store/Cargo.toml": 'evil"]\n[x',
        "crates/util/Cargo.toml": "dup",
        "crates/util/b/Cargo.toml": "dup",
    }
    for path, name in names.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        text = f"[package]\nname = {json.dumps(name)}\n"
        (tmp_path / path).write_text(text, encoding="utf-8")
    fail = '[sections.rules-stale]\nseverity = "fail"\n'
    cfg = parse_config(
        _toml().replace('"web/app/', '"crates/app/**", "web/app/') + fail
    )
    assert not [k for k in render_rules(cfg, FILES, names) if "deny/" in k]
    assert dotted("pkg/a-b/c.py", {"pkg/a-b/__init__.py"}) is None
    found = stale_rules(tmp_path, cfg, [*FILES, *names])
    assert {f.severity for f in found} == {"fail"}
    assert sorted(f.identity for f in found if f.kind == "rules-stale") == [
        ".agent-practice-sprawl/rules/dependency-cruiser.cjs",
        ".agent-practice-sprawl/rules/importlinter.ini",
        *sorted(names),
    ]


def test_generate_refuses_to_write_outside_the_rules_folder(tmp_path: Path) -> None:
    _repo(tmp_path, _toml())
    _git(tmp_path)
    (tmp_path / ".agent-practice-sprawl/rules").mkdir(parents=True)
    outside = tmp_path / "outside.txt"
    outside.write_text("keep\n", encoding="utf-8")
    (tmp_path / ".agent-practice-sprawl/rules/importlinter.ini").symlink_to(outside)
    assert main(["rules", "generate", "--root", str(tmp_path)]) == 2
    assert outside.read_text(encoding="utf-8") == "keep\n"


def test_dotted_exception_in_mixed_rust_module_is_judged_unmatched() -> None:
    """Ruling 7: a dotted target is Python only; here as agent_practice_sprawl.edgecheck has no room."""
    reason = "reason = 'the legacy loader still needs it'"
    cfg = _cfg(
        f"exceptions = [{{ import = 'store.db', {reason}, expires = '{EXPIRES}' }}]\n"
    )
    found = boundary_findings(
        cfg,
        [],
        date(2026, 11, 25),
        scanned={"python", "ts"},
        present={"app": {"python", "rust"}},
    )
    assert [(f.kind, f.identity) for f in found] == [
        ("boundary-exception", "app: store.db")
    ]


def test_lint_failure_beyond_unmatched_ignores_does_not_pass() -> None:
    assert only_unmatched("\u2554\u2550\n\nNo matches for ignored import a.** -> b.\n")
    assert not only_unmatched("No matches for ignored import a -> b.\nModule x lost")


def test_single_file_modules_stay_out_of_importlinter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    one = ("pkg/one.py",)
    cfg = parse_config(_toml().replace('"pkg/store/**"', f'"pkg/store/**", "{one[0]}"'))
    assert "    one\n" not in render_rules(cfg, FILES + one)["importlinter.ini"]
    (tmp_path / ".agent-practice-sprawl/rules").mkdir(parents=True)
    (tmp_path / ".agent-practice-sprawl/rules/importlinter.ini").write_text(
        "x\n", encoding="utf-8"
    )
    why = "'one' is a module, not a package."
    lint = _fake(tmp_path, "l", f'echo "{why}"; exit 1')
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LINT_IMPORTS", lint)
    [found] = native_findings(tmp_path, cfg, [p for p in FILES if p.endswith(".py")])
    assert (found.kind, found.detail) == ("tool-unavailable", f"lint-imports: {why}")
