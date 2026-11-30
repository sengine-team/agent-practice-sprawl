"""init proposes generated and vendored globs; docs/ is not source by default."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.cli import main
from agent_practice_sprawl.config import load_config
from agent_practice_sprawl.files import tracked_files
from agent_practice_sprawl.measure import measure

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pytest

    type GitRepo = Callable[[dict[str, str]], Path]


def body(count: int) -> str:
    return "".join(f"line {i}\n" for i in range(count))


def sample_generated_files() -> dict[str, str]:
    return {
        "src/app.tsx": "export const a = 1;\n",
        "docs/templates/design_handoff_x/final/crop.jsx": body(900),
        "src/types/generated/book-tools.ts": body(1200),
        "proto/foo_pb2.py": body(30),
        "dist/bundle.js": body(40),
    }


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_init_proposes_generated_globs_for_what_it_finds(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo(sample_generated_files())
    code, out, err = run(capsys, "init", "--root", str(root))
    assert code == 0, err
    cfg = load_config(root)
    assert set(cfg.generated) == {
        "**/generated/**",
        "**/*_pb2.py",
        "dist/**",
        "docs/**/templates/**",
        "docs/**/*design_handoff*/**",
    }
    assert cfg.vendor == ()
    assert "generated" in out
    assert "dist/**" in out
    assert cfg.source == ("**/*.tsx",)


def test_init_proposes_vendor_globs_only_when_a_file_matches(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo({"src/a.py": "x = 1\n", "third_party/lib/b.py": "y = 1\n"})
    assert run(capsys, "init", "--root", str(root))[0] == 0
    cfg = load_config(root)
    assert cfg.vendor == ("third_party/**",)
    assert cfg.generated == ()


def test_check_counts_no_large_file_in_docs_or_generated(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    root = git_repo(sample_generated_files())
    assert run(capsys, "init", "--root", str(root))[0] == 0
    # The owner widens the source globs; docs/ still needs its own glob.
    wide = (
        (root / "agent-practice-sprawl.toml")
        .read_text(encoding="utf-8")
        .replace(
            'source = ["**/*.tsx"]',
            'source = ["**/*.tsx", "**/*.jsx", "**/*.ts", "**/*.js"]',
        )
    )
    (root / "agent-practice-sprawl.toml").write_text(wide, encoding="utf-8")
    cfg = load_config(root)
    assert tracked_files(root, cfg) == ["src/app.tsx"]
    assert measure(root, cfg).large_files == {}


def test_generated_files_are_ignored_even_without_docs(git_repo: GitRepo) -> None:
    root = git_repo({"src/a.py": "x = 1\n", "src/generated/big.py": body(900)})
    toml = (
        '[growth]\nmode = "observe"\nsource = ["**/*.py"]\ntests = []\n'
        'generated = ["**/generated/**"]\n'
    )
    (root / "agent-practice-sprawl.toml").write_text(toml, encoding="utf-8")
    cfg = load_config(root)
    assert tracked_files(root, cfg) == ["src/a.py"]
    result = measure(root, cfg)
    assert result.large_files == {}
    assert sum(result.module_lines.values()) == 1


def test_docs_glob_in_source_still_counts_docs_files(git_repo: GitRepo) -> None:
    root = git_repo({"src/a.py": "x = 1\n", "docs/conf.py": "y = 1\n"})
    toml = '[growth]\nmode = "observe"\nsource = ["**/*.py"]\ntests = []\n'
    (root / "agent-practice-sprawl.toml").write_text(toml, encoding="utf-8")
    assert tracked_files(root, load_config(root)) == ["src/a.py"]
    explicit = toml.replace('["**/*.py"]', '["src/**/*.py", "docs/**/*.py"]')
    (root / "agent-practice-sprawl.toml").write_text(explicit, encoding="utf-8")
    assert tracked_files(root, load_config(root)) == ["docs/conf.py", "src/a.py"]


def write_toml(root: Path, source: str, extra: str = "") -> None:
    toml = f'[growth]\nmode = "observe"\nsource = {source}\ntests = []\n{extra}'
    (root / "agent-practice-sprawl.toml").write_text(toml, encoding="utf-8")


def test_vendor_glob_drops_a_file_from_lines_and_large_files(
    git_repo: GitRepo,
) -> None:
    root = git_repo({"src/a.py": "x = 1\n", "third_party/big.py": body(900)})
    write_toml(root, '["**/*.py"]', 'vendor = ["third_party/**"]\n')
    result = measure(root, load_config(root))
    assert result.large_files == {}
    assert sum(result.module_lines.values()) == 1


def test_check_announces_files_left_out(
    git_repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    files = {"src/a.py": "x = 1\n", "docs/conf.py": "y = 1\n", "docs/b.py": "z = 1\n"}
    files.update({"gen/g.py": "g = 1\n", "vendor/v.py": "v = 1\n"})
    root = git_repo(files)
    write_toml(root, '["**/*.py"]', 'generated = ["gen/**"]\nvendor = ["vendor/**"]\n')
    notes = measure(root, load_config(root)).extra["left-out-notes"]
    assert notes == [
        "2 files under docs/ are not counted as source; add a docs/ glob to count them",
        "2 generated or vendored files are not counted",
    ]
    code, out, err = run(capsys, "check", "--root", str(root), "--no-update")
    assert code == 0, err
    assert "2 files under docs/ are not counted as source" in out
    assert "2 generated or vendored files are not counted" in out
    code, out, _ = run(capsys, "check", "--root", str(root), "--format", "json")
    assert "left-out-notes" in out


def test_check_says_nothing_when_nothing_is_left_out(git_repo: GitRepo) -> None:
    root = git_repo({"src/a.py": "x = 1\n", "docs/conf.py": "y = 1\n"})
    write_toml(root, '["src/**/*.py", "docs/**/*.py"]')
    assert "left-out-notes" not in measure(root, load_config(root)).extra
