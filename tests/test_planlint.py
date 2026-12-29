from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.plans import lint, lint as planlint
from agent_practice_sprawl.plans.lint import changed_plans
from agent_practice_sprawl.plans.rules import PlanRules, lint_plan
from agent_practice_sprawl.plans.tables import number
from agent_practice_sprawl.readers import gitcalls

if TYPE_CHECKING:
    from collections.abc import Callable

    from agent_practice_sprawl.readers.gitcalls import Deadline

TOML = (
    '[growth]\nmode = "observe"\n'
    '[[module]]\nname = "core"\npaths = ["src/**"]\nbudget_lines = 100\nreason = "r"\n'
)
REASON = "the owner asked for this one"
OWNER = 'Owner approved over-budget items: 2026-11-23: "go ahead"'
SEARCH_OK = "## Library search\n\nnot needed: nothing similar exists in stdlib\n"


def budget(
    *, services: str = "0", over: str = "", reason: str = "", modules: str = "1"
) -> str:
    return (
        "## Complexity budget\n\n"
        "| Item | Budget | Planned | Over by | Reason |\n"
        "|:--|--:|--:|--:|---|\n"
        f"| new modules or packages | 3 | {modules} | | |\n"
        f"| new external services or daemons | 0 | {services} | {over} | {reason} |\n"
        "| new protocols or wire formats | 0 | 0 | | |\n"
        "| new abstraction layers or wrappers around a framework | 0 | 0 | | |\n"
        "| new lines, estimated | unset | 120 | | |\n"
    )


def good(extra: str = "") -> str:
    return f"# Plan\n\n{budget()}\n{SEARCH_OK}\n{extra}"


def test_plan_without_budget_fails(tmp_path: Path) -> None:
    problems = lint_plan(f"# Plan\n\n{SEARCH_OK}", tmp_path)
    assert problems == ['missing "## Complexity budget"']


def test_good_plan_passes(tmp_path: Path) -> None:
    assert lint_plan(good(), tmp_path) == []


def test_skill_budget_example_counts_only_shared_contracts(tmp_path: Path) -> None:
    skill = Path(__file__).parents[1] / "skills/agent-practice-sprawl/SKILL.md"
    example = skill.read_text(encoding="utf-8").split("```markdown\n", 1)[1]
    plan = example.split("```", 1)[0]
    local_row = (
        "| New protocols or wire formats (shared contracts only) | 0 | 0 | 0 |"
        " Internal report JSON and saved overrides stay within the tool. |"
    )
    assert local_row in plan
    assert lint_plan(plan, tmp_path) == []

    shared_row = (
        "| New protocols or wire formats (shared contracts only) | 1 | 1 | 0 |"
        " A separate tool reads the exported report. |"
    )
    external_plan = plan.replace(local_row, shared_row)
    assert lint_plan(external_plan, tmp_path) == [
        'over-budget rows but no "Owner approved over-budget items" line'
    ]
    assert lint_plan(f"{external_plan}\n{OWNER}\n", tmp_path) == []


def test_over_budget_needs_reason_and_owner_line(tmp_path: Path) -> None:
    bare = f"# P\n\n{budget(services='1', over='1')}\n{SEARCH_OK}"
    problems = lint_plan(bare, tmp_path)
    assert (
        'row "new external services or daemons" over budget without reason' in problems
    )
    assert 'over-budget rows but no "Owner approved over-budget items" line' in problems
    full = (
        f"# P\n\n{budget(services='1', over='1', reason=REASON)}\n{OWNER}\n{SEARCH_OK}"
    )
    assert lint_plan(full, tmp_path) == []


def test_planned_above_budget_counts_without_over_by(tmp_path: Path) -> None:
    text = f"# P\n\n{budget(services='2')}\n{SEARCH_OK}"
    assert 'row "new external services or daemons" over budget without reason' in (
        lint_plan(text, tmp_path)
    )


