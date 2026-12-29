from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.readers.functions import FunctionMetric
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.readers.tools import run_tool
from agent_practice_sprawl.smells.catalogue import load_catalogue
from agent_practice_sprawl.smells.eslint_config import (
    PINS,
    PINS_PLACEHOLDER,
    PLACEHOLDER,
    TEMPLATE,
)
from agent_practice_sprawl.smells.typescript import ts_smells

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.smells.entries import Smell

PLUGIN = Path(__file__).resolve().parents[2]
CATALOGUE = PLUGIN / "rules" / "smells" / "catalogue.toml"
FIXTURES = Path(__file__).parents[1] / "fixtures"
SAMPLE = FIXTURES / "smells_ts_sample"
FAKE = FIXTURES / "fake_smell_tool.py"
FILES = ["a.ts", "b.ts"]
FUNCS = [
    FunctionMetric("a.ts", "swallow", 2, 4, 1, 5),
    FunctionMetric("a.ts", "many", 1, 2, 9, 11),
    FunctionMetric("a.ts", "tangled", 8, 14, 13, 28),
    FunctionMetric("b.ts", "two", 1, 3, 1, 4),
]


def catalogue(config: str = "[growth]\n") -> dict[str, Smell]:
    return load_catalogue(CATALOGUE, parse_config(config))


def command(stdout: Path | None, code: int = 1) -> str:
    return f"{sys.executable} {FAKE} {stdout or '-'} - {code}"


