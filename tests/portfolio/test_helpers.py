"""Tests for helper functions that several repos keep rewriting."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.inspect.architecture import Definition
from agent_practice_sprawl.portfolio.reuse.helper_groups import (
    HelperGroup,
    helper_groups,
    normalize,
)
from agent_practice_sprawl.portfolio.reuse.helper_scan import (
    DEFAULT_IGNORE,
    PURPOSE_SGCONFIG,
    scan_helpers,
)
from agent_practice_sprawl.portfolio.tools.farm import build_farm
from agent_practice_sprawl.portfolio.tools.repos import find_repos
from agent_practice_sprawl.readers.astgrep import ASTGREP_ENV, run_astgrep
from agent_practice_sprawl.readers.matches import Match
from agent_practice_sprawl.readers.tool_result import ToolResult
from test_repos import NOW, cfg, make_repo

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


REPOS = ("alpha", "beta", "gamma")
ATOMIC = "purpose-atomic-write"


def fn(repo: str, name: str, line: int = 3, path: str = "util.py") -> Definition:
    return Definition(repo, path, name, "function", line)


def hit(repo: str, line: int = 3, rule: str = ATOMIC, path: str = "util.py") -> Match:
    """A purpose match; ``path`` is qualified by the repo, as ``scan_helpers`` makes it."""
    return Match(rule, f"{repo}/{path}", line, {})


def group_named(groups: list[HelperGroup], key: str) -> HelperGroup:
    (found,) = [g for g in groups if g.key == key]
    return found


def test_three_repos_atomic_write_confirmed() -> None:
    defs = [fn(r, "write_json_atomic") for r in REPOS]
    groups = helper_groups(defs, [hit(r) for r in REPOS], DEFAULT_IGNORE)
    named = group_named(groups, "writejsonatomic")
    assert named.label == "confirmed"
    assert named.repos == REPOS
    assert named.purposes == (ATOMIC,)
    purpose = group_named(groups, ATOMIC)
    assert purpose.label == "confirmed"
    assert purpose.repos == REPOS


def test_name_group_without_purpose_is_name_only() -> None:
    groups = helper_groups([fn(r, "slugify") for r in REPOS], [], DEFAULT_IGNORE)
    assert [(g.key, g.label) for g in groups] == [("slugify", "name-only")]


def test_purpose_match_attaches_to_the_enclosing_function() -> None:
    defs = [fn(r, "write_it", 3) for r in REPOS] + [fn(r, "later", 20) for r in REPOS]
    groups = helper_groups(defs, [hit(r, 7) for r in REPOS], DEFAULT_IGNORE)
    assert group_named(groups, "writeit").label == "confirmed"
    assert group_named(groups, "later").label == "name-only"


def test_two_repos_are_not_enough() -> None:
    defs = [fn("alpha", "slugify"), fn("beta", "slugify"), fn("beta", "slugify", 9)]
    assert helper_groups(defs, [], DEFAULT_IGNORE) == []


@pytest.mark.parametrize("name", ["main", "run", "load", "Save", "__init__", "set"])
def test_common_name_ignored(name: str) -> None:
    assert helper_groups([fn(r, name) for r in REPOS], [], DEFAULT_IGNORE) == []


def test_methods_and_test_helpers_form_no_group() -> None:
    methods = [Definition(r, "store.py", "read", "method", 3) for r in REPOS]
    tests = [fn(r, "make_repo", 3, "tests/helpers.py") for r in REPOS]
    named = [fn(r, "make_thing", 3, "test_util.py") for r in REPOS]
    prefixed = [fn(r, "test_something_long") for r in REPOS]
    assert helper_groups(methods + tests + named + prefixed, [], DEFAULT_IGNORE) == []


def test_short_names_ignored() -> None:
    assert helper_groups([fn(r, "fmt") for r in REPOS], [], DEFAULT_IGNORE) == []


def test_one_repo_purpose_match_does_not_confirm() -> None:
    defs = [fn(r, "slugify") for r in REPOS]
    (group,) = helper_groups(defs, [hit("alpha", 4, "purpose-json-io")], DEFAULT_IGNORE)
    assert group.label == "name-only"
    assert group.purposes == ()


def test_default_ignore_names() -> None:
    expected = {"main", "run", "load", "save", "init", "setup", "parse", "test"}
    assert expected | {"get", "set"} <= DEFAULT_IGNORE


def test_camel_and_snake_match() -> None:
    assert normalize("writeJsonAtomic") == normalize("write_json_atomic")
    assert normalize("write-json-atomic") == "writejsonatomic"
    assert normalize("readJSON") == normalize("read_json") == "readjson"
    assert normalize("_helper") == normalize("helper") == "helper"
    assert normalize("sha256File") == normalize("sha256_file") == "sha256file"
    defs = [
        fn("alpha", "writeJsonAtomic"),
        fn("beta", "write_json_atomic"),
        fn("gamma", "WriteJsonAtomic"),
    ]
    (group,) = helper_groups(defs, [], DEFAULT_IGNORE)
    assert group.key == "writejsonatomic"
    assert group.repos == REPOS


def test_classes_do_not_count() -> None:
    defs = [Definition(r, "a.py", "Slug", "class", 1) for r in REPOS]
    assert helper_groups(defs, [], DEFAULT_IGNORE) == []


def test_ctags_missing_falls_back_or_reports_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "src"
    for name in REPOS:
        # A distinct file gives each repo its own root commit; equal ones count once.
        files = {"util.py": "def slugify(s):\n    return s\n", f"{name}.py": "x = 1\n"}
        make_repo(root / name, files)
    repos = find_repos(cfg(root), NOW)
    farm = build_farm(repos, tmp_path / "farm")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_SYMBOLS", "ctags")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_CTAGS", str(tmp_path / "no-such-ctags"))
    scan = scan_helpers(farm, tmp_path / "farm")
    assert scan.groups == []
    assert sorted(u.repo for u in scan.unavailable) == list(REPOS)
    assert {u.tool for u in scan.unavailable} == {"symbols"}


@pytest.mark.slow
def test_scan_finds_atomic_write_in_three_repos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_TREE_SITTER")
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_SYMBOLS")
    root = tmp_path / "src"
    for name, fname in zip(
        REPOS, ("write_atomic", "writeAtomic", "save_safely"), strict=True
    ):
        body = (
            "import os\n\n\n"
            f"def {fname}(path, text):\n"
            "    tmp = path + '.tmp'\n"
            "    with open(tmp, 'w') as handle:\n"
            "        handle.write(text)\n"
            "    os.replace(tmp, path)\n"
        )
        make_repo(root / name, {"util.py": body, f"{name}.py": f"n = '{name}'\n"})
    farm = build_farm(find_repos(cfg(root), NOW), tmp_path / "farm")
    scan = scan_helpers(farm, tmp_path / "farm")
    assert scan.unavailable == []
    purpose = group_named(scan.groups, ATOMIC)
    assert purpose.repos == REPOS
    assert purpose.label == "confirmed"


PURPOSE_SAMPLE = """\
import hashlib
import json
import os


