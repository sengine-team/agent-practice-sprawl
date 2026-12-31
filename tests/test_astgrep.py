from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

import agent_practice_sprawl.readers.astgrep as astgrep
import pytest
from agent_practice_sprawl.config import CAPABILITIES
from agent_practice_sprawl.readers.astgrep import (
    ASTGREP_DEFAULT,
    ASTGREP_ENV,
    SGCONFIG,
    run_astgrep,
)
from agent_practice_sprawl.readers.capabilities import (
    CAPABILITY_TABLE,
    LANGUAGES,
    RULES_DIR,
    CapabilityTableError,
    capabilities_of,
    imported_modules,
    load_capabilities,
)
from agent_practice_sprawl.readers.matches import Match, parse_matches
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.readers.tools import run_tool
from conftest import FAKE_TOOL

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

FIXTURES = Path(__file__).parent / "fixtures"
SMELLS_DIR = RULES_DIR / "smells"
ARCH_DIR = RULES_DIR / "architecture"
INTERNALS_DIR = RULES_DIR / "internals"
PURPOSE_DIR = RULES_DIR / "purpose"
LINKS_DIR = RULES_DIR / "links"
PRIVACY_DIR = RULES_DIR / "privacy"
SCHEMAS_DIR = RULES_DIR / "schemas"
WRITES_DIR = RULES_DIR / "writes"
TOCTOU_DIR = RULES_DIR / "toctou"
SMELL_PREFIX = "smell-"
ARCH_PREFIX = "arch-"
SAMPLE = FIXTURES / "scope-sample"

RULE_IDS = (
    "import-python",
    "import-ts",
    "import-tsx",
    "import-rust",
    "import-cpp",
    "import-cpp-local",
    "import-bash",
    "surface-export-python",
    "surface-export-ts",
    "surface-export-tsx",
    "surface-route",
    "surface-cli-python",
    "surface-cli-rust",
    "surface-pub",
    "surface-export-cpp",
)

# rule id -> (path, line, captures) of its single hit in the scope-sample fixture.
FIXTURE_HITS: dict[str, tuple[str, int, dict[str, str]]] = {
    "import-python": (
        "service/api.py",
        3,
        {"M": "fastapi", "NAMES": "FastAPI"},
    ),
    "import-ts": ("web/client.ts", 1, {"M": "axios"}),
    "import-tsx": ("web/view.tsx", 1, {"M": "react"}),
    "import-rust": ("native/cli.rs", 1, {"M": "clap::Subcommand"}),
    "import-cpp": ("native/fetch.cpp", 1, {"M": "curl/curl.h"}),
    "import-cpp-local": ("native/fetch.cpp", 2, {"M": "fetch.h"}),
    "import-bash": ("tools/run.sh", 2, {"M": "./lib.sh"}),
    "surface-export-python": ("service/api.py", 5, {"NAME": "app"}),
    "surface-export-ts": ("web/client.ts", 3, {"NAME": "fetchHealth"}),
    "surface-export-tsx": ("web/view.tsx", 3, {"NAME": "Counter"}),
    "surface-route": ("service/api.py", 10, {"R": "app", "METHOD": "get"}),
    "surface-cli-python": ("service/api.py", 16, {"N": '"serve"'}),
    "surface-cli-rust": ("native/cli.rs", 5, {"NAME": "Run"}),
    "surface-pub": ("native/cli.rs", 8, {"NAME": "Cli"}),
    "surface-export-cpp": ("native/fetch.hpp", 2, {"NAME": "fetch_health"}),
}

ast_grep_needed = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


def tracked(root: Path) -> list[str]:
    return sorted(
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and p.suffix != ".md"
    )


def scan(root: Path) -> list[Match]:
    found = run_astgrep(root, tracked(root), SGCONFIG)
    assert not isinstance(found, ToolResult), found.error
    return found


@pytest.fixture(scope="module")
def sample_matches() -> list[Match]:
    return scan(SAMPLE)


@pytest.fixture
def write_repo(tmp_path: Path) -> Callable[[dict[str, str]], Path]:
    def make(files: dict[str, str]) -> Path:
        for rel, text in files.items():
            target = tmp_path / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        return tmp_path

    return make


