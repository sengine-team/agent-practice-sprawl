from __future__ import annotations

import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.cli import main as cli_main
from agent_practice_sprawl.diffsize import (
    budget as diffsize,
    scratch,
    since_pass,
)
from agent_practice_sprawl.findings import Finding
from agent_practice_sprawl.hook import entry, report, running
from agent_practice_sprawl.hook.entry import handle
from agent_practice_sprawl.hook.state import state_dir
from agent_practice_sprawl.init.scaffold import snippets

if TYPE_CHECKING:
    from collections.abc import Callable

PLUGIN = Path(__file__).resolve().parents[1]
FAKE_TOOL = f"{sys.executable} {PLUGIN / 'tests' / 'fixtures' / 'fake_tool.py'}"
MARKER = ".claude/agent-practice-sprawl-gate.local"
type GitRepo = Callable[[dict[str, str]], Path]


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _lizard_row(name: str, ccn: int) -> str:
    path = "src/a.py"
    return (
        f'10,{ccn},50,1,10,"{name}@1-10@{path}","{path}","{name}","{name}( x )",1,10\n'
    )


@pytest.fixture(autouse=True)
def tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fake lizard and jscpd, other tools missing, and state kept under tmp_path."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_HOOK_TIMEOUT", raising=False)
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT", raising=False)
    monkeypatch.delenv("AGENT_PRACTICE_SPRAWL_APPROVAL_ROOT", raising=False)
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_LIZARD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_OUTPUT", str(tmp_path / "lizard.csv"))
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_JSCPD", FAKE_TOOL)
    monkeypatch.setenv("FAKE_TOOL_REPORT", str(tmp_path / "jscpd.json"))
    (tmp_path / "jscpd.json").write_text('{"duplicates": []}', encoding="utf-8")
    for name in ("GRIMP", "DEPCRUISE"):
        monkeypatch.setenv(f"AGENT_PRACTICE_SPRAWL_{name}", "/nonexistent")
    (tmp_path / "lizard.csv").write_text("", encoding="utf-8")


def set_functions(tmp_path: Path, **ccns: int) -> None:
    rows = "".join(_lizard_row(n, c) for n, c in ccns.items())
    (tmp_path / "lizard.csv").write_text(rows, encoding="utf-8")


def opt_in(root: Path) -> None:
    marker = root / MARKER
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("", encoding="utf-8")
    with (root / ".git" / "info" / "exclude").open("a", encoding="utf-8") as fh:
        fh.write(f"{MARKER}\n")


@pytest.fixture
def repo(git_repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> Path:
    """A committed repo with agent-practice-sprawl.toml, a baseline and the opt-in marker."""
    root = git_repo(
        {"src/a.py": "x = 1\n" * 10, "top.py": "y = 2\n" * 3, "AGENTS.md": "# a\n"}
    )
    assert cli_main(["init", "--root", str(root)]) == 0
    _ = capsys.readouterr()
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "growth")
    opt_in(root)
    return root


def enforce(root: Path) -> None:
    path = root / "agent-practice-sprawl.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace('"observe"', '"enforce"'),
        encoding="utf-8",
    )
    _git(root, "commit", "-q", "-am", "enforce")


def run(root: Path, *, host: str = "claude") -> tuple[int, dict[str, object] | None]:
    code, out = handle({"cwd": str(root)}, host, time.time())
    return code, (json.loads(out) if out else None)


def reports(root: Path) -> list[dict[str, object]]:
    path = state_dir(root) / "reports.jsonl"
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def test_outside_a_repo_is_silent(tmp_path: Path) -> None:
    lone = tmp_path / "lone"
    lone.mkdir()
    assert handle({"cwd": str(lone)}, "claude", time.time()) == (0, "")


def test_no_marker_is_silent(git_repo: GitRepo) -> None:
    root = git_repo({"a.py": "x = 1\n"})
    assert handle({"cwd": str(root)}, "claude", time.time()) == (0, "")
    assert reports(root) == []


