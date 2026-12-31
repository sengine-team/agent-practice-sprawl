"""Repeated literals (plan 3b, Task 4)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from agent_practice_sprawl.checks.design_sources import literals_source
from agent_practice_sprawl.checks.details import section_severity
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.config import Config, parse_config
from agent_practice_sprawl.inspect.architecture import REPEATED_LITERAL
from agent_practice_sprawl.inspect.leftovers import arch_detail
from agent_practice_sprawl.inspect.literals import (
    literal_counts,
    literal_value,
    repeated_literals,
)
from agent_practice_sprawl.readers.astgrep import ASTGREP_ENV, SGCONFIG, run_astgrep
from agent_practice_sprawl.readers.matches import Match
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.records import SourceResult

ast_grep_needed = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


def cfg_with(allow: str = "") -> Config:
    return parse_config(
        f'[growth]\ntests = ["tests/**"]\n[architecture]\nliteral_allowlist = [{allow}]\n'
    )


def lit(path: str, text: str, rule: str = "arch-literal-python") -> Match:
    return Match(rule, path, 3, {"LIT": text})


def env(path: str, name: str, rule: str = "arch-envvar-python") -> Match:
    return Match(rule, path, 4, {"NAME": name})


# --- the two named tests ---------------------------------------------------------


def test_socket_path_in_two_modules_warns() -> None:
    cfg = cfg_with()
    matches = [
        lit("api/a.py", '"/run/app.sock"'),
        lit("worker/b.py", "'/run/app.sock'"),
    ]
    assert repeated_literals(matches, cfg) == {
        "/run/app.sock": ["api/a.py", "worker/b.py"]
    }
    counts = literal_counts(matches, cfg, {"api/a.py", "worker/b.py"})
    assert counts == {REPEATED_LITERAL: {"literal::/run/app.sock": 2}}
    assert section_severity(REPEATED_LITERAL, cfg) == "warn"
    detail = arch_detail(REPEATED_LITERAL, "literal::/run/app.sock", 2, "1", {})
    assert detail is not None
    assert "/run/app.sock" in detail
    assert "literal_allowlist" in detail


def test_utf8_not_grouped() -> None:
    matches = [
        lit(path, text)
        for path in ("api/a.py", "worker/b.py")
        for text in ('"utf-8"', '"\\n"', '"GET"', '""', '"1"', '"a b:80"', '"12:30"')
    ]
    assert repeated_literals(matches, cfg_with()) == {}


# --- the rest --------------------------------------------------------------------


def test_one_file_twice_is_not_repeated() -> None:
    matches = [lit("api/a.py", '"/tmp/x.sock"'), lit("api/a.py", '"/tmp/x.sock"')]
    assert repeated_literals(matches, cfg_with()) == {}


def test_two_files_in_one_module_count_as_two() -> None:
    matches = [lit("api/a.py", '"/tmp/x.sock"'), lit("api/b.py", '"/tmp/x.sock"')]
    counts = literal_counts(matches, cfg_with(), {"api/a.py", "api/b.py"})
    assert counts == {REPEATED_LITERAL: {"literal::/tmp/x.sock": 2}}


def test_allowlist_exempts_a_value() -> None:
    matches = [lit("api/a.py", '"/dev/null"'), lit("worker/b.py", '"/dev/null"')]
    assert repeated_literals(matches, cfg_with()) != {}
    assert repeated_literals(matches, cfg_with('"/dev/null"')) == {}


@pytest.mark.parametrize(
    "text",
    [
        '"/var/log/app"',
        '"~/.cache/app"',
        '"localhost:8080"',
        '"10.0.0.1:80"',
        '":9000"',
        '"http://localhost:3000/x"',
        '"app.sock"',
        "`/etc/app`",
        '"/srv/data/cache"',
        'r#"/run/x.sock"#',
    ],
)
def test_decision_shapes_are_captured(text: str) -> None:
    matches = [lit("api/a.py", text), lit("worker/b.py", text)]
    assert len(repeated_literals(matches, cfg_with())) == 1


@pytest.mark.parametrize(
    "text",
    [
        '"//cdn.example.com"',
        '"/"',
        '"~foo"',
        '"/tmp/{id}"',
        '"/a b"',
        "'x'",
        '"foo.py:12"',
        '"self.x:10"',
        '"ab.cd:99"',
        '"/api/x"',
        '"/health"',
        '"/loop"',
        '"/users/:id"',
        '"/foo/**/*.py"',
        '"/var/log/*.log"',
        '"/var/[a-z]+"',
        '"/var/a.*"',
        '"/srv/a/\\d+"',
    ],
)
def test_other_shapes_are_ignored(text: str) -> None:
    matches = [lit("api/a.py", text), lit("worker/b.py", text)]
    assert repeated_literals(matches, cfg_with()) == {}


def test_a_path_shared_across_languages_still_counts() -> None:
    path = "'/run/app/app.sock'"
    matches = [
        lit("api/a.py", path),
        lit("web/b.ts", path, "arch-literal-ts"),
        lit("core/c.rs", '"/run/app/app.sock"', "arch-literal-rust"),
    ]
    assert repeated_literals(matches, cfg_with()) == {
        "/run/app/app.sock": ["api/a.py", "core/c.rs", "web/b.ts"]
    }


def test_an_env_name_counts_only_the_files_of_one_language() -> None:
    alone = [
        env("api/a.py", '"APP_TOKEN"'),
        env("worker/b.ts", "APP_TOKEN", "arch-envvar-ts"),
        env("worker/c.rs", '"APP_TOKEN"', "arch-envvar-rust"),
        env("worker/d.cpp", '"APP_TOKEN"', "arch-envvar-cpp"),
    ]
    assert repeated_literals(alone, cfg_with()) == {}
    both = [*alone, env("api/e.py", '"APP_TOKEN"')]
    assert repeated_literals(both, cfg_with()) == {
        "APP_TOKEN": ["api/a.py", "api/e.py"]
    }


def test_typescript_and_javascript_can_share_a_name() -> None:
    matches = [
        env("web/a.ts", "APP_TOKEN", "arch-envvar-ts"),
        env("web/b.tsx", "'APP_TOKEN'", "arch-envvar-tsx-index"),
        lit("web/c.js", "'/run/app.sock'", "arch-literal-javascript"),
        lit("web/d.ts", "'/run/app.sock'", "arch-literal-ts"),
    ]
    assert repeated_literals(matches, cfg_with()) == {
        "/run/app.sock": ["web/c.js", "web/d.ts"],
        "APP_TOKEN": ["web/a.ts", "web/b.tsx"],
    }


def test_test_files_are_left_out() -> None:
    matches = [lit("api/a.py", '"/x/y/z"'), lit("worker/t.py", '"/x/y/z"')]
    assert literal_counts(matches, cfg_with(), {"api/a.py"}) == {REPEATED_LITERAL: {}}


def test_source_ignores_test_files_through_the_real_path() -> None:
    shared = SharedInputs(
        files=["api/a.py", "worker/b.py"],
        test_files=["tests/test_a.py", "tests/test_b.py"],
        matches=[
            lit("api/a.py", '"/run/one.sock"'),
            lit("worker/b.py", '"/run/two.sock"'),
            lit("tests/test_a.py", '"/run/one.sock"'),
            lit("tests/test_b.py", '"/run/two.sock"'),
        ],
    )
    result = literals_source(Path(), cfg_with(), shared)
    assert isinstance(result, SourceResult)
    assert result.counts == {REPEATED_LITERAL: {}}


@ast_grep_needed
def test_live_scan_over_python_ts_rust_cpp(tmp_path: Path) -> None:
    files = {
        "a.py": (
            "import os\n"
            "def f(x):\n"
            '    """doc /tmp/docstring"""\n'
            '    a = f"/tmp/{x}"\n'
            '    b = os.environ["PY_VAR"]\n'
            '    return "/run/app.sock", os.getenv("PY_TWO", "d"), os.environ[x]\n'
            '@app.get("/var/route/py")\n'
            "def g(): pass\n"
        ),
        "a.ts": (
            'import m from "/abs/mod";\n'
            "const a = `/tmp/${x}`;\n"
            "const b = `/run/app.sock`;\n"
            "const c = process.env.TS_VAR + process.env['TS_TWO'];\n"
            "const k = process.env[KEY_CONST];\n"
            'app.get("/var/route/ts", h);\n'
        ),
        "a.rs": (
            'fn main() { let a = "/run/app.sock"; let b = std::env::var("RS_VAR");'
            ' let c = env::var(name); let d = r#"/run/raw.sock"#; }\n'
            '#[get("/var/route/rs")]\n'
            "fn h() {}\n"
        ),
        "a.cpp": 'int main() { getenv("CPP_VAR"); std::getenv("CPP_TWO"); }\n',
    }
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    found = run_astgrep(tmp_path, list(files), SGCONFIG)
    assert not isinstance(found, ToolResult)
    values = {v for m in found if (v := literal_value(m)) is not None}
    assert values >= {
        "/run/app.sock",
        "PY_VAR",
        "PY_TWO",
        "TS_VAR",
        "TS_TWO",
        "RS_VAR",
        "CPP_VAR",
        "CPP_TWO",
    }
    assert "/tmp/docstring" not in values
    assert not any("/tmp/" in v and "docstring" not in v for v in values)
    assert "/abs/mod" not in values
    assert "/run/raw.sock" in values
    assert "KEY_CONST" not in values
    assert not any("/var/route" in v for v in values)