def use_fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, output: str) -> None:
    out = tmp_path / "fake-output.txt"
    out.write_text(output, encoding="utf-8")
    monkeypatch.setenv(ASTGREP_ENV, FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(out))


def stream_line(
    rule: str, file: str, line: int, meta: dict[str, object] | None = None
) -> str:
    entry: dict[str, object] = {
        "ruleId": rule,
        "file": file,
        "range": {"start": {"line": line, "column": 0}},
    }
    if meta is not None:
        entry["metaVariables"] = meta
    return json.dumps(entry)


def py_import(module: str, names: str = "") -> Match:
    captures = {"M": module}
    if names:
        captures["NAMES"] = names
    return Match(rule="import-python", path="a.py", line=1, captures=captures)


# --- rule files and the fixture ---------------------------------------------


def plan3_rule_files() -> list[Path]:
    """Rule files of the import and surface packs.

    The smell pack has its own tests; the architecture pack's are in
    test_arch_leftovers.py, the purpose pack's in portfolio/test_helpers.py, the links pack's in
    portfolio/test_placement.py, the writes pack's in writes/test_sites.py, and the toctou pack's in
    writes/test_toctou.py.
    """
    tested_elsewhere = {
        SMELLS_DIR, ARCH_DIR, PURPOSE_DIR, INTERNALS_DIR, LINKS_DIR,
        PRIVACY_DIR, SCHEMAS_DIR, WRITES_DIR, TOCTOU_DIR,
    }  # fmt: skip
    return [
        f
        for f in RULES_DIR.rglob("*.yml")
        if f.name != "sgconfig.yml" and tested_elsewhere.isdisjoint(f.parents)
    ]


def test_rule_ids_match_rule_files() -> None:
    ids = sorted(
        m.group(1)
        for f in plan3_rule_files()
        for m in re.finditer(
            r"^id: (\S+)$", f.read_text(encoding="utf-8"), re.MULTILINE
        )
    )
    assert ids == sorted(RULE_IDS)
    assert sorted(FIXTURE_HITS) == sorted(RULE_IDS)


def test_every_rule_has_a_message() -> None:
    for f in plan3_rule_files():
        for doc in f.read_text(encoding="utf-8").split("\n---\n"):
            assert re.search(r"^message: \S", doc, re.MULTILINE), (
                f"{f.name}: no message"
            )


@ast_grep_needed
@pytest.mark.parametrize("rule", RULE_IDS)
def test_each_rule_hits_fixture_once(rule: str, sample_matches: list[Match]) -> None:
    hits = [m for m in sample_matches if m.rule == rule]
    assert len(hits) == 1, hits
    path, line, captures = FIXTURE_HITS[rule]
    assert (hits[0].path, hits[0].line) == (path, line)
    assert {k: hits[0].captures.get(k) for k in captures} == captures


@ast_grep_needed
def test_fixture_has_no_other_rules(sample_matches: list[Match]) -> None:
    rules = {
        m.rule
        for m in sample_matches
        if not m.rule.startswith(
            (SMELL_PREFIX, ARCH_PREFIX, "internals-", "privacy-", "write-", "toctou-")
        )
    }
    assert rules == set(RULE_IDS)


# --- rule forms ---------------------------------------------------------------

