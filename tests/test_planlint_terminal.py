from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.plans import lint as plan_lint, rules
from agent_practice_sprawl.readers import gitcalls
from test_planlint import OWNER, _commit_all, _git
from test_planlint_modules import BUDGETS, CROSS, FILES, plan

if TYPE_CHECKING:
    from agent_practice_sprawl.readers.gitcalls import Deadline

PATH = "docs/plans/terminal.md"
BODY = plan() + "\n## Decisions\n"
ACTIVE = "---\nkind: plan\n\n  # Lifecycle\nstatus: active\n---\n"
RETIRED = ACTIVE.replace("active", "retired")
SKIP = "test impact and module budgets skipped"
RepoFactory = Callable[[str | None], Path]
Lint = Callable[[Path, str, bool], str]


@pytest.fixture
def terminal_repo(
    git_repo: Callable[[dict[str, str]], Path],
) -> Callable[[str | None], Path]:
    def make(base: str | None = ACTIVE + BODY) -> Path:
        files = dict(FILES)
        files["agent-practice-sprawl.toml"] = FILES[
            "agent-practice-sprawl.toml"
        ].replace("[growth]", '[growth]\nbase = "comparison"')
        if base is not None:
            files[PATH] = base
        root = git_repo(files)
        (root / PATH).parent.mkdir(parents=True, exist_ok=True)
        _git(root, "branch", "comparison")
        _git(root, "checkout", "-qb", "work")
        return root

    return make


def write(root: Path, text: str) -> None:
    (root / PATH).write_bytes(text.encode())


@pytest.fixture
def lint(
    capsys: pytest.CaptureFixture[str],
) -> Callable[[Path, str, bool], str]:
    def run(root: Path, mode: str = "", skipped: bool = False) -> str:
        args = ["plan-lint", "--root", str(root)]
        if mode:
            args.append(mode)
        main(args)
        out = capsys.readouterr().out
        assert (CROSS in out) is not skipped
        assert out.count(SKIP) == int(skipped)
        return out

    return run


@pytest.mark.parametrize(
    "status", ["implemented", "superseded", "retired", "abandoned"]
)
@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_status_only(
    terminal_repo: RepoFactory, lint: Lint, status: str, ending: str
) -> None:
    root = terminal_repo((ACTIVE + BODY).replace("\n", ending))
    write(root, (ACTIVE.replace("active", status) + BODY).replace("\n", ending))
    assert f"warning: {status}" in lint(root, "", True)
    write(root, (ACTIVE + BODY + "Changed decision\n").replace("\n", ending))
    assert CROSS in lint(root, "", False)


@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_agent_practice_docs_front_matter(
    terminal_repo: RepoFactory, lint: Lint, ending: str
) -> None:
    front = (
        "---\nStatus: {}\nOwner: maintainers\nLast verified: 2026-12-21\nSupersedes: N/A\n"
        "Promotes to: docs/a.md\nDisposition: Moves x into layers, splits y.\n---\n"
    )
    root = terminal_repo((front.format("draft") + BODY).replace("\n", ending))
    write(root, (front.format("implemented") + BODY).replace("\n", ending))
    assert "warning: implemented" in lint(root, "", True)


@pytest.mark.parametrize(
    "front",
    [
        "",
        "status: retired\n",
        "\n" + RETIRED,
        " " + RETIRED,
        "\ufeff" + RETIRED,
        "~~~\n" + RETIRED + "~~~\n",
        "---\nkind: plan\n---\nstatus: retired\n",
        "---\nmeta:\n  status: retired\n---\n",
        RETIRED.replace("status: retired", "status: |\n  retired"),
        RETIRED.replace("kind: plan", "status: retired"),
        RETIRED.replace("kind: plan", "status: active"),
        RETIRED.replace("kind: plan", "kind: [plan]"),
        RETIRED.replace("kind: plan", "kind: !tag plan"),
        RETIRED.replace("kind: plan", "kind: *alias"),
        RETIRED.replace("kind: plan", "kind: 'plan'"),
        RETIRED.replace("# Lifecycle", "# Lifecycle\rstatus: active"),
        RETIRED.replace("retired", "Retired"),
        RETIRED.replace("kind: plan", "Status: retired"),
        RETIRED.replace("kind: plan", "Status: active"),
        RETIRED.replace("kind: plan", "status : active"),
        RETIRED.replace("kind: plan", "Status : active"),
        RETIRED.replace("kind: plan", "k" * 200 + ": plan"),
        RETIRED.replace("kind: plan", "Note: a: b"),
        RETIRED.replace("kind: plan", "Note: split\n  status: active"),
        RETIRED.replace("status: retired", "status: retired # was active"),
        RETIRED.replace("status: retired", "status: retired, active"),
        RETIRED[:-4],
        RETIRED[:-4] + "...\n",
        "--- \n" + RETIRED[4:],
        RETIRED[:-1] + " \n",
        RETIRED + "\n---\n",
    ],
)
def test_invalid_front_matter(
    terminal_repo: RepoFactory, lint: Lint, front: str
) -> None:
    root = terminal_repo(ACTIVE + BODY)
    write(root, front + BODY)
    assert CROSS in lint(root, "", False)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("| u1 | a", "| u1 | revised"),
        ("| core | 20", "| core | 21"),
        ("## Units", "## Units revised"),
        ("## Module budgets", "## module budgets"),
        (BUDGETS, ""),
        ("| u1 | a", "| u1 | a "),
        ("## Units\n", "## Units\r\n"),
        ("## Decisions", "## Units again\n\n## Decisions"),
        ("## Decisions", "## Module budgets again\n\n## Decisions"),
        ("## Decisions", "## Decisions\n\n```\n"),
        ("## Decisions", "## Decisions\n\n````text\n```\n"),
        ("## Decisions", "## Decisions\n\n```text\n```not a closer\n"),
    ],
)
def test_changed_sections(
    terminal_repo: RepoFactory, lint: Lint, before: str, after: str
) -> None:
    root = terminal_repo(ACTIVE + BODY)
    write(root, RETIRED + BODY.replace(before, after))
    assert CROSS in lint(root, "", False)