def test_tracked_marker_refused(git_repo: GitRepo) -> None:
    root = git_repo({MARKER: "", "a.py": "x = 1\n"})
    code, out = run(root)
    assert code == 0
    assert out == {
        "systemMessage": "agent-practice-sprawl: refusing tracked opt-in marker"
    }
    assert reports(root) == []


def test_unchanged_tree_and_approval_context_skip_second_run(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, first = run(repo)
    assert code == 0
    assert first is not None
    assert run(repo) == (0, None)
    assert len(reports(repo)) == 1
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT", "redesign:src=example")
    assert run(repo)[0] == 0
    assert len(reports(repo)) == 2


def test_observe_prints_system_message_never_blocks(repo: Path, tmp_path: Path) -> None:
    set_functions(tmp_path, big=20)
    code, out = run(repo)
    assert code == 0
    assert out is not None
    assert "decision" not in out
    message = out["systemMessage"]
    assert isinstance(message, str)
    assert message.startswith("agent-practice-sprawl: 1 fail, ")
    assert str(state_dir(repo) / "reports.jsonl") in message
    [line] = reports(repo)
    assert line["result"] == "findings"
    assert line["host"] == "claude"
    counts = line["counts"]
    assert isinstance(counts, dict)
    assert counts["fail"] == 1
    assert isinstance(line["tree_hash"], str)
    assert isinstance(line["timestamp"], str)
    findings = line["findings"]
    assert isinstance(findings, list)
    assert {"kind": "functions", "identity": "src/a.py::big"}.items() <= findings[
        0
    ].items()


def test_config_change_warnings_listed_in_message(repo: Path) -> None:
    path = repo / "agent-practice-sprawl.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            'mode = "observe"\n', 'mode = "observe"\ncyclomatic_limit = 99\n'
        ),
        encoding="utf-8",
    )
    _, out = run(repo)
    assert out is not None
    message = out["systemMessage"]
    assert isinstance(message, str)
    assert "config-change" in message
    assert "cyclomatic_limit" in message


def test_config_change_lines_capped_at_ten(repo: Path) -> None:
    path = repo / "agent-practice-sprawl.toml"
    extra = "".join(f'\n[sections.s{i:02}]\nseverity = "warn"\n' for i in range(13))
    path.write_text(path.read_text(encoding="utf-8") + extra, encoding="utf-8")
    _, out = run(repo)
    assert out is not None
    message = out["systemMessage"]
    assert isinstance(message, str)
    lines = message.splitlines()
    shown = [line for line in lines if line.startswith("config-change ")]
    assert len(shown) == 10
    assert "sections.s09.severity" in message
    assert "sections.s10.severity" not in message
    assert lines[-1] == "and 3 more config-change warnings"


def test_block_reason_lists_fails_only_with_warn_count(
    repo: Path, tmp_path: Path
) -> None:
    enforce(repo)
    set_functions(tmp_path, big=20)
    (repo / "agent-practice-sprawl.toml").write_text(
        (repo / "agent-practice-sprawl.toml").read_text(encoding="utf-8")
        + "\n# edited\n"
        '[sections.smells]\nseverity = "warn"\n',
        encoding="utf-8",
    )
    _, out = run(repo)
    assert out is not None
    reason = out["reason"]
    assert isinstance(reason, str)
    counts = reports(repo)[0]["counts"]
    assert isinstance(counts, dict)
    warns = counts["warn"]
    assert isinstance(warns, int)
    assert warns >= 1
    assert "FAIL functions src/a.py::big" in reason
    assert "WARN" not in reason
    assert "config-change" not in reason
    assert f"1 fail, {warns} warn" in reason


def test_enforce_blocks_once_then_allows_and_logs_unresolved(
    repo: Path, tmp_path: Path
) -> None:
    enforce(repo)
    set_functions(tmp_path, big=40)
    code, out = run(repo)
    assert code == 0
    assert out is not None
    assert out["decision"] == "block"
    reason = out["reason"]
    assert isinstance(reason, str)
    assert "FAIL functions src/a.py::big" in reason
    assert (
        f"{shlex.quote(str(PLUGIN / 'scripts' / 'agent-practice-sprawl'))} accept <section> <identity>"
        in reason
    )
    assert "if the accountable overseer approves" in reason
    # The event carries no stop_hook_active field, as Grok may send none.
    code, out = run(repo)
    assert code == 0
    assert out is None or "decision" not in out
    results = [line["result"] for line in reports(repo)]
    assert results == ["blocked", "unresolved"]
    failures = reports(repo)[-1]["findings"]
    assert isinstance(failures, list)
    assert len(failures) >= 1