def use_fake(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, report: Path | None = None
) -> None:
    for name in FILES:
        shutil.copyfile(SAMPLE / name, tmp_path / name)
    recorded = tmp_path / "eslint.json"
    recorded.write_text(
        (report or FIXTURES / "eslint-smells.json")
        .read_text(encoding="utf-8")
        .replace("/sample-root", tmp_path.resolve().as_posix()),
        encoding="utf-8",
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ESLINT", command(recorded))


def run(
    tmp_path: Path, cat: dict[str, Smell] | None = None, **kwargs: Sequence[str]
) -> dict[str, dict[str, int]]:
    result = ts_smells(tmp_path, FILES, cat or catalogue(), FUNCS, **kwargs)
    assert not isinstance(result, ToolResult), result.error
    return result


def test_empty_catch_is_swallowed_exception(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    assert run(tmp_path)["smell-swallowed-exception"] == {"a.ts::swallow": 1}


def test_cognitive_rule_maps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use_fake(monkeypatch, tmp_path)
    result = run(tmp_path)
    assert result["smell-cognitive-complexity"] == {"a.ts::tangled": 1}
    assert "smell-deep-nesting" not in result
    assert "smell-too-many-parameters" not in result
    assert result["smell-commented-out-code"] == {
        "a.ts::<module>": 1,
        "b.ts::two": 1,
    }


def test_unmapped_rule_id_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fixture still holds max-params and max-depth messages, which no
    smell claims since ruling 1b-U; they must not count anywhere."""
    use_fake(monkeypatch, tmp_path)
    result = run(tmp_path)
    places = sorted(
        (section, ident) for section, ids in result.items() for ident in ids
    )
    assert places == [
        ("smell-cognitive-complexity", "a.ts::tangled"),
        ("smell-commented-out-code", "a.ts::<module>"),
        ("smell-commented-out-code", "b.ts::two"),
        ("smell-swallowed-exception", "a.ts::swallow"),
    ]


def test_thresholds_are_written_from_the_catalogue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    written = tmp_path / "config.mjs"
    monkeypatch.setenv("FAKE_TOOL_CONFIG", str(written))
    cat = catalogue("[smells.cognitive-complexity]\nthreshold = 9\n")
    run(tmp_path, cat)
    text = written.read_text(encoding="utf-8")
    assert '"sonarjs/cognitive-complexity": ["error", 9]' in text
    assert "max-params" not in text
    assert "max-depth" not in text
    assert '"no-empty": ["error", {"allowEmptyCatch": false}]' in text
    assert "no-warning-comments" not in text


def test_off_smell_is_not_in_the_config_or_the_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    written = tmp_path / "config.mjs"
    monkeypatch.setenv("FAKE_TOOL_CONFIG", str(written))
    result = run(
        tmp_path, catalogue("[smells.cognitive-complexity]\nseverity = 'off'\n")
    )
    assert "smell-cognitive-complexity" not in result
    assert "cognitive-complexity" not in written.read_text(encoding="utf-8")
    assert "smell-swallowed-exception" in result


def test_all_eslint_smells_off_does_not_run_eslint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ESLINT", str(tmp_path / "no-such-eslint"))
    off = "".join(
        f"[smells.{name}]\nseverity = 'off'\n"
        for name in (
            "swallowed-exception",
            "commented-out-code",
            "cognitive-complexity",
        )
    )
    assert run(tmp_path, catalogue(off)) == {}


def test_comment_smells_drop_test_files_but_swallowed_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    result = run(tmp_path, test_files=["./a.ts"])
    assert result["smell-commented-out-code"] == {"b.ts::two": 1}
    assert result["smell-swallowed-exception"] == {"a.ts::swallow": 1}


def test_two_rules_on_one_line_count_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    doubled = tmp_path / "doubled.json"
    messages = [
        {"ruleId": "no-empty", "line": 4},
        {"ruleId": "no-empty", "line": 4},
    ]
    doubled.write_text(
        json.dumps([{"filePath": str(tmp_path / "a.ts"), "messages": messages}])
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ESLINT", command(doubled))
    assert run(tmp_path)["smell-swallowed-exception"] == {"a.ts::swallow": 1}


def test_command_ignores_inline_comments_and_repo_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    argv = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    run(tmp_path)
    args: list[str] = json.loads(argv.read_text(encoding="utf-8"))
    assert {"--no-inline-config", "--no-config-lookup"} <= set(args)
    assert args[args.index("-f") + 1] == "json"
    assert args[args.index("-c") + 1].endswith("eslint.config.mjs")
    assert args[-2:] == FILES


def test_config_directory_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    argv = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    run(tmp_path)
    args: list[str] = json.loads(argv.read_text(encoding="utf-8"))
    assert not Path(args[args.index("-c") + 1]).parent.exists()


def test_javascript_and_other_files_are_filtered_by_extension(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    argv = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    for name in ("c.js", "d.tsx", "e.mjs", "notes.md", "f.py"):
        (tmp_path / name).write_text("", encoding="utf-8")
    names = ["c.js", "d.tsx", "e.mjs", "notes.md", "f.py"]
    result = ts_smells(tmp_path, names, catalogue(), FUNCS)
    assert not isinstance(result, ToolResult)
    args: list[str] = json.loads(argv.read_text(encoding="utf-8"))
    assert args[-3:] == ["c.js", "d.tsx", "e.mjs"]


def test_node_modules_files_are_not_sent_to_eslint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    argv = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_TOOL_ARGV", str(argv))
    vendored = tmp_path / "pkg" / "node_modules" / "dep" / "index.ts"
    vendored.parent.mkdir(parents=True)
    vendored.write_text("", encoding="utf-8")
    names = [*FILES, "pkg/node_modules/dep/index.ts"]
    result = ts_smells(tmp_path, names, catalogue(), FUNCS)
    assert not isinstance(result, ToolResult), result.error
    args: list[str] = json.loads(argv.read_text(encoding="utf-8"))
    assert args[-2:] == FILES
    assert "--no-warn-ignored" in args


def test_pins_are_injected_into_the_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    written = tmp_path / "config.mjs"
    monkeypatch.setenv("FAKE_TOOL_CONFIG", str(written))
    run(tmp_path)
    text = written.read_text(encoding="utf-8")
    assert '"eslint-plugin-sonarjs": "4.2.2"' in text
    assert '"typescript-eslint": "8.73.0"' in text
    assert '"eslint": "10.15.0"' in text
    assert "__PINS__" not in text


def test_no_ts_files_runs_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ESLINT", str(tmp_path / "no-such-eslint"))
    result = ts_smells(tmp_path, ["notes.md"], catalogue(), [])
    assert isinstance(result, dict)
    assert result
    assert all(not section for section in result.values())


def test_fatal_parse_error_fails_naming_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    broken = tmp_path / "broken.json"
    message = {"ruleId": None, "fatal": True, "line": 2, "message": "Parsing error"}
    broken.write_text(
        json.dumps([{"filePath": str(tmp_path / "b.ts"), "messages": [message]}])
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ESLINT", command(broken))
    result = ts_smells(tmp_path, FILES, catalogue(), FUNCS)
    assert isinstance(result, ToolResult)
    assert result.error == "eslint: cannot parse b.ts"


def test_ignored_file_fails_rather_than_dropping_its_smells(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    ignored = tmp_path / "ignored.json"
    message = {"ruleId": None, "severity": 1, "message": "File ignored"}
    ignored.write_text(
        json.dumps([{"filePath": str(tmp_path / "a.ts"), "messages": [message]}])
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ESLINT", command(ignored))
    result = ts_smells(tmp_path, FILES, catalogue(), FUNCS)
    assert isinstance(result, ToolResult)
    assert result.error == "eslint: could not check a.ts"


def test_eslint_unavailable_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ESLINT", str(tmp_path / "no-such-eslint"))
    result = ts_smells(tmp_path, FILES, catalogue(), FUNCS)
    assert isinstance(result, ToolResult)
    assert "not found" in result.error


def test_eslint_crash_exit_is_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ESLINT", command(None, 2))
    result = ts_smells(tmp_path, FILES, catalogue(), FUNCS)
    assert isinstance(result, ToolResult)
    assert "exit 2" in result.error


def test_garbage_output_is_unparseable_not_a_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    bad = tmp_path / "bad.json"
    for text in ("not json", "{}", "[1]", '[{"filePath": 3}]'):
        bad.write_text(text, encoding="utf-8")
        monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ESLINT", command(bad))
        result = ts_smells(tmp_path, FILES, catalogue(), FUNCS)
        assert isinstance(result, ToolResult), text
        assert result.error == "eslint: unparseable output", text


def test_listed_file_that_does_not_exist_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_fake(monkeypatch, tmp_path)
    (tmp_path / "b.ts").unlink()
    result = ts_smells(tmp_path, FILES, catalogue(), FUNCS)
    assert isinstance(result, ToolResult)
    assert "not found: b.ts" in result.error


@pytest.mark.slow
@pytest.mark.timeout(240)
@pytest.mark.skipif(shutil.which("npx") is None, reason="npx is not on PATH")
def test_no_node_modules_still_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_ESLINT", raising=False)
    root = tmp_path / "repo"
    shutil.copytree(SAMPLE, root)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    assert not (root / "node_modules").exists()
    result = ts_smells(root, FILES, catalogue(), FUNCS)
    assert not isinstance(result, ToolResult), result.error
    assert result["smell-swallowed-exception"] == {"a.ts::swallow": 1}
    assert result["smell-cognitive-complexity"] == {"a.ts::tangled": 1}
    assert "smell-deep-nesting" not in result
    assert "smell-too-many-parameters" not in result
    assert result["smell-commented-out-code"] == {"a.ts::<module>": 1, "b.ts::two": 1}
    print("slow real-eslint test ran")
    assert not (root / "node_modules").exists()
    assert sorted(path.name for path in root.iterdir() if path.is_file()) == FILES


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("node") is None, reason="node is not on PATH")
def test_missing_pinned_install_gives_a_readable_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "eslint.config.mjs"
    text = TEMPLATE.read_text(encoding="utf-8")
    config.write_text(
        text.replace(PLACEHOLDER, "{}").replace(PINS_PLACEHOLDER, json.dumps(PINS)),
        encoding="utf-8",
    )
    node = shutil.which("node")
    assert node is not None
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_NODE", raising=False)
    result = run_tool(
        "AGENT_PRACTICE_SPRAWL_NODE", (node,), [str(config)], tmp_path, 30.0
    )
    assert not result.ok
    assert "pinned versions" in result.error
    assert "Node.js v" not in result.error
