from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.checks.code_sources import astgrep_source
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.readers.astgrep import (
    ASTGREP_DEFAULT,
    ASTGREP_ENV,
    SGCONFIG,
    run_astgrep,
)
from agent_practice_sprawl.readers.capabilities import RULES_DIR
from agent_practice_sprawl.readers.functions import FunctionMetric
from agent_practice_sprawl.readers.matches import Match, parse_matches
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.smells.astgrep_rules import astgrep_smells
from agent_practice_sprawl.smells.catalogue import load_catalogue

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from agent_practice_sprawl.smells.entries import Smell

CATALOGUE = RULES_DIR / "smells" / "catalogue.toml"
PACK = RULES_DIR / "smells" / "ast-grep"
PACK_RULES = PACK / "rules"
PACK_TESTS = PACK / "tests"
LANGUAGE_SUFFIX = re.compile(r"-(python|typescript|tsx|javascript|rust|cpp|bash)$")

ast_grep_needed = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


type Writer = Callable[[dict[str, str]], Path]


def catalogue(config: str = "[growth]\n") -> dict[str, Smell]:
    return load_catalogue(CATALOGUE, parse_config(config))


def match(
    rule: str, path: str, line: int, captures: dict[str, str] | None = None
) -> Match:
    return Match(rule=rule, path=path, line=line, captures=captures or {})


def rule_ids(folder: Path) -> list[str]:
    return [
        found.group(1)
        for path in sorted(folder.rglob("*.yml"))
        for found in re.finditer(
            r"^id: (\S+)$", path.read_text(encoding="utf-8"), re.MULTILINE
        )
    ]


@pytest.fixture
def write_repo(tmp_path: Path) -> Writer:
    def make(files: dict[str, str]) -> Path:
        for rel, text in files.items():
            target = tmp_path / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        return tmp_path

    return make


def python_funcs(root: Path) -> list[FunctionMetric]:
    """Function spans of every Python file under ``root``, standing in for lizard."""
    metrics: list[FunctionMetric] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                end = node.end_lineno or node.lineno
                metrics.append(FunctionMetric(rel, node.name, 1, 1, node.lineno, end))
    return metrics


def scan(root: Path) -> list[Match]:
    paths = sorted(
        p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()
    )
    found = run_astgrep(root, paths, SGCONFIG)
    assert not isinstance(found, ToolResult), found.error
    return found


def scan_smells(
    root: Path,
    *,
    tests: Sequence[str] = (),
    funcs: Sequence[FunctionMetric] | None = None,
    config: str = "[growth]\n",
) -> dict[str, dict[str, int]]:
    """Scan ``root``; without ``funcs``, Python function spans stand in for lizard."""
    metrics = python_funcs(root) if funcs is None else list(funcs)
    return astgrep_smells(scan(root), catalogue(config), metrics, test_files=tests)


def lines_of(root: Path, prefix: str) -> list[tuple[str, int]]:
    """Where the rules starting with ``prefix`` matched, sorted."""
    return sorted((m.path, m.line) for m in scan(root) if m.rule.startswith(prefix))


# --- the rule pack and the catalogue ----------------------------------------


def test_every_rule_is_claimed_by_the_catalogue() -> None:
    claimed = {
        rule
        for smell in catalogue().values()
        for source in smell.sources
        if source.tool == "ast-grep"
        for rule in source.rules
    }
    ids = rule_ids(PACK_RULES)
    assert len(ids) == len(set(ids))
    assert set(ids) <= claimed
    per_language = {rule for rule in claimed if LANGUAGE_SUFFIX.search(rule)}
    assert per_language == set(ids)


def test_every_rule_has_a_message_and_hint_severity() -> None:
    for path in PACK_RULES.rglob("*.yml"):
        text = path.read_text(encoding="utf-8")
        assert re.search(r"^message: \S", text, re.MULTILINE), path.name
        assert re.search(r"^severity: hint$", text, re.MULTILINE), path.name