def test_identical_regression_after_a_pass_blocks_again(
    repo: Path, tmp_path: Path
) -> None:
    enforce(repo)
    set_functions(tmp_path, big=40)
    _, first = run(repo)
    assert first is not None
    assert first["decision"] == "block"
    # Fix the regression: the check passes and the remembered block goes.
    (repo / "top.py").write_text("y = 3\n", encoding="utf-8")
    set_functions(tmp_path)
    _, passed = run(repo)
    assert passed is None or "decision" not in passed
    # Undo the fix: the tree is byte-identical to the one blocked first.
    (repo / "top.py").write_text("y = 2\n" * 3, encoding="utf-8")
    set_functions(tmp_path, big=40)
    _, again = run(repo)
    assert again is not None
    assert again["decision"] == "block"
    results = [line["result"] for line in reports(repo)]
    assert results == ["blocked", "findings", "blocked"]


def grok_event(root: Path, reason: str) -> dict[str, object]:
    """A Grok Stop payload shaped like the one captured in the F6 live test."""
    return {
        "hookEventName": "stop",
        "sessionId": "01a20b01-5fca-7b22-8057-79705e3a5dc5",
        "cwd": str(root),
        "workspaceRoot": str(root),
        "permissionMode": "bypassPermissions",
        "reason": reason,
        "stopHookActive": False,
        "hook_event_name": "Stop",
        "stop_hook_active": False,
    }


def test_grok_shutdown_stop_runs_no_check_and_never_blocks(
    repo: Path, tmp_path: Path
) -> None:
    enforce(repo)
    set_functions(tmp_path, big=40)
    code, out = handle(grok_event(repo, "shutdown"), "grok", time.time())
    assert (code, out) == (0, "")
    assert reports(repo) == []
    # The shutdown left no memory behind: the next real stop still blocks.
    _, real = handle(grok_event(repo, "end_turn"), "grok", time.time())
    assert json.loads(real)["decision"] == "block"
    assert [line["result"] for line in reports(repo)] == ["blocked"]


def test_shutdown_reason_only_skipped_for_grok(repo: Path, tmp_path: Path) -> None:
    enforce(repo)
    set_functions(tmp_path, big=40)
    event = {"cwd": str(repo), "reason": "shutdown"}
    _, out = handle(event, "claude", time.time())
    assert json.loads(out)["decision"] == "block"


def test_untracked_edit_changes_tree_hash(repo: Path) -> None:
    notes = repo / "notes.txt"
    notes.write_text("one\n", encoding="utf-8")
    assert run(repo)[1] is not None
    assert run(repo) == (0, None)
    notes.write_text("two\n", encoding="utf-8")
    assert run(repo)[1] is not None
    first, second = (line["tree_hash"] for line in reports(repo))
    assert first != second


def test_ignored_edit_keeps_tree_hash(repo: Path) -> None:
    (repo / ".gitignore").write_text("*.log\n", encoding="utf-8")
    _git(repo, "add", ".gitignore")
    _git(repo, "commit", "-q", "-m", "ignore logs")
    assert run(repo)[1] is not None
    (repo / "debug.log").write_text("noise\n", encoding="utf-8")
    assert run(repo) == (0, None)


def test_repo_sprawl_recipe_preferred_over_plugin_command(
    repo: Path, tmp_path: Path
) -> None:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    args_file = tmp_path / "recipe-args.txt"
    (repo / "justfile").write_text(
        "agent-practice-sprawl *ARGS:\n"
        f"    @echo '{{{{ARGS}}}}' > {args_file}\n"
        """    @echo '{"findings": [], "measurement": {}}'\n""",
        encoding="utf-8",
    )
    code, out = run(repo)
    assert code == 0
    assert out is None
    assert args_file.read_text(encoding="utf-8").strip() == "--format json"
    [line] = reports(repo)
    assert line["result"] == "ok"
    assert line["runner"] == "just agent-practice-sprawl"


