"""Run the Stop commands the plugin ships, with recorded Codex and Grok events.

The logic tests in ``test_stop_hook`` call ``handle`` directly. These tests
start from the shipped files instead: Codex's ``hooks/codex/hooks.json``, named
by the Codex plugin manifest, and the Grok hook that the plugin's own
``install_grok_hooks.sh`` writes into a scratch home. Each shipped command runs
through ``sh -c`` with a recorded Stop event on stdin, so a wrong path, host
name or quoting error in those files fails here and not in a live session.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

import pytest
from agent_practice_sprawl.jsonshape import is_object

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

PLUGIN: Final = Path(__file__).resolve().parents[1]
FIXTURES: Final = PLUGIN / "tests" / "fixtures"
FAKE_TOOL: Final = f"{sys.executable} {FIXTURES / 'fake_tool.py'}"
MARKER: Final = ".claude/agent-practice-sprawl-gate.local"
REJECTED: Final = "src/app/legacy/shim.py"
AGENT_PRACTICE_SPRAWL_TOML: Final = """\
[growth]
mode = "enforce"
source = ["src/**"]
tests = ["tests/**"]

[[module]]
name = "core"
paths = ["src/app/core/**"]
budget_lines = 200
reason = "The app's one module."

[[rejected]]
name = "legacy-shim"
paths = ["src/app/legacy/**"]
decision = "The owner removed the legacy shim; do not add it back."
"""
SESSION: Final = "01a20b01-5fca-7b22-8057-79705e3a5dc5"
type GitRepo = Callable[[dict[str, str]], Path]


@dataclass(frozen=True)
class Wiring:
    """One host's shipped Stop command and how that host words its Stop event."""

    host: str
    command: str
    env: Mapping[str, str]
    event: Callable[[Path, str, bool], dict[str, object]]


def codex_event(root: Path, _reason: str, active: bool) -> dict[str, object]:
    """A Codex Stop payload shaped like the one recorded in the F6 live test."""
    return {
        "session_id": SESSION,
        "turn_id": "01a20b00-2b1f-7eb2-b94d-b2dfe2255f3c",
        "transcript_path": "/nonexistent/rollout.jsonl",
        "cwd": str(root),
        "hook_event_name": "Stop",
        "model": "gpt-6.2-sol",
        "permission_mode": "default",
        "stop_hook_active": active,
        "last_assistant_message": "Created the shim.",
    }


def grok_event(root: Path, reason: str, active: bool) -> dict[str, object]:
    """A Grok Stop payload, camelCase and snake_case twins, as recorded in F6."""
    return {
        "hookEventName": "stop",
        "sessionId": SESSION,
        "cwd": str(root),
        "workspaceRoot": str(root),
        "transcriptPath": "/nonexistent/updates.jsonl",
        "permissionMode": "bypassPermissions",
        "reason": reason,
        "stopHookActive": active,
        "backgroundTasks": [],
        "sessionCrons": [],
        "hook_event_name": "Stop",
        "session_id": SESSION,
        "transcript_path": "/nonexistent/updates.jsonl",
        "permission_mode": "bypassPermissions",
        "stop_hook_active": active,
    }


@pytest.fixture
def scratch_home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    return home