def test_delegated_plan_approval_requires_matching_workflow_scope(
    git_repo: Callable[[dict[str, str]], Path],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    path = "docs/plans/p.md"
    line = 'Overseer approved over-budget items: public-domain: 2026-11-23: "go ahead"'
    plan = f"# P\n\n{budget(services='1', reason=REASON)}\n{line}\n{SEARCH_OK}"
    root = git_repo({"agent-practice-sprawl.toml": TOML, path: plan})
    cmd = ["plan-lint", "--root", str(root), "--all"]
    env = "AGENT_PRACTICE_SPRAWL_APPROVAL_CONTEXT"
    root_env = "AGENT_PRACTICE_SPRAWL_APPROVAL_ROOT"
    monkeypatch.delenv(env, raising=False)
    monkeypatch.delenv(root_env, raising=False)
    assert main(cmd) == 1
    for context in (
        "plan-budget:docs/plans/other.md=public-domain",
        f"plan-budget:{path}=other-division",
        "redesign:core=public-domain",
    ):
        monkeypatch.setenv(env, context)
        assert main(cmd) == 1
    monkeypatch.setenv(env, f"plan-budget:{path}=public-domain")
    assert main(cmd) == 0
    monkeypatch.setenv(root_env, str(root.parent))
    assert main(cmd) == 1
    monkeypatch.setenv(env, "production-release:core=public-domain")
    assert main(cmd) == 1
    monkeypatch.setenv(env, f"plan-budget:{path}=public-domain")
    alias = tmp_path / "checkout-alias"
    alias.symlink_to(root, target_is_directory=True)
    monkeypatch.setenv(root_env, str(alias))
    assert main(cmd) == 0
    (root / path).write_text(plan.replace('"go ahead"', '""'), encoding="utf-8")
    assert main(cmd) == 1
    assert "the scoped overseer (public-domain)" in capsys.readouterr().out
    monkeypatch.setenv(env, "production-release:core=public-domain")
    assert main(cmd) == 2


MODULES_OVER = 'row "new modules or packages" over budget without reason'


def test_new_modules_limit_defaults_to_six_whatever_the_column_says(
    tmp_path: Path,
) -> None:
    six = f"# P\n\n{budget(modules='6')}\n{SEARCH_OK}"
    assert lint_plan(six, tmp_path) == []
    seven = f"# P\n\n{budget(modules='7')}\n{SEARCH_OK}"
    assert MODULES_OVER in lint_plan(seven, tmp_path)


def test_new_modules_limit_comes_from_the_argument(tmp_path: Path) -> None:
    three = f"# P\n\n{budget(modules='3')}\n{SEARCH_OK}"
    assert MODULES_OVER in lint_plan(three, tmp_path, rules=PlanRules(new_modules=2))
    assert lint_plan(three, tmp_path, rules=PlanRules(new_modules=3)) == []


def test_plan_lint_and_check_read_the_configured_new_modules_limit(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    plan = f"# P\n\n{budget(modules='2')}\n{SEARCH_OK}"
    root = git_repo(
        {
            "agent-practice-sprawl.toml": TOML + "[plans]\nnew_modules = 1\n",
            "src/a.py": "x = 1\n",
            "docs/x/plans/a.md": plan,
        }
    )
    assert main(["plan-lint", "--root", str(root), "--all"]) == 1
    assert MODULES_OVER in capsys.readouterr().out
    (root / "docs/x/plans/a.md").write_text(plan + "\n", encoding="utf-8")
    main(["check", "--root", str(root), "--no-update"])
    assert MODULES_OVER in capsys.readouterr().out


def test_owner_line_without_quote_fails_and_new_line_warns(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML, "docs/x/plans/a.md": good()})
    unquoted = "Owner approved over-budget items: 2026-11-23: fine"
    problems = lint_plan(
        f"# P\n\n{budget(services='1', over='1', reason=REASON)}\n{unquoted}\n{SEARCH_OK}",
        root,
    )
    assert problems == [
        '"Owner approved over-budget items" line must read <YYYY-MM-DD>: "<the owner\'s words>"'
    ]
    plan = root / "docs/x/plans/a.md"
    plan.write_text(
        f"# P\n\n{budget(services='1', over='1', reason=REASON)}\n{OWNER}\n{SEARCH_OK}",
        encoding="utf-8",
    )
    assert main(["plan-lint", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "docs/x/plans/a.md: warning: approval added or changed" in out
    assert '"go ahead"' in out


def test_library_search_not_needed_needs_reason(tmp_path: Path) -> None:
    text = f"# P\n\n{budget()}\n## Library search\n\nnot needed: none\n"
    assert lint_plan(text, tmp_path) == [
        'library search "not needed" needs a reason of at least 5 words'
    ]


def test_missing_report_link_fails(tmp_path: Path) -> None:
    text = f"# P\n\n{budget()}\n## Library search\n\n[report](docs/search.md)\n"
    assert lint_plan(text, tmp_path) == [
        "library search link not found: docs/search.md"
    ]
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/search.md").write_text("found", encoding="utf-8")
    assert lint_plan(text, tmp_path) == []


def test_unchanged_old_plan_ignored(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo(
        {"agent-practice-sprawl.toml": TOML, "docs/x/plans/old.md": "# Old plan\n"}
    )
    assert changed_plans(root, ("docs/**/plans/*.md",)) == []
    assert main(["plan-lint", "--root", str(root)]) == 0
    assert capsys.readouterr().out == ""
    (root / "docs/x/plans/new.md").write_text("# New\n", encoding="utf-8")
    assert changed_plans(root, ("docs/**/plans/*.md",)) == ["docs/x/plans/new.md"]


def test_all_flag_checks_every_plan(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo(
        {"agent-practice-sprawl.toml": TOML, "docs/x/plans/old.md": "# Old plan\n"}
    )
    assert main(["plan-lint", "--root", str(root), "--all"]) == 1
    out = capsys.readouterr().out
    assert 'docs/x/plans/old.md: missing "## Complexity budget"' in out


def test_check_reports_plan_findings(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML, "src/a.py": "x = 1\n"})
    (root / "docs/plans").mkdir(parents=True)
    (root / "docs/plans/p.md").write_text("# bare\n", encoding="utf-8")
    subprocess.run(
        ["git", "add", "-N", "docs"], cwd=root, check=True, capture_output=True
    )
    main(["check", "--root", str(root), "--no-update"])
    assert "FAIL plan docs/plans/p.md" in capsys.readouterr().out


def test_needs_clarification_fails(tmp_path: Path) -> None:
    text = good("Ask [NEEDS CLARIFICATION: which db?]\n")
    problems = lint_plan(text, tmp_path)
    assert len(problems) == 1
    assert "[NEEDS CLARIFICATION] marker left" in problems[0]
    fenced = good("```\n[NEEDS CLARIFICATION]\n```\n")
    assert lint_plan(fenced, tmp_path) == []


def test_bad_plans_key_is_a_config_error(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML + '[plans]\nglobs = "x"\n'})
    assert main(["plan-lint", "--root", str(root)]) == 2
    assert "must be a list of strings" in capsys.readouterr().err


def test_owner_line_needs_date_and_nonblank_words(tmp_path: Path) -> None:
    for line in (
        'Owner approved over-budget items: "go ahead"',
        'Owner approved over-budget items: 2026-11-23: "  "',
    ):
        text = f"# P\n\n{budget(services='1', over='1', reason=REASON)}\n{line}\n{SEARCH_OK}"
        assert len(lint_plan(text, tmp_path)) == 1


def test_unchanged_approval_line_is_silent_and_changed_warns(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    body = (
        f"# P\n\n{budget(services='1', over='1', reason=REASON)}\n{OWNER}\n{SEARCH_OK}"
    )
    root = git_repo({"agent-practice-sprawl.toml": TOML, "docs/x/plans/a.md": body})
    plan = root / "docs/x/plans/a.md"
    plan.write_text(body + "\nmore text\n", encoding="utf-8")
    assert main(["plan-lint", "--root", str(root)]) == 0
    assert capsys.readouterr().out == ""
    plan.write_text(body.replace("go ahead", "proceed"), encoding="utf-8")
    assert main(["plan-lint", "--root", str(root)]) == 0
    assert '"proceed"' in capsys.readouterr().out


def test_all_flag_also_warns_on_approval_line(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    body = (
        f"# P\n\n{budget(services='1', over='1', reason=REASON)}\n{OWNER}\n{SEARCH_OK}"
    )
    root = git_repo({"agent-practice-sprawl.toml": TOML, "docs/x/plans/a.md": body})
    assert main(["plan-lint", "--root", str(root), "--all"]) == 0
    assert capsys.readouterr().out == ""
    (root / "docs/x/plans/b.md").write_text(body, encoding="utf-8")
    assert main(["plan-lint", "--root", str(root), "--all"]) == 0
    assert "b.md: warning: approval" in capsys.readouterr().out


def test_crlf_and_loose_spacing_tables(tmp_path: Path) -> None:
    text = good().replace("\n", "\r\n").replace(" | ", "   |   ")
    assert lint_plan(text, tmp_path) == []


def test_escaped_pipe_and_backtick_pipe_stay_in_one_cell(tmp_path: Path) -> None:
    text = good().replace(
        "| new modules or packages | 3 | 1 | | |",
        "| new modules or packages | 3 | 1 | | a \\| b `c | d` |",
    )
    assert lint_plan(text, tmp_path) == []


def test_row_with_wrong_cell_count_is_reported(tmp_path: Path) -> None:
    text = good().replace(
        "| new protocols or wire formats | 0 | 0 | | |",
        "| new protocols or wire formats | 0 | 0 | | | extra |",
    )
    assert lint_plan(text, tmp_path) == [
        'row "new protocols or wire formats" has 6 cells, expected 5'
    ]


def test_number_handles_commas_ranges_and_signs() -> None:
    assert number("1,200") == 1200
    assert number("3-5") == 5
    assert number("-2") == -2
    assert number("+2") == 2
    assert number("none") is None


def test_clarification_ignored_in_inline_code_and_tilde_fences(tmp_path: Path) -> None:
    assert lint_plan(good("Write `[NEEDS CLARIFICATION]` to flag.\n"), tmp_path) == []
    assert lint_plan(good("~~~\n[NEEDS CLARIFICATION]\n~~~\n"), tmp_path) == []
    unclosed = good("```\n\n[NEEDS CLARIFICATION]\n")
    assert len(lint_plan(unclosed, tmp_path)) == 1


def test_not_needed_reason_may_wrap(tmp_path: Path) -> None:
    text = f"# P\n\n{budget()}\n## Library search\n\nnot needed: nothing\nsimilar exists in the\nstandard library\n"
    assert lint_plan(text, tmp_path) == []


def test_unreadable_plan_fails_cleanly(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML})
    (root / "docs/plans").mkdir(parents=True)
    (root / "docs/plans/bad.md").write_bytes(b"\xff\xfe\x00bad")
    assert main(["plan-lint", "--root", str(root)]) == 1
    assert "docs/plans/bad.md: plan is not readable text" in capsys.readouterr().out
    main(["check", "--root", str(root), "--no-update"])
    assert "FAIL plan docs/plans/bad.md" in capsys.readouterr().out


def test_missing_git_is_a_clean_error(
    git_repo: Callable[[dict[str, str]], Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML})
    monkeypatch.setenv("PATH", str(root))
    assert main(["plan-lint", "--root", str(root)]) == 2
    assert "git is not installed" in capsys.readouterr().err


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _commit_all(root: Path, message: str) -> None:
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)


BAD_PLAN = f"# P\n\n{budget(services='1', over='1', reason=REASON)}\n{SEARCH_OK}"
NO_OWNER = 'over-budget rows but no "Owner approved over-budget items" line'


def test_plan_committed_on_branch_is_linted_without_all(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    # Owner decision 50, problem 7: plain plan-lint saw only working-tree changes.
    root = git_repo(
        {"agent-practice-sprawl.toml": TOML, "docs/x/plans/old.md": "# Old plan\n"}
    )
    _git(root, "checkout", "-q", "-b", "feature")
    (root / "docs/x/plans/new.md").write_text(BAD_PLAN, encoding="utf-8")
    _commit_all(root, "add a plan")
    assert changed_plans(root, ("docs/**/plans/*.md",)) == []
    assert main(["plan-lint", "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert f"docs/x/plans/new.md: {NO_OWNER}" in out
    assert "old.md" not in out


def test_changed_plans_includes_branch_commits_given_a_base(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo(
        {"agent-practice-sprawl.toml": TOML, "docs/x/plans/old.md": "# Old plan\n"}
    )
    base = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    (root / "docs/x/plans/new.md").write_text(BAD_PLAN, encoding="utf-8")
    _commit_all(root, "add a plan")
    globs = ("docs/**/plans/*.md",)
    assert changed_plans(root, globs) == []
    assert changed_plans(root, globs, base) == ["docs/x/plans/new.md"]


def test_plan_unchanged_since_merge_base_is_not_linted(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo(
        {"agent-practice-sprawl.toml": TOML, "docs/x/plans/old.md": BAD_PLAN}
    )
    _git(root, "checkout", "-q", "-b", "feature")
    (root / "src").mkdir()
    (root / "src/a.py").write_text("x = 1\n", encoding="utf-8")
    _commit_all(root, "code only")
    assert main(["plan-lint", "--root", str(root)]) == 0
    assert capsys.readouterr().out == ""
    assert main(["plan-lint", "--root", str(root), "--all"]) == 1


def test_no_base_branch_keeps_old_behaviour_and_adds_a_note(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML})
    _git(root, "branch", "-m", "work")
    (root / "docs/x/plans").mkdir(parents=True)
    (root / "docs/x/plans/new.md").write_text(BAD_PLAN, encoding="utf-8")
    _commit_all(root, "add a plan")
    assert main(["plan-lint", "--root", str(root)]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "no base branch found" in captured.err
    (root / "docs/x/plans/dirty.md").write_text(BAD_PLAN, encoding="utf-8")
    assert main(["plan-lint", "--root", str(root)]) == 1
    assert "dirty.md" in capsys.readouterr().out
    assert main(["plan-lint", "--root", str(root), "--all"]) == 1
    assert capsys.readouterr().err == ""


def test_check_reports_a_committed_plan_and_notes_a_missing_base(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML})
    _git(root, "branch", "-m", "trunk")
    _git(root, "checkout", "-q", "-b", "feature")
    (root / "docs/x/plans").mkdir(parents=True)
    (root / "docs/x/plans/new.md").write_text(BAD_PLAN, encoding="utf-8")
    _commit_all(root, "add a plan")
    main(["check", "--root", str(root), "--no-update"])
    out = capsys.readouterr().out
    assert "no base branch found" in out
    _git(root, "branch", "-m", "trunk", "main")
    main(["check", "--root", str(root), "--no-update"])
    assert "FAIL plan docs/x/plans/new.md" in capsys.readouterr().out
    _git(root, "branch", "-m", "main", "other")
    main(["check", "--root", str(root), "--no-update"])
    out = capsys.readouterr().out
    assert "FAIL plan" not in out
    assert "no base branch found" in out


def _branch_with_bad_plan(root: Path) -> None:
    _git(root, "checkout", "-q", "-b", "feature")
    (root / "docs/x/plans").mkdir(parents=True, exist_ok=True)
    (root / "docs/x/plans/new.md").write_text(BAD_PLAN, encoding="utf-8")
    _commit_all(root, "add a plan")


def test_note_names_the_base_used(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML})
    _git(root, "branch", "-m", "trunk")
    _git(root, "checkout", "-q", "-b", "feature")
    sha = subprocess.run(
        ["git", "rev-parse", "--short=7", "HEAD"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    (root / "agent-practice-sprawl.toml").write_text(
        TOML.replace('mode = "observe"', 'mode = "observe"\nbase = "trunk"'),
        encoding="utf-8",
    )
    _commit_all(root, "configure the base")
    assert main(["plan-lint", "--root", str(root)]) == 0
    assert f"plan-lint: linted plans changed since {sha} (trunk)" in (
        capsys.readouterr().err
    )
    main(["check", "--root", str(root), "--no-update"])
    assert f"INFO plan-lint: linted plans changed since {sha} (trunk)" in (
        capsys.readouterr().out
    )


def test_git_out_of_time_on_the_branch_diff_lints_nothing_with_a_note(
    git_repo: Callable[[dict[str, str]], Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML})
    _branch_with_bad_plan(root)
    real_git = gitcalls.run_git

    def slow_diff(
        git_root: Path, *args: str, deadline: Deadline | None = None
    ) -> bytes | None:
        if args[0] == "diff" and deadline is not None:
            deadline.ran_out = True
            return None
        return real_git(git_root, *args, deadline=deadline)

    monkeypatch.setattr(lint, "run_git", slow_diff)
    assert main(["plan-lint", "--root", str(root)]) == 0
    captured = capsys.readouterr()
    assert captured.out.startswith("plan-lint: warning: git was slow")
    assert "git was slow" in captured.err


def test_zero_git_budget_lints_nothing_with_a_note(
    git_repo: Callable[[dict[str, str]], Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Owner decision 50: the HEAD fallback gets no fresh time of its own.
    root = git_repo({"agent-practice-sprawl.toml": TOML})
    _branch_with_bad_plan(root)
    (root / "docs/x/plans/dirty.md").write_text(BAD_PLAN, encoding="utf-8")
    monkeypatch.setattr("agent_practice_sprawl.plans.lint.GIT_SECONDS", 0.0)
    assert main(["plan-lint", "--root", str(root)]) == 0
    assert "so no plans were linted" in capsys.readouterr().err
    main(["check", "--root", str(root), "--no-update"])
    out = capsys.readouterr().out
    assert "WARN plan plan-lint: git was slow" in out  # never reads as a pass
    assert "INFO plan-lint: git was slow" in out
    assert "INFO diff size check skipped: git was slow" in out


def test_plan_deleted_on_branch_is_not_reported(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo(
        {"agent-practice-sprawl.toml": TOML, "docs/x/plans/old.md": BAD_PLAN}
    )
    _git(root, "checkout", "-q", "-b", "feature")
    _git(root, "rm", "-q", "docs/x/plans/old.md")
    _commit_all(root, "drop the plan")
    assert main(["plan-lint", "--root", str(root)]) == 0
    assert capsys.readouterr().out == ""


def test_plan_renamed_on_branch_is_linted_under_its_new_name(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo(
        {"agent-practice-sprawl.toml": TOML, "docs/x/plans/old.md": BAD_PLAN}
    )
    _git(root, "checkout", "-q", "-b", "feature")
    _git(root, "mv", "docs/x/plans/old.md", "docs/x/plans/renamed.md")
    _commit_all(root, "rename the plan")
    assert main(["plan-lint", "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert f"docs/x/plans/renamed.md: {NO_OWNER}" in out
    assert "old.md" not in out


def test_approval_line_committed_on_the_branch_still_warns(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    # Owner decision 50: an approval an agent committed on the branch is
    # compared against the merge base, not HEAD, so it still warns.
    root = git_repo({"agent-practice-sprawl.toml": TOML, "docs/x/plans/a.md": good()})
    _git(root, "checkout", "-q", "-b", "feature")
    (root / "docs/x/plans/a.md").write_text(
        f"# P\n\n{budget(services='1', over='1', reason=REASON)}\n{OWNER}\n{SEARCH_OK}",
        encoding="utf-8",
    )
    _commit_all(root, "approve it")
    assert main(["plan-lint", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "docs/x/plans/a.md: warning: approval added or changed" in out
    main(["check", "--root", str(root), "--no-update"])
    assert "WARN plan-approval docs/x/plans/a.md" in capsys.readouterr().out


def _log_merge_base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put a git on PATH that logs each ``merge-base`` call; return the log."""
    log, wrapper = tmp_path / "merge-base.log", tmp_path / "git"
    script = f'case "$*" in *merge-base*) echo x >> "{log}";; esac\n'
    wrapper.write_text(f'#!/bin/sh\n{script}exec {shutil.which("git")} "$@"\n')
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    log.write_text("", encoding="utf-8")
    return log


@pytest.mark.skipif(
    os.name != "posix", reason="the git stand-in is an extensionless shell script"
)
def test_check_finds_the_merge_base_once(
    git_repo: Callable[[dict[str, str]], Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Owner decision 50: diff-size and plan-lint share one merge base.
    root = git_repo(
        {"agent-practice-sprawl.toml": TOML.replace("\n[[", '\nbase = "main"\n[[', 1)}
    )
    _git(root, "branch", "-m", "main")
    _branch_with_bad_plan(root)
    log = _log_merge_base(tmp_path, monkeypatch)
    main(["check", "--root", str(root), "--no-update"])
    assert "FAIL plan docs/x/plans/new.md" in capsys.readouterr().out
    assert log.read_text(encoding="utf-8") == "x\n"


def test_inherited_git_variables_do_not_redirect_plan_lint(
    git_repo: Callable[[dict[str, str]], Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML})
    _git(root, "branch", "-m", "main")
    _branch_with_bad_plan(root)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "nowhere"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(tmp_path / "bogus-index"))
    assert main(["plan-lint", "--root", str(root)]) == 1
    assert f"docs/x/plans/new.md: {NO_OWNER}" in capsys.readouterr().out


def test_all_flag_looks_up_no_merge_base(
    git_repo: Callable[[dict[str, str]], Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML})
    _branch_with_bad_plan(root)
    log = _log_merge_base(tmp_path, monkeypatch)
    assert main(["plan-lint", "--root", str(root), "--all"]) == 1
    assert NO_OWNER in capsys.readouterr().out
    assert log.read_text(encoding="utf-8") == ""


def test_approval_lines_are_read_under_the_shared_deadline(
    git_repo: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML})
    _branch_with_bad_plan(root)
    real_git = gitcalls.run_git
    budgets: list[float | None] = []

    def watched(
        git_root: Path, *args: str, deadline: Deadline | None = None
    ) -> bytes | None:
        if args[0] == "show":
            budgets.append(None if deadline is None else deadline.left())
        return real_git(git_root, *args, deadline=deadline)

    monkeypatch.setattr(lint, "run_git", watched)
    assert main(["plan-lint", "--root", str(root)]) == 1
    assert budgets
    assert all(b is not None and b <= planlint.GIT_SECONDS for b in budgets)


def test_units_table_takes_agent_ops_columns_in_any_order(tmp_path: Path) -> None:
    head = "| id | title | modules | depends_on | skeleton | check | config_writes | tier |"
    plan = good(
        f"## Units\n\n{head}\n|{'---|' * 8}\n| u1 | a | b | | yes | t | `j` | T1 |\n"
    )
    assert lint_plan(plan, tmp_path) == []
    for extra in ("other", "tier"):
        (problem,) = lint_plan(plan.replace("| tier", f"| tier | {extra}"), tmp_path)
        assert problem.endswith(
            "then any of tier | mode | irreversibility | config_writes once each"
        )
