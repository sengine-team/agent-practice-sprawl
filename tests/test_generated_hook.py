"""The PreToolUse hook that denies hand edits to the generated rule files.

The logic tests call ``rulesguard.hook.guard_reply`` directly. The wiring tests run the
command each host's shipped hook file names, through ``sh -c``, with a
recorded tool event on stdin.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Final

import pytest
from agent_practice_sprawl.jsonshape import is_list, is_object
from agent_practice_sprawl.rulesguard import hook as rulesguard

if TYPE_CHECKING:
    from collections.abc import Mapping

PLUGIN: Final = Path(__file__).resolve().parents[1]
MARKER: Final = ".claude/agent-practice-sprawl-gate.local"
RULE: Final = ".agent-practice-sprawl/rules/importlinter.ini"
DENIED: Final = (
    f"{RULE} is generated from agent-practice-sprawl.toml; change the charter and run "
    "agent-practice-sprawl rules generate"
)
type Event = dict[str, object]


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A folder with the opt-in marker and one generated rule file."""
    root = tmp_path / "repo"
    (root / ".claude").mkdir(parents=True)
    (root / MARKER).write_text("", encoding="utf-8")
    (root / ".agent-practice-sprawl/rules").mkdir(parents=True)
    (root / RULE).write_text("# Generated\n", encoding="utf-8")
    return root


def tool(root: Path, name: str, tool_input: Mapping[str, object]) -> Event:
    """A Claude PreToolUse payload."""
    return {
        "hook_event_name": "PreToolUse",
        "cwd": str(root),
        "tool_name": name,
        "tool_input": dict(tool_input),
    }


def reason(out: str, host: str = "claude") -> str:
    """The deny reason in a hook reply, or "" when the reply allows."""
    if not out:
        return ""
    data: object = json.loads(out)
    assert is_object(data)
    if host == "grok":
        assert data["decision"] == "deny"
        text = data["reason"]
    else:
        specific = data["hookSpecificOutput"]
        assert is_object(specific)
        assert specific["permissionDecision"] == "deny"
        assert specific["hookEventName"] == "PreToolUse"
        text = specific["permissionDecisionReason"]
    assert isinstance(text, str)
    return text


@pytest.mark.parametrize(
    ("name", "key", "path"),
    [
        ("Edit", "file_path", RULE),
        ("Write", "file_path", "REPO/" + RULE),
        ("MultiEdit", "file_path", RULE),
        ("NotebookEdit", "notebook_path", RULE),
        ("Edit", "file_path", "sub/../" + RULE),
    ],
)
def test_edit_under_sprawl_rules_denied(
    repo: Path, name: str, key: str, path: str
) -> None:
    given = path.replace("REPO", str(repo))
    out = rulesguard.guard_reply(tool(repo, name, {key: given}), "claude")
    assert reason(out) == DENIED


def test_edit_of_a_nested_rule_file_names_its_path(repo: Path) -> None:
    event = tool(
        repo, "Write", {"file_path": ".agent-practice-sprawl/rules/deny/app.toml"}
    )
    assert reason(rulesguard.guard_reply(event, "claude")).startswith(
        ".agent-practice-sprawl/rules/deny/app.toml is generated"
    )


@pytest.mark.parametrize(
    "path",
    [
        "src/app.py",
        ".agent-practice-sprawl/baseline.json",
        ".agent-practice-sprawl/rulesx/a.ini",
        "docs/.agent-practice-sprawl-rules.md",
        "",
    ],
)
def test_other_paths_allowed(repo: Path, path: str) -> None:
    out = rulesguard.guard_reply(tool(repo, "Edit", {"file_path": path}), "claude")
    assert out == ""


def test_read_of_a_rule_file_allowed(repo: Path) -> None:
    out = rulesguard.guard_reply(tool(repo, "Read", {"file_path": RULE}), "claude")
    assert out == ""


def test_no_marker_silent(repo: Path) -> None:
    (repo / MARKER).unlink()
    assert (
        rulesguard.guard_reply(tool(repo, "Edit", {"file_path": RULE}), "claude") == ""
    )
    bash = tool(repo, "Bash", {"command": f"cat > {RULE}"})
    assert rulesguard.guard_reply(bash, "claude") == ""