@pytest.fixture
def host_env(
    tmp_path: Path, scratch_home: Path, monkeypatch: pytest.MonkeyPatch
) -> dict[str, str]:
    """An environment for a shipped command: scratch HOME, fake tools, scratch state."""
    (tmp_path / "lizard.csv").write_text("", encoding="utf-8")
    (tmp_path / "jscpd.json").write_text('{"duplicates": []}', encoding="utf-8")
    for name in ("GRIMP", "DEPCRUISE"):
        monkeypatch.setenv(f"AGENT_PRACTICE_SPRAWL_{name}", "/nonexistent")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(tmp_path / "lizard.csv"))
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_REPORT", str(tmp_path / "jscpd.json"))
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_HOOK_TIMEOUT", raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    env = dict(os.environ)
    for name in ("GROK_HOME", "CODEX_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
        env.pop(name, None)
    env["HOME"] = str(scratch_home)
    env["XDG_STATE_HOME"] = str(tmp_path / "state")
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    return env


@pytest.fixture
def app(git_repo: GitRepo, host_env: dict[str, str]) -> Path:
    """A small committed app with an enforce agent-practice-sprawl.toml, a baseline and the opt-in."""
    root = git_repo(
        {
            "agent-practice-sprawl.toml": AGENT_PRACTICE_SPRAWL_TOML,
            "src/app/__init__.py": "",
            "src/app/core/__init__.py": "VALUE = 1\n",
            "tests/test_core.py": "def test_core() -> None:\n    assert True\n",
        }
    )
    marker = root / MARKER
    marker.parent.mkdir(parents=True)
    marker.write_text("", encoding="utf-8")
    with (root / ".git" / "info" / "exclude").open("a", encoding="utf-8") as fh:
        fh.write(f"{MARKER}\n.agent-practice-sprawl/\n")
    return root


def codex_wiring(env: Mapping[str, str]) -> Wiring:
    """Read the Codex manifest, follow its hooks pointer and take the Stop command."""
    manifest = json.loads((PLUGIN / ".codex-plugin" / "plugin.json").read_text("utf-8"))
    hooks_file = PLUGIN / str(manifest["hooks"])
    assert hooks_file.is_file()
    declared = json.loads(hooks_file.read_text("utf-8"))
    stops = declared["hooks"]["Stop"]
    assert len(stops) == 1
    assert len(stops[0]["hooks"]) == 1
    entry = stops[0]["hooks"][0]
    assert entry["type"] == "command"
    # Codex runs a plugin hook with CLAUDE_PLUGIN_ROOT set to the plugin folder,
    # the variable scripts/validate_marketplace.py also checks for.
    return Wiring(
        "codex",
        str(entry["command"]),
        {**env, "CLAUDE_PLUGIN_ROOT": str(PLUGIN)},
        codex_event,
    )


def _bash() -> str:
    """Return a working bash executable (Git Bash, not the WSL stub, on Windows)."""
    if os.name == "nt":
        for candidate in (
            Path(r"C:\Program Files\Git\bin\bash.exe"),
            Path(r"C:\Program Files\Git\usr\bin\bash.exe"),
        ):
            if candidate.is_file():
                return str(candidate)
        if (sh := shutil.which("sh")) is not None:
            sibling = Path(sh).with_name("bash.exe")
            if sibling.is_file():
                return str(sibling)
    return "bash"


def grok_wiring(env: Mapping[str, str], home: Path) -> Wiring:
    """Run the shipped Grok installer into the scratch home; take the Stop command."""
    done = subprocess.run(
        [_bash(), str(PLUGIN / "hooks" / "grok" / "install_grok_hooks.sh")],
        env=dict(env),
        capture_output=True,
        text=True,
        check=False,
        cwd=home,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    installed = home / ".grok" / "hooks" / "agent-practice-sprawl-gate.json"
    assert installed.is_file()
    written = sorted(p.relative_to(home) for p in home.rglob("*") if p.is_file())
    assert written == [installed.relative_to(home)]
    declared = json.loads(installed.read_text("utf-8"))
    entry = declared["hooks"]["Stop"][0]["hooks"][0]
    assert entry["type"] == "command"
    return Wiring("grok", str(entry["command"]), env, grok_event)


def stop(
    wiring: Wiring, root: Path, reason: str = "end_turn", *, active: bool = False
) -> dict[str, object] | None:
    """Run the shipped command with one recorded Stop event; return its JSON reply."""
    done = subprocess.run(
        ["sh", "-c", wiring.command],
        input=json.dumps(wiring.event(root, reason, active)),
        env=dict(wiring.env),
        capture_output=True,
        text=True,
        check=False,
        cwd=root,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert done.stderr == ""
    if not done.stdout.strip():
        return None
    reply: object = json.loads(done.stdout)
    assert is_object(reply)
    return reply


def add_rejected(root: Path) -> None:
    target = root / REJECTED
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("def old() -> int:\n    return 1\n", encoding="utf-8")


def message(reply: dict[str, object] | None) -> str:
    assert reply is not None
    assert "decision" not in reply
    text = reply["systemMessage"]
    assert isinstance(text, str)
    return text


def run_cases(wiring: Wiring, root: Path) -> None:
    """The cases every host must pass, in the order a session meets them."""
    # The first stop on a new tree runs the check: nothing fails, so the hook
    # sends only the summary, never a block.
    assert message(stop(wiring, root)).startswith("agent-practice-sprawl: 0 fail,")
    assert stop(wiring, root) is None  # case 4: unchanged tree, no reply

    add_rejected(root)  # case 1: a rejected file blocks
    blocked = stop(wiring, root)
    assert blocked is not None
    assert blocked["decision"] == "block"
    reason = blocked["reason"]
    assert isinstance(reason, str)
    assert "FAIL rejected legacy-shim" in reason
    assert REJECTED in reason

    again = message(
        stop(wiring, root, active=True)
    )  # case 2: the same stop is not blocked twice
    assert "1 fail still unresolved after one block" in again

    (root / REJECTED).unlink()  # case 3: the file removed gives the summary
    assert message(stop(wiring, root)).startswith("agent-practice-sprawl: 0 fail")
    assert stop(wiring, root) is None  # case 4 again: still unchanged


def run_regression(wiring: Wiring, root: Path) -> None:
    """Case 6: the identical regression after a pass blocks again."""
    add_rejected(root)
    blocked = stop(wiring, root)
    assert blocked is not None
    assert blocked["decision"] == "block"


def test_codex_shipped_hook_runs_the_recorded_stop_events(
    app: Path, host_env: dict[str, str]
) -> None:
    wiring = codex_wiring(host_env)
    assert "AGENT_PRACTICE_SPRAWL_HOOK_HOST=codex" in wiring.command
    run_cases(wiring, app)
    run_regression(wiring, app)


@pytest.mark.slow
def test_grok_installed_hook_runs_the_recorded_stop_events(
    app: Path, host_env: dict[str, str], scratch_home: Path
) -> None:
    wiring = grok_wiring(host_env, scratch_home)
    assert "AGENT_PRACTICE_SPRAWL_HOOK_HOST=grok" in wiring.command
    run_cases(wiring, app)
    # Case 5: a shutdown Stop with a changed tree is a no-op and remembers nothing.
    add_rejected(app)
    assert stop(wiring, app, "shutdown") is None
    # Case 6: the shutdown left no memory, so the identical regression blocks.
    blocked = stop(wiring, app)
    assert blocked is not None
    assert blocked["decision"] == "block"


RENDERER: Final = (
    PLUGIN / "scripts" / "lib" / "agent_practice_sprawl" / "install_gate.py"
)


def _run_renderer(*args: str) -> subprocess.CompletedProcess[str]:
    """Run the gate renderer as the installer does, without importing it."""
    return subprocess.run(
        [sys.executable, "-I", str(RENDERER), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_replace_root_quotes_only_command_strings(tmp_path: Path) -> None:
    """A space in the root is quoted under command and left raw elsewhere."""
    root = "/opt/my plugin"
    template = tmp_path / "gate.json"
    template.write_text(
        json.dumps(
            {
                "command": "run __PLUGIN_ROOT__/agent-practice-sprawl",
                "note": "see __PLUGIN_ROOT__",
                "hooks": [{"command": "__PLUGIN_ROOT__/x", "n": 1}],
            }
        ),
        encoding="utf-8",
    )
    target = tmp_path / "out.json"
    done = _run_renderer(root, str(template), str(target))
    assert done.returncode == 0, done.stderr
    quoted = shlex.quote(root)
    assert json.loads(target.read_text(encoding="utf-8")) == {
        "command": f"run {quoted}/agent-practice-sprawl",
        "note": f"see {root}",
        "hooks": [{"command": f"{quoted}/x", "n": 1}],
    }


def test_renderer_reports_usage_and_template_failures(tmp_path: Path) -> None:
    """Usage is exit 2. A missing template, bad JSON, or missing target dir is exit 1."""
    usage = _run_renderer()
    assert usage.returncode == 2
    assert "usage:" in usage.stderr
    missing = _run_renderer(
        "/opt/plugin", str(tmp_path / "absent.json"), str(tmp_path / "out.json")
    )
    assert missing.returncode == 1
    assert "missing" in missing.stderr
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    invalid = _run_renderer("/opt/plugin", str(broken), str(tmp_path / "out.json"))
    assert invalid.returncode == 1
    assert "invalid JSON" in invalid.stderr
    template = tmp_path / "gate.json"
    template.write_text("{}", encoding="utf-8")
    blocked = tmp_path / "no-such-dir" / "out.json"
    unwritable = _run_renderer("/opt/plugin", str(template), str(blocked))
    assert unwritable.returncode == 1
    assert "cannot write" in unwritable.stderr


def test_installer_quotes_a_plugin_root_with_a_space(
    tmp_path: Path, host_env: dict[str, str]
) -> None:
    """--plugin-root with a space is quoted in the command and the renderer still runs."""
    root = tmp_path / "my plugin"
    root.mkdir()
    hooks = tmp_path / "hooks"
    done = subprocess.run(
        [
            _bash(),
            str(PLUGIN / "hooks" / "grok" / "install_grok_hooks.sh"),
            "--plugin-root",
            str(root),
            "--hooks-dir",
            str(hooks),
        ],
        env=dict(host_env),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    installed = json.loads(
        (hooks / "agent-practice-sprawl-gate.json").read_text(encoding="utf-8")
    )
    command = installed["hooks"]["Stop"][0]["hooks"][0]["command"]
    assert isinstance(command, str)
    assert shlex.quote(root.as_posix()) in command


def render_language_hook(plugin: str, plugin_root: Path) -> bytes:
    """Substitute ``__PLUGIN_ROOT__`` the way the marketplace installer does.

    That renderer lives in the marketplace, outside this repository. The copy
    here keeps its contract: quote the root only inside a ``command`` string.
    """
    template = plugin_root / "hooks" / "grok" / f"{plugin}-gate.json"
    payload = json.loads(template.read_text(encoding="utf-8"))
    replaced = _substitute_plugin_root(payload, plugin_root.as_posix())
    return (json.dumps(replaced, indent=2, sort_keys=True) + "\n").encode()


def _substitute_plugin_root(
    value: object, plugin_root: str, *, inside_command: bool = False
) -> object:
    """Quote ``plugin_root`` only for strings reached under a command key."""
    if isinstance(value, str):
        replacement = shlex.quote(plugin_root) if inside_command else plugin_root
        return value.replace("__PLUGIN_ROOT__", replacement)
    if isinstance(value, list):
        return [
            _substitute_plugin_root(item, plugin_root, inside_command=inside_command)
            for item in value
        ]
    if isinstance(value, dict):
        return {
            key: _substitute_plugin_root(
                item, plugin_root, inside_command=inside_command or key == "command"
            )
            for key, item in value.items()
        }
    return value


def test_grok_gate_template_and_installer_render_the_same_hook(
    scratch_home: Path, host_env: dict[str, str]
) -> None:
    """The shell installer and the marketplace substitution write the same hook."""
    wiring = grok_wiring(host_env, scratch_home)
    installed = scratch_home / ".grok" / "hooks" / "agent-practice-sprawl-gate.json"
    rendered = render_language_hook("agent-practice-sprawl", PLUGIN)
    assert json.loads(rendered) == json.loads(installed.read_text("utf-8"))
    assert PLUGIN.as_posix() in wiring.command


def test_grok_installer_removes_legacy_sprawl_gate_hook(
    tmp_path: Path, host_env: dict[str, str]
) -> None:
    """Installing the current Grok hook removes any stale legacy sprawl-gate.json."""
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    legacy = hooks / "sprawl-gate.json"
    legacy.write_text('{"hooks": {}}\n', encoding="utf-8")
    sibling = hooks / "peon-bridge.json"
    sibling.write_text('{"hooks": {}}\n', encoding="utf-8")
    done = subprocess.run(
        [
            _bash(),
            str(PLUGIN / "hooks" / "grok" / "install_grok_hooks.sh"),
            "--hooks-dir",
            str(hooks),
        ],
        env=dict(host_env),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert (hooks / "agent-practice-sprawl-gate.json").is_file()
    assert not legacy.exists()
    assert sibling.is_file()