def test_fenced_heading_and_edit(terminal_repo: RepoFactory, lint: Lint) -> None:
    fence = "~~~text\n## Units fake\nexample\n~~~\n"
    body = BODY.replace("## Decisions", fence + "\n## Decisions")
    root = terminal_repo(ACTIVE + body)
    write(root, RETIRED + body)
    assert SKIP in lint(root, "", True)
    write(root, RETIRED + body.replace("example", "revised"))
    assert CROSS in lint(root, "", False)


def test_added_and_absent_budget(terminal_repo: RepoFactory, lint: Lint) -> None:
    body = BODY.replace(BUDGETS, "")
    root = terminal_repo(ACTIVE + body)
    write(root, RETIRED + body)
    assert SKIP in lint(root, "", True)
    write(root, RETIRED + BODY)
    assert CROSS in lint(root, "", False)


def test_all_uses_head_and_default_uses_merge_base(
    terminal_repo: RepoFactory, lint: Lint
) -> None:
    root = terminal_repo(ACTIVE + BODY)
    committed = RETIRED + BODY.replace("| u1 | a", "| u1 | revised")
    write(root, committed)
    _commit_all(root, "Change Units and retire")
    assert CROSS in lint(root, "", False)
    assert SKIP in lint(root, "--all", True)
    write(root, committed.replace("revised", "uncommitted"))
    assert CROSS in lint(root, "--all", False)
    _git(root, "add", PATH)
    assert CROSS in lint(root, "--all", False)


def test_default_falls_back_to_head(terminal_repo: RepoFactory, lint: Lint) -> None:
    root = terminal_repo(ACTIVE + BODY)
    _git(root, "branch", "-D", "comparison")
    write(root, RETIRED + BODY)
    assert SKIP in lint(root, "", True)


def test_missing_comparison_path(terminal_repo: RepoFactory, lint: Lint) -> None:
    root = terminal_repo(None)
    write(root, RETIRED + BODY)
    assert CROSS in lint(root, "--all", False)
    _git(root, "add", PATH)
    assert CROSS in lint(root, "--all", False)
    _commit_all(root, "Add terminal plan")
    assert CROSS in lint(root, "", False)


@pytest.mark.parametrize("result", ["empty", "failed", "timeout", "invalid UTF-8"])
def test_unusable_comparison_blob(
    terminal_repo: RepoFactory, lint: Lint, monkeypatch: pytest.MonkeyPatch, result: str
) -> None:
    root = terminal_repo(ACTIVE + BODY)
    write(root, RETIRED + BODY)
    git = gitcalls.run_git

    def run(root: Path, *args: str, deadline: Deadline | None = None) -> bytes | None:
        if args[0] != "show":
            return git(root, *args, deadline=deadline)
        if result == "timeout" and deadline is not None:
            deadline.ran_out = True
        return {"empty": b"", "invalid UTF-8": b"\xff"}.get(result)

    monkeypatch.setattr(plan_lint, "run_git", run)
    assert CROSS in lint(root, "", False)


@pytest.mark.parametrize(
    ("body", "findings"),
    [
        (BODY.replace("| 3 | 1 |", "| 3 | 9 |"), ("new modules or packages",)),
        (
            BODY.replace(
                "not needed: nothing similar exists in stdlib", "[report](missing.md)"
            ),
            ("library search link not found",),
        ),
        (BODY + "[NEEDS CLARIFICATION]\n", ("marker left on line",)),
        (
            BODY.replace("| id | title", "| typo | title"),
            ('"## Units" table must have columns',),
        ),
        (
            BODY.replace("core, tests.core", "core, unknown"),
            ('names module "unknown"',),
        ),
        (
            BODY + "## Progress\n",
            tuple(
                f'needs a "## {name}" section'
                for name in ("Surprises", "Decision log", "Outcomes")
            ),
        ),
    ],
)
def test_other_rules_still_fail(
    terminal_repo: RepoFactory, lint: Lint, body: str, findings: tuple[str, ...]
) -> None:
    root = terminal_repo(ACTIVE + body)
    write(root, RETIRED + body)
    out = lint(root, "", True)
    for finding in findings:
        assert f"{PATH}: " in out
        assert any(
            line.startswith(f"{PATH}: ") and "warning:" not in line and finding in line
            for line in out.splitlines()
        )


def test_approval_compares_against_selected_commit(
    terminal_repo: RepoFactory, lint: Lint
) -> None:
    root = terminal_repo(ACTIVE + BODY)
    write(root, RETIRED + BODY + OWNER + "\n")
    assert "approval added or changed" in lint(root, "", True)
    _commit_all(root, "Retire with approval")
    assert "approval added or changed" in lint(root, "", True)
    assert "approval added or changed" not in lint(root, "--all", True)


def test_direct_lint_defaults_to_full_checks(terminal_repo: RepoFactory) -> None:
    assert CROSS in rules.lint_plan(RETIRED + BODY, terminal_repo(ACTIVE + BODY))