FORMS: dict[str, str] = {
    "py/imports.py": (
        "import os\n"
        "import os.path as osp, sys\n"
        "from a.b import c, d as e\n"
        "from pkg import (\n    one,\n    two,\n)\n"
        "from . import sibling\n"
        "from star import *\n"
        "from importlib import import_module\n"
        'import_module("httpx")\n'
        '__import__("openai")\n'
        'import_module(f"plugins.{name}")\n'
        "import_module(name)\n"
    ),
    "py/surface.py": (
        '__all__ = ("first", "second")\n'
        '@router.post("/x")\ndef x(): ...\n'
        '@app.route("/y")\ndef y(): ...\n'
        '@app.middleware("http")\ndef m(): ...\n'
        "@cli.command()\ndef go(): ...\n"
        "@typer_app.command\ndef hi(): ...\n"
        'sub.add_parser("run", help="r")\n'
        'value = {}.get("x")\n'
        '@mock.patch("os.getcwd")\ndef a(): ...\n'
        '@patch.object(Foo, "bar")\ndef b(): ...\n'
        '@mock.patch("/etc/hosts")\ndef c(): ...\n'
        '@app.get(path="/kw")\ndef d(): ...\n'
        "@router.websocket\ndef e(): ...\n"
    ),
    "ts/mod.ts": (
        'import type { T } from "./types";\n'
        'export * from "node:http";\n'
        'const ws = require("ws");\n'
        'const lazy = import("openai");\n'
        "export const a = 1;\n"
        "export { ws };\n"
        "export default lazy;\n"
        "interface Hidden {}\n"
    ),
    "py/comments.py": "from x import (\n    a,  # why\n    b,\n)\n",
    "rs/group.rs": "use std::{net::TcpStream, collections::HashMap};\n",
    "rs/lib.rs": (
        "use std::net::{TcpStream, UdpSocket};\n"
        "extern crate serde;\n"
        "pub fn top() {}\n"
        "pub(crate) fn crate_only() {}\n"
        "fn private() {}\n"
        "pub enum Kind { A }\n"
        "impl Kind { pub fn method(&self) {} }\n"
        "mod inner { pub fn nested() {} }\n"
        "#[derive(Debug, Subcommand)]\n"
        "// comment between attributes\n"
        '#[command(about = "x")]\n'
        "enum Cmd { Start { n: u32 }, Stop }\n"
        "#[derive(Debug)]\n"
        "enum Other { Ignored }\n"
    ),
    "cpp/main.cpp": '#include <sqlite3.h>\n#include "local.h"\n',
    "sh/run.sh": '. "$HOME/env.sh"\necho hi\n',
}


@ast_grep_needed
def test_rule_forms(write_repo: Callable[[dict[str, str]], Path]) -> None:
    root = write_repo(FORMS)
    found = {
        (m.rule, m.path, m.line, tuple(sorted(m.captures.items())))
        for m in scan(root)
        if not m.rule.startswith(
            (SMELL_PREFIX, ARCH_PREFIX, "internals-", "privacy-", "write-", "toctou-")
        )
    }

    def caps(**kw: str) -> tuple[tuple[str, str], ...]:
        return tuple(sorted(kw.items()))

    expected = {
        ("import-python", "py/imports.py", 1, caps(M="os")),
        ("import-python", "py/imports.py", 2, caps(M="os.path")),
        ("import-python", "py/imports.py", 2, caps(M="sys")),
        ("import-python", "py/imports.py", 3, caps(M="a.b", NAMES="c,d as e")),
        ("import-python", "py/imports.py", 4, caps(M="pkg", NAMES="one,two")),
        ("import-python", "py/imports.py", 8, caps(M=".", NAMES="sibling")),
        ("import-python", "py/imports.py", 9, caps(M="star", NAMES="*")),
        (
            "import-python",
            "py/imports.py",
            10,
            caps(M="importlib", NAMES="import_module"),
        ),
        ("import-python", "py/imports.py", 11, caps(M="httpx")),
        ("import-python", "py/imports.py", 12, caps(M="openai")),
        ("surface-export-python", "py/surface.py", 1, caps(NAME="first")),
        ("surface-export-python", "py/surface.py", 1, caps(NAME="second")),
        ("surface-route", "py/surface.py", 2, caps(R="router", METHOD="post")),
        ("surface-route", "py/surface.py", 4, caps(R="app", METHOD="route")),
        ("surface-cli-python", "py/surface.py", 8, caps(G="cli")),
        ("surface-cli-python", "py/surface.py", 10, caps(G="typer_app")),
        ("surface-cli-python", "py/surface.py", 12, caps(N='"run"')),
        ("surface-route", "py/surface.py", 20, caps(R="app", METHOD="get")),
        ("import-python", "py/comments.py", 1, caps(M="x", NAMES="a,b")),
        (
            "import-rust",
            "rs/group.rs",
            1,
            caps(M="std::{net::TcpStream, collections::HashMap}"),
        ),
        ("import-ts", "ts/mod.ts", 1, caps(M="./types")),
        ("import-ts", "ts/mod.ts", 2, caps(M="node:http")),
        ("import-ts", "ts/mod.ts", 3, caps(M="ws")),
        ("import-ts", "ts/mod.ts", 4, caps(M="openai")),
        ("surface-export-ts", "ts/mod.ts", 2, caps()),
        ("surface-export-ts", "ts/mod.ts", 5, caps(NAME="a")),
        ("surface-export-ts", "ts/mod.ts", 6, caps(NAME="ws")),
        ("surface-export-ts", "ts/mod.ts", 7, caps()),
        ("import-rust", "rs/lib.rs", 1, caps(M="std::net::{TcpStream, UdpSocket}")),
        ("import-rust", "rs/lib.rs", 2, caps(M="serde")),
        ("surface-pub", "rs/lib.rs", 3, caps(NAME="top")),
        ("surface-pub", "rs/lib.rs", 6, caps(NAME="Kind")),
        ("surface-pub", "rs/lib.rs", 8, caps(NAME="nested")),
        ("surface-cli-rust", "rs/lib.rs", 12, caps(NAME="Start")),
        ("surface-cli-rust", "rs/lib.rs", 12, caps(NAME="Stop")),
        ("import-cpp", "cpp/main.cpp", 1, caps(M="sqlite3.h", INCLUDE="<sqlite3.h>")),
        ("import-cpp-local", "cpp/main.cpp", 2, caps(M="local.h", INCLUDE='"local.h"')),
        ("import-bash", "sh/run.sh", 1, caps(M='"$HOME/env.sh"')),
    }
    assert found == expected


