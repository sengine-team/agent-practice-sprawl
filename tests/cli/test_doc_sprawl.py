from __future__ import annotations

import os
import shlex
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.cli import main

if TYPE_CHECKING:
    from collections.abc import Callable


def test_doc_sprawl_inventory(
    git_repo: Callable[[dict[str, str]], Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = git_repo(
        {
            ".gitignore": "ignored.md\n",
            "docs/z.md": "# Invented guide\n",
            "docs/empty.md": "",
            "docs/gone.md": "old",
            "README.md": "# Different text\n",
        }
    )
    (root / "docs/gone.md").unlink()
    (root / "docs/a.MD").write_text("# Invented guide\n", encoding="utf-8")
    (root / "ignored.md").touch()
    (root / "linked.md").symlink_to("docs/z.md")
    before = {path: path.read_bytes() for path in root.glob("**/*") if path.is_file()}
    expected = [
        "4 Markdown files (read-only preview)",
        "  'README.md'",
        "  'docs/a.MD'",
        "  'docs/empty.md'",
        "  'docs/z.md'",
        "empty: 'docs/empty.md'",
        "identical bytes: 'docs/a.MD', 'docs/z.md'",
        "agent-practice-docs: no agent-practice-docs.toml",
    ]
    for _ in range(2):
        assert main(["doc-sprawl", "--root", str(root)]) == 0
        result = capsys.readouterr()
        assert result.out.splitlines() == expected
        assert result.err == ""
    assert {
        path: path.read_bytes() for path in root.glob("**/*") if path.is_file()
    } == before


@pytest.mark.parametrize("docs_available", [False, True])
def test_preview_lists_the_canonical_docs_command(
    git_repo: Callable[[dict[str, str]], Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    docs_available: bool,
) -> None:
    if os.name != "posix" and docs_available:
        pytest.skip("the agent-practice-docs stand-in is an extensionless shell script")
    root = git_repo(
        {"agent-practice-docs.toml": "schema_version = 1\n", "README.md": "# Example\n"}
    )
    git = shutil.which("git")
    assert git is not None
    if os.name == "posix":
        (tmp_path / "git").symlink_to(git)
        monkeypatch.setenv("PATH", str(tmp_path))
    else:
        monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{Path(git).parent}")
    marker = root / "agent-practice-docs-ran"
    if docs_available:
        tool = tmp_path / "agent-practice-docs"
        tool.write_text(f"#!/bin/sh\n: >{shlex.quote(str(marker))}\n", encoding="utf-8")
        tool.chmod(0o755)
    assert main(["doc-sprawl", "--root", str(root)]) == 0
    result = capsys.readouterr()
    assert result.err == ""
    lines = result.out.splitlines()
    assert lines[:2] == ["1 Markdown file (read-only preview)", "  'README.md'"]
    assert lines[2:] == [
        "agent-practice-docs preview: "
        + shlex.join(
            [
                "agent-practice-docs",
                "cleanup",
                "--repo",
                str(root),
                "--dry-run",
                "--json",
            ]
        )
        if docs_available
        else "agent-practice-docs: configured but unavailable on PATH"
    ]
    assert not marker.exists()


@pytest.mark.parametrize(
    ("configured", "available", "status", "diagnostic"),
    [
        (False, True, 2, "no agent-practice-docs.toml"),
        (True, False, 2, "configured but unavailable on PATH"),
        (True, True, 0, ""),
        (True, True, 7, "mocked Docgraph failure"),
    ],
)
def test_doc_sprawl_delegation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    *,
    configured: bool,
    available: bool,
    status: int,
    diagnostic: str,
) -> None:
    if os.name != "posix" and available:
        pytest.skip("the agent-practice-docs stand-in is an extensionless shell script")
    root = tmp_path / "Invented repo"
    root.mkdir()
    (root / ".nobackup").touch()
    if configured:
        (root / "agent-practice-docs.toml").touch()
    monkeypatch.setenv("PATH", str(tmp_path))
    if available:
        tool = tmp_path / "agent-practice-docs"
        tool.write_text(
            "#!/bin/sh\n"
            f'test "$#" -eq 5 && test "$1" = cleanup && test "$2" = --repo && '
            f'test "$3" = {shlex.quote(str(root))} && test "$4" = --dry-run && '
            'test "$5" = --json || exit 99\n'
            "printf '%s\\n' '{\"ok\":false,\"applied\":false}'\n"
            + ("echo 'mocked Docgraph failure' >&2\n" if status else "")
            + f"exit {status}\n",
            encoding="utf-8",
        )
        tool.chmod(0o755)
    assert main(["doc-sprawl", "--root", str(root), "--agent-practice-docs"]) == status
    result = capfd.readouterr()
    if configured and available:
        assert result.out == '{"ok":false,"applied":false}\n'
        assert result.err == (f"{diagnostic}\n" if diagnostic else "")
    else:
        assert result.out == ""
        assert (
            result.err
            == f"agent-practice-sprawl: error: agent-practice-docs: {diagnostic}\n"
        )


@pytest.mark.parametrize("filename", ["agentic-docs.toml", "docgraph.toml"])
def test_preview_requires_the_migrated_docs_config(
    filename: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / filename).touch()
    assert main(["doc-sprawl", "--root", str(tmp_path), "--agent-practice-docs"]) == 2
    assert "no agent-practice-docs.toml" in capsys.readouterr().err