def test_recipe_printed_by_init_runs_under_the_hook(repo: Path) -> None:
    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    text = snippets(shlex.quote(str(PLUGIN / "scripts" / "agent-practice-sprawl")))
    recipe = text.split("justfile:\n\n", 1)[1].split("\n\n", 1)[0]
    assert recipe.startswith("agent-practice-sprawl *ARGS:\n")
    (repo / "justfile").write_text(recipe + "\n", encoding="utf-8")
    code, _ = run(repo)
    assert code == 0
    [line] = reports(repo)
    assert line["runner"] == "just agent-practice-sprawl"
    assert line["result"] in {"ok", "findings"}, line


def test_plugin_command_used_without_recipe(repo: Path) -> None:
    run(repo)
    [line] = reports(repo)
    assert line["runner"] == str(PLUGIN / "scripts" / "agent-practice-sprawl")


def test_check_error_logged_and_allows(git_repo: GitRepo) -> None:
    root = git_repo({"a.py": "x = 1\n"})
    opt_in(root)
    code, out = run(root)
    assert code == 0
    assert out is not None
    message = out["systemMessage"]
    assert isinstance(message, str)
    assert message.startswith("agent-practice-sprawl: check failed")
    assert "agent-practice-sprawl.toml" in message
    [line] = reports(root)
    assert line["result"] == "error"


def test_timeout_logged_and_allows(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_TOOL_SLEEP", "15")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_HOOK_TIMEOUT", "1")
    started = time.monotonic()
    code, out = run(repo)
    assert time.monotonic() - started < 8
    assert code == 0
    assert out is not None
    assert "timed out" in str(out["systemMessage"])
    [line] = reports(repo)
    assert line["result"] == "timeout"


@pytest.mark.skipif(
    os.name != "posix", reason="Windows does not store Unix permission bits"
)
def test_state_files_are_readable_by_other_uids(repo: Path) -> None:
    run(repo)
    folder = state_dir(repo)
    assert folder.stat().st_mode & 0o777 == 0o755
    for name in ("state.json", "reports.jsonl"):
        assert (folder / name).stat().st_mode & 0o777 == 0o644


def test_state_dir_names_repo_and_root_hash(repo: Path, tmp_path: Path) -> None:
    folder = state_dir(repo)
    assert folder.parent == tmp_path / "state" / "agent-practice-sprawl"
    assert folder.name.startswith("repo-")
    assert len(folder.name) == len("repo-") + 8


def _entry(stdin: str, tmp_path: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "XDG_STATE_HOME": str(tmp_path / "state")}
    return subprocess.run(
        [sys.executable, "-I", str(PLUGIN / "hooks" / "common" / "stop_hook.py")],
        input=stdin,
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
    )


def test_entry_file_runs_under_python_dash_I(tmp_path: Path) -> None:
    lone = tmp_path / "lone"
    lone.mkdir()
    done = _entry(json.dumps({"cwd": str(lone)}), tmp_path)
    assert done.returncode == 0, done.stderr
    assert done.stdout == ""


def test_entry_file_survives_bad_stdin(tmp_path: Path) -> None:
    done = _entry("not json", tmp_path)
    assert done.returncode == 0, done.stderr
    assert done.stdout == ""