@ast_grep_needed
def test_export_cpp_keeps_namespace_scope_symbols(
    write_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = write_repo(
        {
            "inc/api.hpp": (
                "namespace detail { int secret(); }\n"
                "namespace app::detail { int also(); }\n"
                "namespace app {\n"
                "class Box { int member(); enum In { A }; };\n"
                "int ready(int x);\n"
                "constexpr int k = 1;\n"
                "const int c = 2;\n"
                "}\n"
            ),
            "src/api.cpp": "int ready() { return 1; }\n",
        }
    )
    names = sorted(
        m.captures.get("NAME", "") for m in scan(root) if m.rule == "surface-export-cpp"
    )
    assert names == ["Box", "k", "ready"]


@ast_grep_needed
def test_import_module_string_counts_as_capability(
    write_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = write_repo(
        {
            "svc.py": (
                "import importlib\n"
                'importlib.import_module("requests")\n'
                '__import__("anthropic")\n'
            ),
            "plain.py": "import json\n",
        }
    )
    assert capabilities_of(scan(root), load_capabilities()) == {
        "svc.py": {"network", "llm"}
    }


# --- capabilities -------------------------------------------------------------


def test_prefix_match_not_substring() -> None:
    table = load_capabilities()
    assert capabilities_of([py_import("requestsx")], table) == {}
    assert capabilities_of([py_import("requests.adapters")], table) == {
        "a.py": {"network"}
    }
    assert capabilities_of([py_import("requests")], table) == {"a.py": {"network"}}


@pytest.mark.parametrize(
    ("module", "names", "network"),
    [
        ("urllib.parse", "quote", False),
        ("urllib.parse", None, False),
        ("urllib", "parse", False),
        ("urllib", None, True),
        ("urllib", "parse, request", True),
        ("urllib.request", None, True),
        ("urllib.error", "URLError", True),
        ("urllib3", None, True),
    ],
)
def test_parsing_a_url_is_not_network_use(
    module: str, names: str | None, network: bool
) -> None:
    captures = {"M": module} if names is None else {"M": module, "NAMES": names}
    found = [Match("import-python", "a.py", 1, captures)]
    expected = {"a.py": {"network"}} if network else {}
    assert capabilities_of(found, load_capabilities()) == expected


def test_prefix_separators_per_language() -> None:
    table = {"network": {"ts": ["node:http"], "rust": ["std::net"], "cpp": ["curl"]}}
    matches = [
        Match("import-ts", "a.ts", 1, {"M": "node:https"}),
        Match("import-tsx", "b.tsx", 1, {"M": "node:http"}),
        Match("import-rust", "c.rs", 1, {"M": "std::net::TcpStream"}),
        Match("import-rust", "d.rs", 1, {"M": "std::netx"}),
        Match("import-cpp", "e.cpp", 1, {"M": "curl/curl.h"}),
        Match("import-cpp", "f.cpp", 1, {"M": "curl.h"}),
        Match("import-python", "g.py", 1, {"M": "node:http"}),
    ]
    assert capabilities_of(matches, table) == {
        "b.tsx": {"network"},
        "c.rs": {"network"},
        "e.cpp": {"network"},
        "f.cpp": {"network"},
    }


def test_from_import_names_extend_the_module() -> None:
    table = load_capabilities()
    assert capabilities_of([py_import("gi.repository", "Gio")], table) == {
        "a.py": {"system-bus"}
    }
    assert capabilities_of([py_import("os", "path,system as run")], table) == {
        "a.py": {"subprocess"}
    }


def test_comments_in_from_import_are_not_names() -> None:
    line = stream_line(
        "import-python",
        "a.py",
        0,
        {
            "single": {"M": {"text": "x"}},
            "multi": {
                "NAMES": [
                    {"text": "("},
                    {"text": "a"},
                    {"text": ","},
                    {"text": "# why"},
                    {"text": "b"},
                    {"text": ")"},
                ]
            },
        },
    )
    match = parse_matches(line, Path("/r"))[0]
    assert match.captures["NAMES"] == "a,b"
    assert imported_modules(match) == ["x", "x.a", "x.b"]


def rust_use(path: str) -> Match:
    return Match("import-rust", "a.rs", 1, {"M": path})


def test_rust_use_groups_expand() -> None:
    match = rust_use(
        "std::{net::TcpStream, collections::{self, HashMap as Map},\n io::*}"
    )
    assert imported_modules(match) == [
        "std::net::TcpStream",
        "std::collections",
        "std::collections::HashMap",
        "std::io::*",
    ]
    assert imported_modules(rust_use("{a::b, c}")) == ["a::b", "c"]
    assert imported_modules(rust_use("serde as s")) == ["serde"]


def test_rust_grouped_use_is_network() -> None:
    match = rust_use("std::{net::TcpStream, collections::HashMap}")
    assert capabilities_of([match], load_capabilities()) == {"a.rs": {"network"}}


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("std::process::ExitCode", {}),
        ("std::process::{exit, ExitCode}", {}),
        ("std::process", {}),
        ("std::process::{Command, Stdio}", {"a.rs": {"subprocess"}}),
        ("std::process::Child", {"a.rs": {"subprocess"}}),
        ("tokio::process::Command", {"a.rs": {"subprocess"}}),
        ("tokio::process::ExitStatus", {}),
    ],
)
def test_rust_process_needs_a_spawning_type(
    path: str, expected: dict[str, set[str]]
) -> None:
    assert capabilities_of([rust_use(path)], load_capabilities()) == expected