def write_atomic(path, text):
    with open(path + '.tmp', 'w') as handle:
        handle.write(text)
    os.replace(path + '.tmp', path)


def read_config(path):
    with open(path) as handle:
        return json.load(handle)


def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as handle:
        while chunk := handle.read(8192):
            h.update(chunk)
    return h.hexdigest()


def digest_modern(handle):
    return hashlib.file_digest(handle, 'sha256')


def plain(text):
    return text.replace('a', 'b')
"""


@pytest.mark.slow
def test_purpose_rules_match_the_function_that_does_the_work(tmp_path: Path) -> None:
    (tmp_path / "sample.py").write_text(PURPOSE_SAMPLE, encoding="utf-8")
    found = run_astgrep(tmp_path, ["sample.py"], PURPOSE_SGCONFIG)
    assert not isinstance(found, ToolResult), found.error
    assert sorted((m.rule, m.line) for m in found) == [
        ("purpose-atomic-write", 6),
        ("purpose-file-hash", 17),
        ("purpose-json-io", 12),
    ]


NESTED = """\
import json


def outer(path):
    def inner():
        with open(path) as handle:
            return json.load(handle)
    return inner
"""


@pytest.mark.slow
def test_purpose_rule_ignores_a_nested_function_body(tmp_path: Path) -> None:
    (tmp_path / "nested.py").write_text(NESTED, encoding="utf-8")
    found = run_astgrep(tmp_path, ["nested.py"], PURPOSE_SGCONFIG)
    assert not isinstance(found, ToolResult), found.error
    assert [(m.rule, m.line) for m in found] == [("purpose-json-io", 5)]


ATOMIC_BODY = """\
def {name}(path, text):
    tmp = path + '.tmp'
    with open(tmp, 'w') as handle:
        handle.write(text)
    os.replace(tmp, path)
"""
ATOMIC_JSON_BODY = """\
def {name}(path, data):
    fd, tmp = tempfile.mkstemp()
    with open(fd, 'w') as handle:
        json.dump(data, handle)
    os.replace(tmp, path)
"""
READ_JSON = {
    "alpha": "def read_json(path):\n    return json.loads(path.read_text())\n",
    "beta": "def readJson(path):\n    with open(path) as h:\n        return json.load(h)\n",
    "gamma": "def read_json(path):\n    return json.loads(Path(path).read_text())\n",
}
HASH_CHUNKED = """\
def {name}(path):
    h = hashlib.sha256()
    with open(path, 'rb') as handle:
        while chunk := handle.read(8192):
            h.update(chunk)
    return h.hexdigest()
"""
HASH_READ = """\
def {name}(path):
    with open(path, 'rb') as handle:
        return hashlib.sha256(handle.read()).hexdigest()
"""


@pytest.mark.slow
def test_scan_confirms_the_real_variants(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_TREE_SITTER")
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_SYMBOLS")
    head = "import hashlib\nimport json\nimport os\nimport tempfile\n\n\n"
    util = {
        "alpha": ATOMIC_BODY.format(name="atomic_write")
        + "\n\n"
        + HASH_CHUNKED.format(name="sha256_file"),
        "beta": ATOMIC_BODY.format(name="write_atomic")
        + "\n\n"
        + HASH_READ.format(name="file_sha256"),
        "gamma": ATOMIC_JSON_BODY.format(name="atomic_json")
        + "\n\n"
        + HASH_CHUNKED.format(name="sha256_file"),
    }
    root = tmp_path / "src"
    for name in REPOS:
        files = {"util.py": head + util[name] + "\n\n" + READ_JSON[name]}
        files[f"{name}.py"] = f"n = '{name}'\n"
        make_repo(root / name, files)
    farm = build_farm(find_repos(cfg(root), NOW), tmp_path / "farm")
    scan = scan_helpers(farm, tmp_path / "farm")
    assert scan.unavailable == []
    for rule in (ATOMIC, "purpose-json-io", "purpose-file-hash"):
        assert group_named(scan.groups, rule).repos == REPOS
    # readJson and read_json share a normalized name, and json.load* confirms it.
    assert group_named(scan.groups, "readjson").label == "confirmed"
    assert "sha256file" not in {g.key for g in scan.groups}  # only two repos