def test_unstartable_check_logged_as_error(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(_root: Path) -> tuple[list[str], str]:
        return [
            "/nonexistent/agent-practice-sprawl"
        ], "/nonexistent/agent-practice-sprawl"

    monkeypatch.setattr(running, "_command", missing)
    code, out = run(repo)
    assert code == 0
    assert out is not None
    assert "check failed" in str(out["systemMessage"])
    [line] = reports(repo)
    assert line["result"] == "error"


PLAN = (
    "# P\n\n## Complexity budget\n\n"
    "| Item | Budget | Planned | Over by | Reason |\n|---|---|---|---|---|\n"
    "| new modules or packages | 3 | 5 | 2 | the owner wants two more |\n"
    "| new external services or daemons | 0 | 0 | | |\n"
    "| new protocols or wire formats | 0 | 0 | | |\n"
    "| new abstraction layers or wrappers around a framework | 0 | 0 | | |\n"
    "| new lines | unset | 10 | | |\n\n"
    'Owner approved over-budget items: 2026-11-23: "two more please"\n\n'
    "## Library search\n\nnot needed: nothing similar exists anywhere\n"
)


def test_plan_approval_listed_in_summary(repo: Path) -> None:
    (repo / "docs/plans").mkdir(parents=True)
    (repo / "docs/plans/p.md").write_text(PLAN, encoding="utf-8")
    _, out = run(repo)
    assert out is not None
    message = out["systemMessage"]
    assert isinstance(message, str)
    assert "plan-approval docs/plans/p.md: approval added or changed" in message
    assert "two more please" in message


def test_stop_rechecks_when_approval_checkout_changes(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = "docs/plans/p.md"
    (repo / path).parent.mkdir(parents=True)
    (repo / path).write_text(
        PLAN.replace("Owner approved", "Overseer approved")
        .replace("items: 2026", "items: public-domain: 2026")
        .replace("nothing similar exists anywhere", "nothing similar exists in stdlib"),
        encoding="utf-8",
    )
    monkeypatch.chdir(repo.parent)
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT", f"plan-budget:{path}=public-domain"
    )
    root_env = "AGENT_PRACTICE_SPRAWL_APPROVAL_ROOT"
    monkeypatch.setenv(root_env, repo.name)
    assert run(repo)[0] == 0
    [matching] = reports(repo)
    assert "approval added or changed" in json.dumps(matching["findings"])
    counts = matching["counts"]
    assert isinstance(counts, dict)
    assert counts["fail"] == 0
    assert run(repo) == (0, None)

    monkeypatch.setenv(root_env, str(repo.parent))
    assert run(repo)[0] == 0
    _, mismatched = reports(repo)
    assert "over-budget rows need a dated, quoted approval" in json.dumps(
        mismatched["findings"]
    )


def test_plan_approval_listed_in_block_reason(repo: Path, tmp_path: Path) -> None:
    enforce(repo)
    set_functions(tmp_path, big=40)
    (repo / "docs/plans").mkdir(parents=True)
    (repo / "docs/plans/p.md").write_text(PLAN, encoding="utf-8")
    _, out = run(repo)
    assert out is not None
    reason = out["reason"]
    assert isinstance(reason, str)
    assert "FAIL functions src/a.py::big" in reason
    assert "plan-approval docs/plans/p.md" in reason
    assert "two more please" in reason


def add_lines(root: Path, name: str, count: int) -> None:
    (root / name).write_text("x\n" * count, encoding="utf-8")


def lane_with_big_branch(root: Path) -> None:
    """Put the repo on a lane branch 1,500 lines ahead of ``main``."""
    _git(root, "branch", "-M", "main")
    _git(root, "switch", "-q", "-c", "lane")
    add_lines(root, "old.txt", 1500)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "big lane")


def size_findings(root: Path) -> list[dict[str, str]]:
    last = reports(root)[-1]["findings"]
    assert isinstance(last, list)
    return [f for f in last if f["kind"] == "diff-size"]


def saved_state(root: Path) -> dict[str, object]:
    text = (state_dir(root) / "state.json").read_text(encoding="utf-8")
    return json.loads(text)


def blocked(out: dict[str, object] | None) -> bool:
    return out is not None and out.get("decision") == "block"


def test_long_lane_branch_does_not_block_after_a_pass(repo: Path) -> None:
    enforce(repo)
    lane_with_big_branch(repo)
    _, first = run(repo)
    assert not blocked(first)
    add_lines(repo, "small.txt", 3)
    _, second = run(repo)
    assert not blocked(second)
    kinds = {(f["identity"], f["severity"]) for f in size_findings(repo)}
    assert kinds == {("branch", "warn")}