def test_http_status_is_not_network() -> None:
    table = load_capabilities()
    assert capabilities_of([py_import("http", "HTTPStatus")], table) == {}
    assert capabilities_of([py_import("http", "client")], table) == {
        "a.py": {"network"}
    }
    assert capabilities_of([py_import("http.server")], table) == {"a.py": {"network"}}


def test_hashing_is_not_crypto() -> None:
    table = load_capabilities()
    for module in ("hashlib", "secrets"):
        assert capabilities_of([py_import(module)], table) == {}
    assert capabilities_of([py_import("cryptography.fernet")], table) == {
        "a.py": {"crypto"}
    }


def test_non_import_matches_are_ignored() -> None:
    match = Match("surface-route", "a.py", 1, {"M": "requests"})
    assert capabilities_of([match], load_capabilities()) == {}


def test_capability_table_covers_every_category() -> None:
    table = load_capabilities()
    assert set(table) == set(CAPABILITIES)
    for languages in table.values():
        assert set(languages) <= set(LANGUAGES)
    assert CAPABILITY_TABLE.is_file()


@pytest.mark.parametrize(
    "text",
    [
        'network = "socket"\n',
        '[network]\npython = "socket"\n',
        "[network]\npython = [1]\n",
        '[network]\ncobol = ["x"]\n',
        '[telepathy]\npython = ["x"]\n',
        "not toml [",
        '[network]\npython = [""]\n',
    ],
)
def test_bad_capability_table_is_an_error(tmp_path: Path, text: str) -> None:
    path = tmp_path / "capabilities.toml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(CapabilityTableError):
        load_capabilities(path)


