from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.cli import main
from agent_practice_sprawl.config import load_config
from agent_practice_sprawl.decisions.front_matter import FrontMatter, parse_front_matter
from agent_practice_sprawl.decisions.lint import lint_adrs

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest

TOML = '[growth]\nmode = "observe"\n'
REJECTED = (
    '[[rejected]]\nname = "queue"\npaths = ["src/queue/**", "src/q.py"]\n'
    'decision = "no queue"\n'
)


def record(status: str = "accepted", extra: str = "", date: str = "2026-11-23") -> str:
    return f"---\nstatus: {status}\ndate: {date}\n{extra}---\n\n# Title\n"


def repo(
    git_repo: Callable[[dict[str, str]], Path],
    adrs: dict[str, str],
    toml: str = TOML,
) -> Path:
    files = {"agent-practice-sprawl.toml": toml}
    files.update({f"docs/adr/{name}": text for name, text in adrs.items()})
    return git_repo(files)


def lint(root: Path) -> list[str]:
    return lint_adrs(root, load_config(root))


def test_good_records_pass(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = repo(
        git_repo,
        {
            "0001-first.md": record("superseded", "superseded_by: 0002\n"),
            "0002-second.md": record(),
            "README.md": "# index\n",
            "template.md": "no front matter",
        },
    )
    assert lint(root) == []


def test_no_adr_folder_checks_nothing(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = git_repo({"agent-practice-sprawl.toml": TOML})
    assert lint(root) == []


def test_duplicate_number_fails(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = repo(
        git_repo,
        {"0003-a.md": record(), "0003-b.md": record(), "0004-c.md": record()},
    )
    assert lint(root) == [
        "docs/adr/0003-b.md: number 0003 is also used by 0003-a.md; "
        "renumber one (next free number is 0005)"
    ]


def test_bad_names_fail(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = repo(git_repo, {"12-short.md": record(), "0001_Under.md": record()})
    assert lint(root) == [
        "docs/adr/0001_Under.md: name must be NNNN-kebab-title.md",
        "docs/adr/12-short.md: name must be NNNN-kebab-title.md",
    ]


def test_bad_status_and_date_fail(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = repo(
        git_repo,
        {
            "0001-a.md": record("done"),
            "0002-b.md": record(date="2026-13-40"),
            "0003-c.md": "# no front matter\n",
        },
    )
    assert lint(root) == [
        "docs/adr/0001-a.md: status must be one of proposed, accepted, "
        "superseded, rejected, found 'done'",
        "docs/adr/0002-b.md: date must be YYYY-MM-DD, found '2026-13-40'",
        "docs/adr/0003-c.md: missing front matter between --- lines",
    ]


def test_superseded_target_missing_fails(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = repo(
        git_repo,
        {
            "0001-a.md": record("superseded", "superseded_by: 0009\n"),
            "0002-b.md": record("superseded"),
            "0003-c.md": record("superseded", "superseded_by: 0003\n"),
        },
    )
    assert lint(root) == [
        "docs/adr/0001-a.md: superseded_by 0009 names no record in docs/adr",
        "docs/adr/0002-b.md: superseded needs superseded_by: NNNN, found 'none'",
        "docs/adr/0003-c.md: superseded_by names the record itself",
    ]


def test_rejected_paths_must_match_sprawl_rejected(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    inline = "paths: [src/q.py, 'src/queue/**']\n"
    listed = "paths:\n  - src/queue/**\n  - src/q.py\n"
    root = repo(
        git_repo,
        {
            "0001-a.md": record("rejected", inline),
            "0002-b.md": record("rejected", listed),
            "0003-c.md": record("rejected", "paths:\n  - src/other/**\n"),
            "0004-d.md": record("rejected"),
        },
        TOML + REJECTED,
    )
    assert lint(root) == [
        "docs/adr/0003-c.md: rejected paths ['src/other/**'] are not within any "
        "[[rejected]] entry in agent-practice-sprawl.toml; add the paths to an entry or name "
        "one with `rejected: <name>`"
    ]


def test_unreadable_record_fails(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = repo(git_repo, {"0001-a.md": record()})
    (root / "docs/adr/0001-a.md").write_bytes(b"\xff\xfe\x00bad")
    assert lint(root) == ["docs/adr/0001-a.md: record is not readable: not valid UTF-8"]


def test_front_matter_ignores_unknown_keys_and_comments() -> None:
    text = "---\n# note\nstatus: 'accepted'\ntags: [a]\nextra:\n---\nbody"
    assert parse_front_matter(text) == FrontMatter(
        {"status": "accepted", "tags": "[a]", "extra": ""}, (), (), {"tags": ("a",)}
    )
    assert parse_front_matter("---\nstatus: x\n") is None


def test_adr_lint_command_and_check(
    git_repo: Callable[[dict[str, str]], Path], capsys: pytest.CaptureFixture[str]
) -> None:
    root = repo(git_repo, {"0001-a.md": record("done")})
    assert main(["adr-lint", "--root", str(root)]) == 1
    assert "docs/adr/0001-a.md: status must be" in capsys.readouterr().out
    main(["check", "--root", str(root), "--no-update"])
    out = capsys.readouterr().out
    assert "adr" in out
    assert "docs/adr/0001-a.md" in out
    (root / "docs/adr/0001-a.md").write_text(record(), encoding="utf-8")
    assert main(["adr-lint", "--root", str(root)]) == 0


def test_bom_and_trailing_comments(git_repo: Callable[[dict[str, str]], Path]) -> None:
    text = (
        "\ufeff---\nstatus: rejected # why\ndate: 2026-11-23 # d\n"
        "paths:\n  - src/q.py # x\n---\n"
    )
    root = repo(git_repo, {"0001-a.md": text}, TOML + REJECTED)
    assert lint(root) == []
    parsed = parse_front_matter("---\npaths: [a, 'b #c'] # t\nk: \"v # q\" # z\n---\n")
    assert parsed == FrontMatter(
        {"k": "v # q"}, ("a", "b #c"), (), {"paths": ("a", "b #c")}
    )


def test_rejected_subset_and_named_entry(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    root = repo(
        git_repo,
        {
            "0001-a.md": record("rejected", "paths: [src/q.py]\n"),
            "0002-b.md": record("rejected", "rejected: queue\npaths: [src/q.py]\n"),
            "0003-c.md": record("rejected", "rejected: queue\npaths: [src/z.py]\n"),
            "0004-d.md": record("rejected", "rejected: nope\n"),
            "0005-e.md": record("rejected", "rejected: queue\n"),
        },
        TOML + REJECTED,
    )
    assert lint(root) == [
        "docs/adr/0003-c.md: paths are not all listed by [[rejected]] queue in agent-practice-sprawl.toml",
        "docs/adr/0004-d.md: rejected: nope names no [[rejected]] entry in agent-practice-sprawl.toml",
    ]


def test_duplicate_key_fails(git_repo: Callable[[dict[str, str]], Path]) -> None:
    root = repo(
        git_repo,
        {
            "0001-a.md": "---\nstatus: accepted\nstatus: proposed\ndate: 2026-11-23\n---\n"
        },
    )
    assert lint(root) == ['docs/adr/0001-a.md: duplicate key "status"']


def test_list_keys_parse_in_both_forms() -> None:
    text = (
        "---\nstatus: accepted\napplies_to: [src/a.py, 'tests/**']\n"
        "enforced_by:\n  - section:size-warnings # s\n  - test:tests/t.py::test_x\n"
        "date: 2026-12-02\n---\n"
    )
    parsed = parse_front_matter(text)
    assert parsed is not None
    assert parsed.lists == {
        "applies_to": ("src/a.py", "tests/**"),
        "enforced_by": ("section:size-warnings", "test:tests/t.py::test_x"),
    }
    assert parsed.fields["date"] == "2026-12-02"
    assert parsed.paths == ()


def test_enforced_by_type_is_checked(
    git_repo: Callable[[dict[str, str]], Path],
) -> None:
    good = (
        "enforced_by: [section:adr, rule:no-x, test:tests/t.py, "
        "test:tests/t.py::test_y, lint:ruff:E501, manual:review]\n"
    )
    bad = "enforced_by:\n  - check:foo\n  - lint:ruff\n  - section:\n"
    root = repo(
        git_repo, {"0001-a.md": record(extra=good), "0002-b.md": record(extra=bad)}
    )
    tail = "must be section:, rule:, test:, lint:<tool>:<code> or manual: with a value"
    assert lint(root) == [
        f"docs/adr/0002-b.md: enforced_by id 'check:foo' {tail}",
        f"docs/adr/0002-b.md: enforced_by id 'lint:ruff' {tail}",
        f"docs/adr/0002-b.md: enforced_by id 'section:' {tail}",
    ]