def test_the_marker_of_the_edited_file_counts(repo: Path, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    event = tool(elsewhere, "Edit", {"file_path": str(repo / RULE)})
    assert reason(rulesguard.guard_reply(event, "claude")) == DENIED


@pytest.mark.parametrize(
    "command",
    [
        "cat > .agent-practice-sprawl/rules/x",
        "echo a >> .agent-practice-sprawl/rules/x",
        "printf a >.agent-practice-sprawl/rules/x",
        "echo a 2> '.agent-practice-sprawl/rules/x'",
        "echo a &> .agent-practice-sprawl/rules/x",
        "echo a | tee .agent-practice-sprawl/rules/x",
        "echo a | tee -a out.txt .agent-practice-sprawl/rules/x > /dev/null",
        "true && echo a >| .agent-practice-sprawl/rules/x",
    ],
)
def test_bash_redirect_to_rules_denied(repo: Path, command: str) -> None:
    out = rulesguard.guard_reply(tool(repo, "Bash", {"command": command}), "claude")
    assert reason(out) == DENIED.replace(RULE, ".agent-practice-sprawl/rules/x")


@pytest.mark.parametrize(
    "command",
    [
        "cat .agent-practice-sprawl/rules/importlinter.ini",
        "cat .agent-practice-sprawl/rules/importlinter.ini > /tmp/copy",
        "echo a | tee out.txt",
        "uv run agent-practice-sprawl rules generate",
        "grep -n x .agent-practice-sprawl/rules/x 2>/dev/null",
        "echo 'unbalanced",
    ],
)
def test_bash_that_only_reads_rules_allowed(repo: Path, command: str) -> None:
    out = rulesguard.guard_reply(tool(repo, "Bash", {"command": command}), "claude")
    assert out == ""


def test_codex_apply_patch_into_rules_denied(repo: Path) -> None:
    patch = (
        "*** Begin Patch\n*** Update File: src/a.py\n@@\n-a\n+b\n"
        f"*** Update File: {RULE}\n@@\n-x\n+y\n*** End Patch\n"
    )
    event = tool(repo, "apply_patch", {"command": patch})
    assert reason(rulesguard.guard_reply(event, "codex"), "codex") == DENIED


def test_codex_apply_patch_elsewhere_allowed(repo: Path) -> None:
    patch = "*** Begin Patch\n*** Add File: src/b.py\n+x\n*** End Patch\n"
    event = tool(repo, "apply_patch", {"command": patch})
    assert rulesguard.guard_reply(event, "codex") == ""


@pytest.mark.parametrize(
    ("name", "tool_input"),
    [
        ("write", {"target_file": RULE, "content": "x"}),
        ("search_replace", {"file_path": RULE}),
        ("run_terminal_command", {"command": f"cat > {RULE}"}),
    ],
)
def test_grok_tools_denied_in_grok_words(
    repo: Path, name: str, tool_input: Mapping[str, object]
) -> None:
    event: Event = {
        "hookEventName": "preToolUse",
        "cwd": str(repo),
        "toolName": name,
        "toolInput": dict(tool_input),
    }
    assert reason(rulesguard.guard_reply(event, "grok"), "grok") == DENIED


def test_bad_input_allows(repo: Path) -> None:
    assert rulesguard.guard_reply({"cwd": str(repo), "tool_input": "x"}, "claude") == ""
    assert rulesguard.guard_reply({}, "claude") == ""


def _entry(stdin: str, env: Mapping[str, str]) -> subprocess.CompletedProcess[str]:
    script = PLUGIN / "hooks" / "common" / "generated_hook.py"
    return subprocess.run(
        [sys.executable, "-I", str(script)],
        input=stdin,
        capture_output=True,
        text=True,
        env=dict(env),
        check=False,
    )


def test_an_internal_error_allows_and_logs(
    repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_event: Mapping[str, object], _host: str) -> str:
        raise RuntimeError("boom")

    monkeypatch.setattr(rulesguard, "guard_reply", broken)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(sys, "stdin", _Stdin(json.dumps(tool(repo, "Edit", {}))))
    assert rulesguard.main() == 0
    log = tmp_path / "state" / "agent-practice-sprawl" / "hook-errors.log"
    assert "RuntimeError: boom" in log.read_text(encoding="utf-8")


def test_entry_file_denies_under_python_dash_i(repo: Path, tmp_path: Path) -> None:
    env = {**os.environ, "XDG_STATE_HOME": str(tmp_path / "state")}
    event = json.dumps(tool(repo, "Edit", {"file_path": RULE}))
    done = _entry(event, env)
    assert done.returncode == 0, done.stderr
    assert reason(done.stdout.strip()) == DENIED
    garbage = _entry("not json", env)
    assert (garbage.returncode, garbage.stdout) == (0, "")


class _Bytes:
    def __init__(self, text: str) -> None:
        self.data: bytes = text.encode()

    def read(self) -> bytes:
        return self.data


class _Stdin:
    def __init__(self, text: str) -> None:
        self.buffer: _Bytes = _Bytes(text)


def _pre_tool_use(path: Path) -> list[tuple[str, str]]:
    """Each PreToolUse (matcher, command) pair in a shipped hook file."""
    data: object = json.loads(path.read_text(encoding="utf-8"))
    assert is_object(data)
    hooks = data["hooks"]
    assert is_object(hooks)
    groups = hooks["PreToolUse"]
    assert is_list(groups)
    found: list[tuple[str, str]] = []
    for group in groups:
        assert is_object(group)
        handlers = group["hooks"]
        assert is_list(handlers)
        for handler in handlers:
            assert is_object(handler)
            matcher, command = group["matcher"], handler["command"]
            assert isinstance(matcher, str)
            assert isinstance(command, str)
            found.append((matcher, command))
    return found


@pytest.mark.parametrize(
    ("host", "file", "write_tool", "key"),
    [
        ("claude", "hooks.json", "Write", "file_path"),
        ("codex", "codex/hooks.json", "apply_patch", "command"),
        ("grok", "grok/agent-practice-sprawl-gate.json", "write", "target_file"),
    ],
)
def test_each_host_ships_the_deny(
    repo: Path, tmp_path: Path, host: str, file: str, write_tool: str, key: str
) -> None:
    [(matcher, command)] = _pre_tool_use(PLUGIN / "hooks" / file)
    assert write_tool in matcher.split("|")
    root = shlex.quote(str(PLUGIN))
    command = command.replace("__PLUGIN_ROOT__", root)
    env = {
        **os.environ,
        "CLAUDE_PLUGIN_ROOT": str(PLUGIN),
        "XDG_STATE_HOME": str(tmp_path / "state"),
    }
    value = f"*** Begin Patch\n*** Add File: {RULE}\n+x\n" if key == "command" else RULE
    event = tool(repo, write_tool, {key: value})
    done = subprocess.run(
        ["sh", "-c", command],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert reason(done.stdout.strip(), host) == DENIED


@pytest.mark.parametrize(
    ("link", "target", "given"),
    [
        ("rules.ini", RULE, "rules.ini"),
        ("alias", ".agent-practice-sprawl/rules", "alias/importlinter.ini"),
        ("alias", ".agent-practice-sprawl/rules", "REPO/alias/importlinter.ini"),
    ],
)
def test_symlink_into_rules_denied(
    repo: Path, link: str, target: str, given: str
) -> None:
    (repo / link).symlink_to(repo / target)
    path = given.replace("REPO", str(repo))
    out = rulesguard.guard_reply(tool(repo, "Edit", {"file_path": path}), "claude")
    assert reason(out) == DENIED


def test_unlexable_heredoc_into_rules_denied(repo: Path) -> None:
    command = "cat > .agent-practice-sprawl/rules/x <<'EOF'\nit's generated\nEOF"
    out = rulesguard.guard_reply(tool(repo, "Bash", {"command": command}), "claude")
    assert reason(out) == DENIED.replace(RULE, ".agent-practice-sprawl/rules/x")


def test_undecodable_input_is_silent(tmp_path: Path) -> None:
    script = PLUGIN / "hooks" / "common" / "generated_hook.py"
    state = tmp_path / "state"
    done = subprocess.run(
        [sys.executable, "-I", str(script)],
        input=b'{"cwd": "\xff\xfe"}',
        capture_output=True,
        env={**os.environ, "XDG_STATE_HOME": str(state)},
        check=False,
    )
    assert (done.returncode, done.stdout, done.stderr) == (0, b"", b"")
    assert not (state / "agent-practice-sprawl" / "hook-errors.log").exists()