# --- running and parsing --------------------------------------------------------


def test_astgrep_unavailable_returns_failed_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(ASTGREP_ENV, "/nonexistent/ast-grep")
    result = run_astgrep(SAMPLE, ["service/api.py"], SGCONFIG)
    assert isinstance(result, ToolResult)
    assert not result.ok
    assert "not found" in result.error


def test_astgrep_exit_failure_returns_failed_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    use_fake(monkeypatch, tmp_path, "")
    monkeypatch.setenv("FAKE_TOOL_EXIT", "8")
    result = run_astgrep(tmp_path, ["a.py"], SGCONFIG)
    assert isinstance(result, ToolResult)
    assert not result.ok


@pytest.mark.parametrize(
    "output",
    [
        "not json\n",
        "[1, 2]\n",
        json.dumps({"ruleId": "import-python", "file": "a.py"}) + "\n",
        stream_line("import-python", "a.py", 0, {"single": {"M": "os"}}) + "\n",
        stream_line("import-python", "a.py", 0, {"multi": {"NAMES": "a"}}) + "\n",
    ],
)
def test_unparseable_output_returns_failed_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, output: str
) -> None:
    use_fake(monkeypatch, tmp_path, output)
    result = run_astgrep(tmp_path, ["a.py"], SGCONFIG)
    assert result == ToolResult(
        ok=False, stdout="", error="ast-grep: unparseable output"
    )


def test_paths_are_separate_arguments(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    use_fake(monkeypatch, tmp_path, "")
    argv_file = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv_file))
    assert run_astgrep(tmp_path, ["a b.py", "-c.ts"], SGCONFIG) == []
    assert json.loads(argv_file.read_text(encoding="utf-8")) == [
        "scan",
        "-c",
        str(SGCONFIG),
        "--json=stream",
        "--",
        "a b.py",
        "-c.ts",
    ]


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("a.ts", "import { rmSync } from 'node:fs';\nrmSync(home);\n// THE END\n"),
        ("a.tsx", "import { rmSync } from 'node:fs';\nrmSync(home);\n// THE END\n"),
        ("a.py", 'OUT = "state.json"\n# THE END\n'),
        ("a.rs", "pub fn go() {}\nmod m { pub struct S; }\n// THE END\n"),
    ],
)
def test_a_match_does_not_carry_the_whole_file(
    tmp_path: Path, name: str, text: str
) -> None:
    # A rule with a plain `inside: {kind: program}` prints the file once per
    # match, so a large file full of calls took gigabytes to scan.
    (tmp_path / name).write_text(text, encoding="utf-8")
    result = run_tool(
        ASTGREP_ENV,
        ASTGREP_DEFAULT,
        ["scan", "-c", str(SGCONFIG), "--json=stream", "--", name],
        tmp_path,
        120,
    )
    assert result.ok, result.error
    assert result.stdout
    assert "THE END" not in result.stdout