def test_every_rule_but_module_names_has_pass_and_fail_cases() -> None:
    tested = set(rule_ids(PACK_TESTS))
    untested = {rule for rule in rule_ids(PACK_RULES) if rule not in tested}
    assert all("-vague-name-module-" in rule for rule in untested), untested
    for path in PACK_TESTS.rglob("*.yml"):
        for doc in path.read_text(encoding="utf-8").split("\n---\n"):
            assert re.search(r"^valid:\n  - ", doc, re.MULTILINE), path
            assert re.search(r"^invalid:\n  - ", doc, re.MULTILINE), path


def test_comment_rules_match_only_comment_nodes() -> None:
    names = ("hedging", "narrating", "changelog", "todo-without-owner")
    for path in PACK_RULES.rglob("*.yml"):
        if path.stem.removesuffix("-comment") not in names:
            continue
        text = path.read_text(encoding="utf-8")
        assert re.search(r"kind: (comment|line_comment)", text), path


def test_scan_config_does_not_load_the_pack_tests() -> None:
    text = SGCONFIG.read_text(encoding="utf-8")
    assert "  - smells/ast-grep/rules\n" in text
    assert "smells/ast-grep\n" not in text


@ast_grep_needed
def test_pack_rule_tests_pass() -> None:
    command = os.environ.get(ASTGREP_ENV)
    argv = command.split() if command else list(ASTGREP_DEFAULT)
    result = subprocess.run(
        [*argv, "test", "--skip-snapshot-tests"],
        cwd=PACK,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# --- mapping matches to sections --------------------------------------------


def test_only_smell_matches_are_read() -> None:
    matches = [
        match("import-python", "a.py", 1, {"M": "os"}),
        match("smell-hedging-comment-python", "a.py", 2),
    ]
    counts = astgrep_smells(matches, catalogue(), [])
    assert counts["smell-hedging-comment"] == {"a.py::<module>": 1}
    assert all(name.startswith("smell-") for name in counts)


def test_every_enabled_astgrep_smell_has_a_section() -> None:
    cat = catalogue()
    counts = astgrep_smells([], cat, [])
    expected = {
        f"smell-{smell.id}"
        for smell in cat.values()
        if any(source.tool == "ast-grep" for source in smell.sources)
    }
    assert set(counts) == expected
    assert all(not ids for ids in counts.values())


def test_off_smell_has_no_section() -> None:
    cat = catalogue('[growth]\n[smells.placeholder]\nseverity = "off"\n')
    counts = astgrep_smells([match("smell-placeholder-python", "a.py", 2)], cat, [])
    assert "smell-placeholder" not in counts


def test_identity_is_the_enclosing_function() -> None:
    funcs = [FunctionMetric("a.py", "load", 1, 5, 3, 9)]
    matches = [
        match("smell-placeholder-python", "a.py", 4),
        match("smell-placeholder-python", "a.py", 12),
    ]
    counts = astgrep_smells(matches, catalogue(), funcs)
    assert counts["smell-placeholder"] == {"a.py::load": 1, "a.py::<module>": 1}


def test_place_counts_once() -> None:
    matches = [
        match("smell-suppression-python", "a.py", 2),
        match("smell-suppression-python", "a.py", 2),
        match("smell-suppression-python", "a.py", 3),
    ]
    counts = astgrep_smells(matches, catalogue(), [])
    assert counts["smell-suppression"] == {"a.py::<module>": 2}


def test_comment_and_naming_smells_skip_test_files() -> None:
    matches = [
        match("smell-hedging-comment-python", "tests/test_a.py", 2),
        match("smell-numbered-name-python", "tests/test_a.py", 3, {"NAME": "a_v2"}),
        match("smell-placeholder-python", "tests/test_a.py", 4),
    ]
    counts = astgrep_smells(matches, catalogue(), [], test_files=["tests/test_a.py"])
    assert counts["smell-hedging-comment"] == {}
    assert counts["smell-numbered-name"] == {}
    assert counts["smell-placeholder"] == {}


def test_test_smells_count_only_in_test_files() -> None:
    matches = [
        match("smell-skipped-test-python", "tests/test_a.py", 2),
        match("smell-test-without-assertion-python", "src/a.py", 5),
    ]
    counts = astgrep_smells(matches, catalogue(), [], test_files=["tests/test_a.py"])
    assert counts["smell-skipped-test"] == {"tests/test_a.py::<module>": 1}
    assert counts["smell-test-without-assertion"] == {}


def test_module_name_counts_at_module_scope() -> None:
    funcs = [FunctionMetric("utils.py", "first", 1, 2, 1, 3)]
    matches = [
        match("smell-vague-name-module-python", "utils.py", 1),
        match("smell-vague-name-python", "utils.py", 1, {"NAME": "process"}),
    ]
    counts = astgrep_smells(matches, catalogue(), funcs)
    assert counts["smell-vague-name"] == {"utils.py::<module>": 1, "utils.py::first": 1}


def returns(path: str, lines: Sequence[int], fn: str | None = None) -> list[Match]:
    captures = {"FN": fn} if fn is not None else {}
    language = "bash" if path.endswith(".sh") else "python"
    rule = f"smell-too-many-returns-{language}"
    return [match(rule, path, line, captures) for line in lines]


def test_returns_count_per_function_over_threshold() -> None:
    funcs = [
        FunctionMetric("a.py", "many", 1, 20, 1, 20),
        FunctionMetric("a.py", "six", 1, 20, 30, 50),
    ]
    matches = [*returns("a.py", range(2, 9)), *returns("a.py", range(31, 37))]
    counts = astgrep_smells(matches, catalogue(), funcs)
    assert counts["smell-too-many-returns"] == {"a.py::many": 1}


def test_returns_keep_overlapping_functions_separate() -> None:
    funcs = [
        FunctionMetric("a.py", "outer", 1, 20, 1, 20),
        FunctionMetric("a.py", "inner", 1, 20, 2, 21),
    ]
    counts = astgrep_smells(returns("a.py", [1, *range(2, 8)]), catalogue(), funcs)
    assert counts["smell-too-many-returns"] == {}


def test_returns_threshold_follows_config() -> None:
    funcs = [FunctionMetric("a.py", "six", 1, 20, 30, 50)]
    cat = catalogue("[growth]\n[smells.too-many-returns]\nthreshold = 5\n")
    counts = astgrep_smells(returns("a.py", range(31, 37)), cat, funcs)
    assert counts["smell-too-many-returns"] == {"a.py::six": 1}


def test_same_named_functions_are_grouped_apart() -> None:
    funcs = [
        FunctionMetric("a.py", "run", 1, 20, 1, 20),
        FunctionMetric("a.py", "run", 1, 20, 30, 50),
    ]
    matches = [*returns("a.py", range(2, 6)), *returns("a.py", range(31, 35))]
    counts = astgrep_smells(matches, catalogue(), funcs)
    assert counts["smell-too-many-returns"] == {}


def test_returns_without_metrics_group_by_captured_function() -> None:
    matches = [
        *returns("run.sh", range(2, 9), "deploy"),
        *returns("run.sh", range(20, 24), "check"),
        *returns("run.sh", range(30, 34), "check2"),
    ]
    counts = astgrep_smells(matches, catalogue(), [])
    assert counts["smell-too-many-returns"] == {"run.sh::<module>": 1}


def boolean(ops: str, line: int = 2) -> Match:
    return match("smell-complex-boolean-python", "a.py", line, {"OPS": ops})


def test_boolean_counts_operators_per_expression() -> None:
    matches = [
        boolean(" and  or  and  or  and  or ", 2),
        boolean(" and  or  and  or  and ", 3),
        boolean("&&||&&||&&||", 4),
    ]
    counts = astgrep_smells(matches, catalogue(), [])
    assert counts["smell-complex-boolean"] == {"a.py::<module>": 2}


# --- the real scan -----------------------------------------------------------


@ast_grep_needed
def test_abstractmethod_not_placeholder(write_repo: Writer) -> None:
    root = write_repo(
        {
            "a.py": (
                "from abc import ABC, abstractmethod\n"
                "class Base:\n"
                "    @abstractmethod\n"
                "    def load(self):\n"
                "        raise NotImplementedError\n"
                "class Shape(ABC):\n"
                "    def area(self):\n"
                "        raise NotImplementedError\n"
                "class Real:\n"
                "    def run(self):\n"
                "        raise NotImplementedError\n"
            )
        }
    )
    counts = scan_smells(root)
    assert counts["smell-placeholder"] == {"a.py::run": 1}


@ast_grep_needed
def test_dispatch_fallback_not_placeholder(write_repo: Writer) -> None:
    root = write_repo(
        {
            "a.py": (
                "def dispatch(kind):\n"
                "    if kind == 'a':\n"
                "        return 1\n"
                "    raise NotImplementedError(kind)\n"
                "def later():\n"
                '    """Not yet."""\n'
                "    raise NotImplementedError\n"
            )
        }
    )
    counts = scan_smells(root)
    assert counts["smell-placeholder"] == {"a.py::later": 1}


@ast_grep_needed
def test_comment_regex_ignores_strings(write_repo: Writer) -> None:
    root = write_repo(
        {
            "a.py": (
                'NOTE = "for now, a temporary fix. Step 1: changed by bob"\n'
                'def f():\n    """Should work for now. Let\'s go."""\n    return 1\n'
                "x = 1  # for now\n"
            ),
            "b.ts": 'const s = "// for now, Step 1: TODO later";\n',
        }
    )
    counts = scan_smells(root)
    assert counts["smell-hedging-comment"] == {"a.py::<module>": 1}
    assert counts["smell-narrating-comment"] == {}
    assert counts["smell-changelog-comment"] == {}
    assert counts["smell-todo-without-owner"] == {}


@ast_grep_needed
def test_class_body_pass_not_placeholder(write_repo: Writer) -> None:
    root = write_repo(
        {
            "a.py": (
                "class Empty:\n    pass\n"
                "class Error(Exception):\n    ...\n"
                "def stub():\n    pass\n"
            )
        }
    )
    counts = scan_smells(root)
    assert counts["smell-placeholder"] == {"a.py::stub": 1}


@ast_grep_needed
def test_overload_stub_not_placeholder(write_repo: Writer) -> None:
    root = write_repo(
        {
            "a.py": (
                "from typing import Protocol, overload\n"
                "@overload\ndef f(x: int) -> int: ...\n"
                "@overload\ndef f(x: str) -> str: ...\n"
                "def f(x):\n    return x\n"
                "class Reader(Protocol):\n    def read(self) -> str: ...\n"
            )
        }
    )
    counts = scan_smells(root)
    assert counts["smell-placeholder"] == {}


@ast_grep_needed
def test_strict_xfail_not_skipped(write_repo: Writer) -> None:
    root = write_repo(
        {
            "tests/test_a.py": (
                "import pytest\n"
                "@pytest.mark.xfail(strict=True)\ndef test_a():\n    assert f()\n"
                "@pytest.mark.skipif(True, reason='posix')\n"
                "def test_b():\n    assert f()\n"
                "@pytest.mark.xfail(reason='bug')\ndef test_c():\n    assert f()\n"
            )
        }
    )
    counts = scan_smells(root, tests=["tests/test_a.py"])
    assert counts["smell-skipped-test"] == {"tests/test_a.py::<module>": 1}
    assert lines_of(root, "smell-skipped-test-") == [("tests/test_a.py", 8)]


@ast_grep_needed
def test_assert_called_counts_as_assertion(write_repo: Writer) -> None:
    root = write_repo(
        {
            "tests/test_a.py": (
                "def check_rows(rows):\n    assert rows\n"
                "def test_called(m):\n    run(m)\n    m.assert_called_once_with(1)\n"
                "def test_helper():\n    check_rows(load())\n"
                "def test_nothing():\n    run()\n"
            )
        }
    )
    counts = scan_smells(root, tests=["tests/test_a.py"])
    assert counts["smell-test-without-assertion"] == {
        "tests/test_a.py::test_nothing": 1
    }


@ast_grep_needed
def test_vec2_not_numbered_name(write_repo: Writer) -> None:
    root = write_repo(
        {
            "a.py": "def vec2(): pass\ndef sha2(): pass\ndef log2(): pass\n",
            "b.rs": "fn vec2() {}\nfn parse_v2() {}\n",
        }
    )
    funcs = [*python_funcs(root), FunctionMetric("b.rs", "parse_v2", 1, 1, 2, 2)]
    counts = scan_smells(root, funcs=funcs)
    assert counts["smell-numbered-name"] == {"b.rs::parse_v2": 1}


@ast_grep_needed
def test_numbered_name_needs_its_stem(write_repo: Writer) -> None:
    root = write_repo(
        {
            "a.py": "".join(
                f"def {name}(): pass\n"
                for name in (
                    "deep_copy",
                    "utf_8",
                    "publish_copy",
                    "x_1",
                    "md5",
                    "base64",
                )
            ),
            "b.py": (
                "def parse(): pass\n"
                "def parse_2(): pass\n"
                "def load_v2(): pass\n"
                "class Report_final: pass\n"
            ),
        }
    )
    counts = scan_smells(root)
    assert counts["smell-numbered-name"] == {
        "b.py::parse_2": 1,
        "b.py::load_v2": 1,
        "b.py::<module>": 1,
    }


@ast_grep_needed
def test_noqa_counted_as_suppression(write_repo: Writer) -> None:
    root = write_repo(
        {
            "a.py": (
                "import os  # noqa: F401\n"
                "x: int = f()  # type: ignore[assignment]\n"
                "y = g()  # pyright: ignore[reportAny]\n"
                "z = '# noqa'\n"
            ),
            "b.ts": "// @ts-ignore\nconst a = 1;\n/* eslint-disable */\n",
            "c.rs": "#[allow(dead_code)]\nfn f() {}\n",
            "d.cpp": "int x = f(); // NOLINT\n",
        }
    )
    counts = scan_smells(root)
    assert counts["smell-suppression"] == {
        "a.py::<module>": 3,
        "b.ts::<module>": 2,
        "c.rs::<module>": 1,
        "d.cpp::<module>": 1,
    }


@ast_grep_needed
def test_vague_module_names(write_repo: Writer) -> None:
    root = write_repo(
        {
            "pkg/utils.py": "def first():\n    return 1\n",
            "pkg/helpers/__init__.py": "X = 1\n",
            "pkg/mydata.py": "X = 1\n",
            "web/utils/index.ts": "export const a = 1;\n",
            "src/util.rs": "pub fn f() {}\n",
            "src/manager/mod.rs": "pub fn g() {}\n",
            "native/helpers.cpp": "int x = 1;\n",
        }
    )
    funcs = [FunctionMetric("pkg/utils.py", "first", 1, 2, 1, 2)]
    counts = scan_smells(root, funcs=funcs)
    assert counts["smell-vague-name"] == {
        "pkg/utils.py::<module>": 1,
        "pkg/helpers/__init__.py::<module>": 1,
        "web/utils/index.ts::<module>": 1,
        "src/util.rs::<module>": 1,
        "src/manager/mod.rs::<module>": 1,
        "native/helpers.cpp::<module>": 1,
    }


@ast_grep_needed
def test_returns_and_booleans_from_the_scan(write_repo: Writer) -> None:
    seven = "".join(f"    if x == {n}:\n        return {n}\n" for n in range(6))
    six = "".join(f"    if x == {n}:\n        return {n}\n" for n in range(5))
    root = write_repo(
        {
            "a.py": (
                f"def many(x):\n{seven}    return 9\n"
                f"def six(x):\n{six}    return 9\n"
                "ok = a and b or (c and d) or not e and f or g\n"
                "fine = a and b and c and d and e and 'and or and or'\n"
                "split = a and b and c and g(d or e or f) and h\n"
            ),
            "run.sh": (
                "deploy() {\n"
                + "".join(f"  [ -f {n} ] && return {n}\n" for n in range(7))
                + "}\n"
            ),
        }
    )
    funcs = [
        FunctionMetric("a.py", "many", 1, 14, 1, 14),
        FunctionMetric("a.py", "six", 1, 12, 15, 26),
    ]
    counts = scan_smells(root, funcs=funcs)
    assert counts["smell-too-many-returns"] == {
        "a.py::many": 1,
        "run.sh::<module>": 1,
    }
    assert counts["smell-complex-boolean"] == {"a.py::<module>": 1}


@ast_grep_needed
def test_generated_and_vendored_files_are_not_scanned(write_repo: Writer) -> None:
    placeholder = "def stub():\n    pass\n"
    root = write_repo(
        {
            "src/a.py": placeholder,
            "gen/b.py": placeholder,
            "third_party/c.py": placeholder,
        }
    )
    cfg = parse_config(
        '[growth]\ngenerated = ["gen/**"]\nvendor = ["third_party/**"]\n'
    )
    shared = SharedInputs(
        files=["gen/b.py", "src/a.py", "third_party/c.py"], test_files=[]
    )
    result = astgrep_source(root, cfg, shared)
    assert not isinstance(result, ToolResult), result.error
    assert shared.matches is not None
    counts = astgrep_smells(shared.matches, catalogue(), [])
    assert counts["smell-placeholder"] == {"src/a.py::<module>": 1}


def test_returns_without_metrics_key_on_name_and_start_line() -> None:
    def method_returns(start: int, lines: range) -> list[Match]:
        return [
            Match(
                "smell-too-many-returns-python",
                "tests/test_a.py",
                line,
                {"FN": "run"},
                {"FN": start},
            )
            for line in lines
        ]

    matches = [*method_returns(1, range(2, 6)), *method_returns(10, range(11, 15))]
    counts = astgrep_smells(matches, catalogue(), [])
    assert counts["smell-too-many-returns"] == {}
    counts = astgrep_smells(method_returns(1, range(2, 9)), catalogue(), [])
    assert counts["smell-too-many-returns"] == {"tests/test_a.py::<module>": 1}


@ast_grep_needed
def test_rust_cfg_test_module_is_test_code(write_repo: Writer) -> None:
    root = write_repo(
        {
            "src/lib.rs": (
                "// for now this parses nothing\n"
                "pub fn parse() {}\n"
                "#[cfg(test)]\n"
                "mod tests {\n"
                "    // for now the test is thin\n"
                "    fn process() {}\n"
                "    fn parse_v2() {}\n"
                "    #[test]\n"
                "    fn runs() { super::parse(); }\n"
                "    #[test]\n"
                "    fn checks() { assert!(true); }\n"
                "}\n"
            )
        }
    )
    funcs = [
        FunctionMetric("src/lib.rs", "parse", 1, 1, 2, 2),
        FunctionMetric("src/lib.rs", "runs", 1, 1, 9, 9),
    ]
    counts = scan_smells(root, funcs=funcs)
    assert counts["smell-test-without-assertion"] == {"src/lib.rs::runs": 1}
    assert counts["smell-hedging-comment"] == {"src/lib.rs::<module>": 1}
    assert lines_of(root, "smell-hedging-comment-") == [("src/lib.rs", 1)]
    assert counts["smell-vague-name"] == {}
    assert counts["smell-numbered-name"] == {}


@ast_grep_needed
def test_or_true_is_its_own_smell(write_repo: Writer) -> None:
    root = write_repo(
        {
            "run.sh": "rm -f out || true\ncd dir && make || echo failed\n",
            "a.cpp": "void f() { try { g(); } catch (...) {} }\n",
        }
    )
    counts = scan_smells(root)
    assert counts["smell-or-true"] == {"run.sh::<module>": 1}
    assert counts["smell-swallowed-exception"] == {"a.cpp::<module>": 1}
    cat = catalogue()
    assert cat["or-true"].kind == "code"
    assert cat["swallowed-exception"].languages == {
        "python",
        "typescript",
        "javascript",
        "cpp",
    }


@ast_grep_needed
def test_python_assertion_forms(write_repo: Writer) -> None:
    root = write_repo(
        {
            "tests/test_a.py": (
                "from pytest import raises\n"
                "def _check_rows(rows):\n    assert rows\n"
                "def test_private_assert():\n    _assert_rows(load())\n"
                "def test_bare_raises():\n    with raises(ValueError):\n        load()\n"
                "def test_fail():\n    if not load():\n        pytest.fail('empty')\n"
                "def test_private_helper():\n    _check_rows(load())\n"
                "class TestA:\n"
                "    def test_method_helper(self):\n        self.check_rows(load())\n"
                "    def test_self_fail(self):\n        self.fail('no')\n"
                "def test_silent():\n    load()\n"
            )
        }
    )
    counts = scan_smells(root, tests=["tests/test_a.py"])
    assert counts["smell-test-without-assertion"] == {"tests/test_a.py::test_silent": 1}


def test_capture_lines_come_from_the_capture_range() -> None:
    node = {"text": "run", "range": {"start": {"line": 9, "column": 4}}}
    entry = {
        "ruleId": "smell-too-many-returns-bash",
        "file": "run.sh",
        "range": {"start": {"line": 11, "column": 2}},
        "metaVariables": {"single": {"FN": node}, "multi": {}, "transformed": {}},
    }
    (found,) = parse_matches(json.dumps(entry), Path())
    assert found.captures == {"FN": "run"}
    assert found.capture_lines == {"FN": 10}


# --- decision 16 -------------------------------------------------------------


@ast_grep_needed
def test_temporary_is_not_a_hedge(write_repo: Writer) -> None:
    root = write_repo(
        {
            "a.py": "# temporary test trees\nx = 1\n# for now\ny = 2\n",
            "b.ts": "// Temporarily disabled\nconst a = 1;\n",
        }
    )
    assert scan_smells(root)["smell-hedging-comment"] == {"a.py::<module>": 1}


@ast_grep_needed
def test_placeholder_counts_only_outside_tests(write_repo: Writer) -> None:
    serve = "def serve(port):\n    pass\n"
    root = write_repo(
        {
            "src/app.py": serve,
            "tests/test_app.py": serve,
            "src/lib.rs": (
                "pub fn run() { todo!() }\n"
                "#[cfg(test)]\n"
                "mod tests {\n"
                "    fn fake() { todo!() }\n"
                "}\n"
            ),
        }
    )
    funcs = [
        *python_funcs(root),
        FunctionMetric("src/lib.rs", "run", 1, 1, 1, 1),
        FunctionMetric("src/lib.rs", "fake", 1, 1, 4, 4),
    ]
    counts = scan_smells(root, tests=["tests/test_app.py"], funcs=funcs)
    assert counts["smell-placeholder"] == {
        "src/app.py::serve": 1,
        "src/lib.rs::run": 1,
    }


@ast_grep_needed
def test_numbered_name_versions_and_bare_suffixes(write_repo: Writer) -> None:
    root = write_repo(
        {
            "pair.py": "def encode_v1(): pass\ndef encode_v2(): pass\n",
            "gap.py": "def encode_challenge_v2(): pass\ndef encode_challenge_v4(): pass\n",
            "lone.py": "def load_v2(): pass\n",
            "bare.py": "def _fixed(): pass\ndef _v2(): pass\ndef _1(): pass\ndef _new(): pass\n",
            "twice.py": "def save_v2(): pass\ndef save_v2(): pass\n",
        }
    )
    assert scan_smells(root)["smell-numbered-name"] == {
        "lone.py::load_v2": 1,
        "twice.py::save_v2": 2,
    }


def test_versioned_siblings_need_the_same_file() -> None:
    def versioned(path: str, name: str, line: int) -> Match:
        captures = {"NAME": name, "STEM": name, "VERSION_BASE": "encode"}
        return match("smell-numbered-name-python", path, line, captures)

    matches = [versioned("a.py", "encode_v1", 1), versioned("b.py", "encode_v2", 1)]
    counts = astgrep_smells(matches, catalogue(), [])
    assert counts["smell-numbered-name"] == {"a.py::<module>": 1, "b.py::<module>": 1}


@ast_grep_needed
def test_vague_names_skip_methods(write_repo: Writer) -> None:
    root = write_repo(
        {
            "a.py": (
                "class Store:\n"
                "    def data(self):\n        return 1\n"
                "def process():\n    return 2\n"
            ),
            "b.cpp": (
                "void Broker::handle() {}\n"
                "struct B : A {\n  void handle() override {}\n};\n"
                "void handle() override {}\n"
                "void handle() {}\n"
            ),
            "c.ts": "class A { handle() {} }\nfunction data() {}\n",
            "d.rs": "impl Broker {\n    fn handle(&self) {}\n}\nfn util() {}\n",
        }
    )
    funcs = [
        *python_funcs(root),
        FunctionMetric("b.cpp", "handle", 1, 1, 6, 6),
        FunctionMetric("c.ts", "data", 1, 1, 2, 2),
        FunctionMetric("d.rs", "util", 1, 1, 4, 4),
    ]
    assert scan_smells(root, funcs=funcs)["smell-vague-name"] == {
        "a.py::process": 1,
        "b.cpp::handle": 1,
        "c.ts::data": 1,
        "d.rs::util": 1,
    }