def test_1001_new_lines_since_the_pass_block_once_per_chunk(repo: Path) -> None:
    enforce(repo)
    lane_with_big_branch(repo)
    run(repo)
    add_lines(repo, "new.txt", 1001)
    _, out = run(repo)
    assert blocked(out)
    reason = out["reason"] if out else ""
    assert isinstance(reason, str)
    assert "diff-size since-last-pass" in reason
    assert saved_state(repo)["pending_pass_tree"] is not None
    # The blocked chunk is the base now: a small edit is not blocked on size.
    add_lines(repo, "small.txt", 3)
    _, again = run(repo)
    assert not blocked(again)
    assert saved_state(repo)["pending_pass_tree"] is None
    last = reports(repo)[-1]["findings"]
    assert isinstance(last, list)
    assert all(f["identity"] != "since-last-pass" for f in last)
    # A further 1,001 lines block again.
    add_lines(repo, "more.txt", 1001)
    assert blocked(run(repo)[1])


def test_same_tree_after_a_size_block_is_not_blocked_twice(repo: Path) -> None:
    enforce(repo)
    run(repo)
    add_lines(repo, "new.txt", 1001)
    assert blocked(run(repo)[1])
    assert not blocked(run(repo)[1])


def test_out_of_time_skips_the_since_pass_check_with_a_note(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    enforce(repo)
    run(repo)
    monkeypatch.setattr(entry, "HOOK_BUDGET", 0.0)
    add_lines(repo, "new.txt", 1001)
    assert not blocked(run(repo)[1])
    note = reports(repo)[-1]["note"]
    assert isinstance(note, str)
    assert "since-last-pass skipped" in note
    assert not (state_dir(repo) / "objects.next").exists()


def test_unreadable_base_skips_instead_of_measuring_from_head(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    enforce(repo)
    run(repo)
    monkeypatch.setattr(since_pass, "_tree_present", lambda *_a: None)
    add_lines(repo, "new.txt", 1001)
    assert not blocked(run(repo)[1])
    assert "base tree unreadable" in str(reports(repo)[-1]["note"])


def test_pass_advances_last_pass_tree(repo: Path) -> None:
    enforce(repo)
    run(repo)
    first = saved_state(repo)["last_pass_tree"]
    assert isinstance(first, str)
    add_lines(repo, "a.txt", 900)
    assert not blocked(run(repo)[1])
    second = saved_state(repo)["last_pass_tree"]
    assert second != first
    # 1,800 lines are now past the first pass, but only 900 past the second.
    add_lines(repo, "b.txt", 900)
    assert not blocked(run(repo)[1])
    found = {f["identity"]: f["severity"] for f in size_findings(repo)}
    assert found == {"branch": "warn", "since-last-pass": "warn"}
    add_lines(repo, "c.txt", 1001)
    assert blocked(run(repo)[1])
    assert saved_state(repo)["last_pass_tree"] != first


def test_pass_keeps_only_the_last_pass_objects(repo: Path) -> None:
    run(repo)
    folder = state_dir(repo)
    first = saved_state(repo)["last_pass_tree"]
    add_lines(repo, "a.txt", 7)
    run(repo)
    second = saved_state(repo)["last_pass_tree"]
    assert isinstance(first, str)
    assert isinstance(second, str)
    assert first != second
    assert not (folder / "objects.next").exists()

    def has(tree: str) -> bool:
        env = {**os.environ, "GIT_OBJECT_DIRECTORY": str(folder / "objects")}
        done = subprocess.run(
            ["git", "cat-file", "-e", f"{tree}^{{tree}}"],
            cwd=repo,
            env=env,
            check=False,
            capture_output=True,
        )
        return done.returncode == 0

    assert has(second)
    assert not has(first)


def test_pruned_last_pass_tree_falls_back_to_head(repo: Path) -> None:
    enforce(repo)
    run(repo)
    shutil.rmtree(state_dir(repo) / "objects")
    add_lines(repo, "a.txt", 1001)
    assert blocked(run(repo)[1])


def test_state_file_without_the_new_key_still_loads(repo: Path) -> None:
    enforce(repo)
    folder = state_dir(repo)
    folder.mkdir(parents=True)
    (folder / "state.json").write_text(
        '{"last_tree_hash": "abc", "blocks": {}}\n', encoding="utf-8"
    )
    add_lines(repo, "a.txt", 1001)
    assert blocked(run(repo)[1])


def test_unloadable_config_skips_the_since_pass_check(repo: Path) -> None:
    (repo / "agent-practice-sprawl.toml").write_text("not [valid", encoding="utf-8")
    add_lines(repo, "a.txt", 1001)
    code, out = run(repo)
    assert code == 0
    assert out is not None
    assert "agent-practice-sprawl.toml" in str(out["systemMessage"])
    assert not (state_dir(repo) / "objects").exists()


def test_lost_base_object_resets_the_base(repo: Path) -> None:
    enforce(repo)
    run(repo)
    add_lines(repo, "a.txt", 7)
    run(repo)
    blob = subprocess.run(
        ["git", "hash-object", "a.txt"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    lost = state_dir(repo) / "objects" / blob[:2] / blob[2:]
    assert lost.is_file()
    lost.chmod(stat.S_IWRITE | stat.S_IREAD)
    lost.unlink()
    before = saved_state(repo)["last_pass_tree"]
    add_lines(repo, "a.txt", 9)
    assert not blocked(run(repo)[1])
    assert "base reset" in str(reports(repo)[-1]["note"])
    assert saved_state(repo)["last_pass_tree"] != before
    add_lines(repo, "c.txt", 1001)
    assert blocked(run(repo)[1])


def test_store_failure_keeps_the_old_base_and_does_not_crash(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    enforce(repo)
    run(repo)
    first = saved_state(repo)["last_pass_tree"]

    def broken(*_args: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(since_pass, "_carry", broken)
    add_lines(repo, "a.txt", 3)
    code, out = run(repo)
    assert code == 0
    assert not blocked(out)
    assert "could not be stored" in str(reports(repo)[-1]["note"])
    assert saved_state(repo)["last_pass_tree"] == first
    assert not (state_dir(repo) / "objects.next").exists()


def test_overlapping_boundary_charters_do_not_crash_the_hook(repo: Path) -> None:
    overlap = (
        '\n[[module]]\nname = "a"\npaths = ["src/**"]\nbudget_lines = 99\n'
        'reason = "r"\nmay_import = []\n'
        '\n[[module]]\nname = "b"\npaths = ["src/a.py"]\nbudget_lines = 99\nreason = "r"\n'
    )
    with (repo / "agent-practice-sprawl.toml").open("a", encoding="utf-8") as fh:
        _ = fh.write(overlap)
    code, _ = run(repo)
    assert code == 0
    line = reports(repo)[-1]
    assert line["result"] != "error"
    findings = line["findings"]
    assert isinstance(findings, list)
    overlaps = [
        f
        for f in findings
        if isinstance(f, dict)
        and f.get("kind") == "charter-mismatch"
        and str(f.get("identity")).startswith("overlap ")
    ]
    assert overlaps, findings


def test_an_earlier_config_reports_the_rename_unprefixed(tmp_path: Path) -> None:
    (tmp_path / "sprawl.toml").write_text(
        '[growth]\nmode = "observe"\n', encoding="utf-8"
    )
    config, result = entry._config_for(tmp_path, [])
    assert config is None
    assert isinstance(result, str)
    assert result.startswith(
        f"sprawl.toml in {tmp_path} is an earlier release's config"
    )


def test_block_reason_omits_warning_pointer_without_warnings(tmp_path: Path) -> None:
    log = tmp_path / "reports.jsonl"
    fails = [Finding("functions", "src/a.py::big", "40 > 30", "fail")]
    reason = report.block_reason(fails, log)
    assert "1 fail, 0 warn" in reason
    assert "The warnings are in" not in reason
    warned = [*fails, Finding("smells", "src/a.py::x", "1 > 0", "warn")]
    assert f"The warnings are in {log}." in report.block_reason(warned, log)


def test_block_reason_points_module_budget_to_config_not_accept(
    tmp_path: Path,
) -> None:
    log = tmp_path / "reports.jsonl"
    budget = Finding("module-budget", "core", "2100 > 2000", "fail")
    reason = report.block_reason([budget], log)
    assert "accept <section>" not in reason
    assert "budget_lines" in reason
    mixed = [budget, Finding("functions", "src/a.py::big", "40 > 30", "fail")]
    reason = report.block_reason(mixed, log)
    assert "accept <section>" in reason
    assert "budget_lines" in reason


def test_stop_hook_sidecar_parity_worktree_and_zero_upstream_writes(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty-xdg"))
    monkeypatch.delenv("AGENT_PRACTICE_SIDECAR", raising=False)
    upstream = git_repo({"src/a.py": "x = 1\n" * 6, "AGENTS.md": "# a\n"})
    sidecar = tmp_path / "sidecar"
    sidecar.mkdir()
    (sidecar / "sidecar.toml").write_text(
        f'app_root = "{upstream}"\n', encoding="utf-8"
    )
    pointer = upstream / ".git" / "info" / "agent-practice-sidecar"
    pointer.write_text(f"{sidecar}\n", encoding="utf-8")
    assert cli_main(["init", "--root", str(upstream), "--sidecar", str(sidecar)]) == 0
    _ = capsys.readouterr()
    cfg = sidecar / "agent-practice-sprawl.toml"
    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace('"observe"', '"enforce"'),
        encoding="utf-8",
    )
    marker = sidecar / MARKER
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("", encoding="utf-8")

    # Stop hook from upstream detects sidecar and leaves upstream git status empty
    code_up, out_up = run(upstream)
    assert code_up == 0
    assert out_up is None or "error" not in str(out_up)
    assert reports(upstream)[-1]["result"] != "error"
    status = subprocess.run(
        ["git", "-C", str(upstream), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert status == ""
    assert not (upstream / ".claude").exists()
    assert not (upstream / ".agent-practice-sprawl").exists()

    # Enforce regression triggers block when Stop fires from sidecar dir too
    set_functions(tmp_path, hot=25)
    (sidecar / "agent-practice-sprawl.toml").write_text(
        cfg.read_text(encoding="utf-8") + "\n", encoding="utf-8"
    )
    code_sc, out_sc = run(sidecar)
    assert code_sc == 0
    assert out_sc is not None
    assert out_sc.get("decision") == "block"
    assert reports(upstream)[-1]["result"] == "blocked"
    assert (
        subprocess.run(
            ["git", "-C", str(upstream), "status", "--porcelain"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        == ""
    )

    # Linked worktree inherits sidecar via --git-common-dir
    wt = tmp_path / "upstream-wt"
    _git(upstream, "worktree", "add", str(wt), "-b", "hook-wt")
    code_wt, out_wt = run(wt)
    assert code_wt == 0
    assert out_wt is not None
    assert out_wt.get("decision") == "block"
    assert (
        subprocess.run(
            ["git", "-C", str(wt), "status", "--porcelain"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        == ""
    )


def test_scratch_dir_routing_and_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    custom, c1, c2, fb = (tmp_path / n for n in ("custom", "c1", "c2", "fb"))
    for d in (custom, c2, fb):
        d.mkdir()
    host = tmp_path / "agent-practice" / "host.toml"
    host.parent.mkdir()
    _ = host.write_text(f'[disk_scratch]\npath = "{c1}"\nfallback_paths = ["{c2}"]\n')
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(diffsize.tempfile, "tempdir", str(fb))
    monkeypatch.setenv("TMPDIR", str(custom))
    assert scratch.scratch_dir() == custom
    monkeypatch.setenv("TMPDIR", "/tmp/")
    assert scratch.scratch_dir() == c2
    _ = host.write_text("not toml")
    assert scratch.scratch_dir() == fb
    monkeypatch.setattr(os, "access", lambda _p, _m: False)
    assert scratch.scratch_dir() == fb