def test_large_scans_run_in_batches_and_keep_every_match(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    names = [f"m{i}.py" for i in range(5)]
    for name in names:
        (tmp_path / name).write_text("import os\n", encoding="utf-8")
    whole = run_astgrep(tmp_path, names, SGCONFIG)
    batches: list[Sequence[str]] = []

    def spy(
        env: str, default: tuple[str, ...], args: Sequence[str], *_rest: object
    ) -> ToolResult:
        batches.append(args[args.index("--") + 1 :])
        return run_tool(env, default, args, tmp_path, 120)

    monkeypatch.setattr("agent_practice_sprawl.readers.astgrep.run_tool", spy)
    monkeypatch.setattr("agent_practice_sprawl.readers.astgrep.BATCH_FILES", 2)
    split = run_astgrep(tmp_path, names, SGCONFIG)
    assert isinstance(whole, list)
    assert isinstance(split, list)
    assert batches == [names[:2], names[2:4], names[4:]]
    assert sorted(map(repr, split)) == sorted(map(repr, whole))


def test_path_batches_respect_the_argument_byte_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(astgrep, "_OTHER_PATH_BYTES", 7)
    monkeypatch.setattr(astgrep, "_WINDOWS_PATH_BYTES", 7)
    assert list(astgrep._path_batches(["abc", "def", "g"])) == [["abc"], ["def", "g"]]


def test_line_separators_inside_source_do_not_break_parsing(tmp_path: Path) -> None:
    text = 'import os\nX = "a\u2028b\u0085c"\nos.remove("a\u2028b")\n'
    (tmp_path / "a.py").write_text(text, encoding="utf-8")
    found = run_astgrep(tmp_path, ["a.py"], SGCONFIG)
    assert isinstance(found, list)
    assert found


def test_no_paths_does_not_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ASTGREP_ENV, "/nonexistent/ast-grep")
    assert run_astgrep(SAMPLE, [], SGCONFIG) == []


def test_parse_matches_shapes() -> None:
    root = Path("/repo")
    text = "\n".join(
        [
            stream_line(
                "import-python",
                "pkg/a.py",
                0,
                {
                    "single": {"M": {"text": "a.b"}},
                    "multi": {
                        "NAMES": [
                            {"text": "("},
                            {"text": "c"},
                            {"text": ","},
                            {"text": "d"},
                            {"text": ")"},
                        ],
                        "secondary": [{"text": "from a.b import c, d"}],
                    },
                    "transformed": {},
                },
            ),
            "",
            stream_line("surface-export-ts", "/repo/web/x.ts", 4),
            stream_line(
                "import-cpp",
                "./n/m.cpp",
                2,
                {"single": {"INCLUDE": {"text": "<x.h>"}}, "transformed": {"M": "x.h"}},
            ),
        ]
    )
    assert parse_matches(text, root) == [
        Match("import-python", "pkg/a.py", 1, {"M": "a.b", "NAMES": "c,d"}),
        Match("surface-export-ts", "web/x.ts", 5, {}),
        Match("import-cpp", "n/m.cpp", 3, {"INCLUDE": "<x.h>", "M": "x.h"}),
    ]


@pytest.mark.parametrize(
    ("offset", "expected"),
    [
        (None, None),
        ({"start": 0}, None),
        ({"end": 2}, None),
        ({"start": True, "end": 2}, None),
        ({"start": 0, "end": False}, None),
        ({"start": "0", "end": 2}, None),
        ({"start": -1, "end": 2}, None),
        ({"start": 3, "end": 2}, None),
        ({"start": 0, "end": 2}, (0, 2)),
    ],
)
def test_parse_byte_range(offset: object, expected: tuple[int, int] | None) -> None:
    span = {"start": {"line": 1}, "end": {"line": 2}}
    if offset is not None:
        span["byteOffset"] = offset
    entry = {"ruleId": "write-fs-ts", "file": "app.ts", "range": span}
    assert parse_matches(json.dumps(entry), Path("/repo")) == [
        Match("write-fs-ts", "app.ts", 2, {}, end_line=3, byte_range=expected)
    ]


@ast_grep_needed
def test_scan_same_line_byte_ranges(
    write_repo: Callable[[dict[str, str]], Path],
) -> None:
    call = 'fs.rmSync("out")'
    text = f"/* é */ {call}; {call};"
    root = write_repo({"a.ts": text})
    hits = [m for m in scan(root) if m.rule == "write-fs-ts"]
    start = len("/* é */ ".encode())
    assert [(m.line, m.end_line, m.captures, m.byte_range) for m in hits] == [
        (1, 1, {"F": "fs.rmSync", "T": '"out"'}, (n, n + len(call)))
        for n in (start, start + len(call) + 2)
    ]
