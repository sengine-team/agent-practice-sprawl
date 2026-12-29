"""Unit and integration tests for deterministic net-negative module split verification."""

from __future__ import annotations

import json
import subprocess
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline, save_baseline
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.config import load_config
from agent_practice_sprawl.guardrails import detect_weakenings
from agent_practice_sprawl.guardrails.coverage import glob_covered_by
from agent_practice_sprawl.names import APPROVAL_CONTEXT_ENV, APPROVAL_ROOT_ENV

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

type GitRepo = Callable[[dict[str, str]], Path]

HEADER = """[growth]
mode = "enforce"
cyclomatic_limit = 15
dup_min_lines = 8

[guardrails]
max_exceptions = 5
max_accepted = 5

[hard_limits]
hard_max_cyclomatic = 30
hard_max_function_lines = 200
hard_max_module_lines = 2500
hard_max_exceptions = 10

[hard_limits.languages.python]
hard_max_cyclomatic = 25

[hygiene]
require_files = ["AGENTS.md"]
pytest_timeout = true
"""

BASE_CORE = (
    HEADER
    + """
[[module]]
name = "core"
paths = ["src/**"]
budget_lines = 100
reason = "initial core charter"
owns = "Core domain"
capabilities = ["subprocess"]
consumers = ["app"]
"""
)


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _stub_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "LIZARD",
        "JSCPD",
        "GRIMP",
        "DEPCRUISE",
        "RUFF",
        "PYDOCLINT",
        "COMPLEXIPY",
    ):
        monkeypatch.setenv(f"AGENT_PRACTICE_SPRAWL_{name}", "/nonexistent")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ASTGREP", "true")
    monkeypatch.delenv(APPROVAL_CONTEXT_ENV, raising=False)
    monkeypatch.delenv(APPROVAL_ROOT_ENV, raising=False)


def _setup(
    git_repo: GitRepo,
    extra_files: dict[str, str] | None = None,
    toml: str = BASE_CORE,
) -> Path:
    files = {
        "AGENTS.md": "# a\n",
        "src/api/a.py": "x = 1\n",
        "src/db/b.py": "y = 2\n",
        "agent-practice-sprawl.toml": toml,
        **(extra_files or {}),
    }
    root = git_repo(files)
    save_baseline(
        root,
        Baseline(
            sections={"functions": {}, "clones": {}, "edges": {}, "exceptions": {}}
        ),
    )
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "baseline")
    return root


def _mod(
    name: str,
    paths: list[str],
    budget: int,
    *,
    tests: list[str] | None = None,
    caps: list[str] | None = None,
    consumers: list[str] | None = None,
) -> str:
    lines = [
        "\n[[module]]",
        f'name = "{name}"',
        f"paths = {json.dumps(paths)}",
        *([] if tests is None else [f"tests = {json.dumps(tests)}"]),
        f"budget_lines = {budget}",
        'reason = "cohesive split module"',
        f'owns = "Owns {name}"',
        f"capabilities = {json.dumps([] if caps is None else caps)}",
        f"consumers = {json.dumps([] if consumers is None else consumers)}",
    ]
    return "\n".join(lines) + "\n"


@pytest.mark.parametrize(
    ("child", "parent", "expected"),
    [
        ("src/api/**", "src/**", True),
        ("src/a.py", "src/**", True),
        ("src/**", "src/**", True),
        ("src/a.py", "src/*.py", True),
        ("src/api/*.py", "src/**/*.py", True),
        ("src/api/**/*.py", "src/**/*.py", True),
        ("src/**", "src/*", False),
        ("src/**", "src/api/**", False),
        ("src/../other/a.py", "src/**", False),
        ("src/api/**", "src/**/*.py", False),
        ("other/**", "src/**", False),
    ],
)
def test_glob_covered_by_soundness(child: str, parent: str, expected: bool) -> None:
    assert glob_covered_by(child, parent) is expected


@pytest.mark.parametrize(
    ("b1", "b2", "kind_label", "delta_str"),
    [
        (45, 45, "net-negative", "-10"),
        (50, 50, "budget-preserving", "0"),
    ],
)
def test_valid_replacement_split_passes_check_and_split_check_without_approval(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    b1: int,
    b2: int,
    kind_label: str,
    delta_str: str,
) -> None:
    _stub_tools(monkeypatch)
    root = _setup(git_repo)
    split_toml = (
        HEADER
        + _mod("core.api", ["src/api/**"], b1, caps=[], consumers=["app"])
        + _mod(
            "core.db", ["src/db/**"], b2, caps=["subprocess"], consumers=["core.api"]
        )
    )
    (root / "agent-practice-sprawl.toml").write_text(split_toml, encoding="utf-8")

    code = main(["check", "--root", str(root), "--no-update"])
    out = capsys.readouterr().out
    assert code == 0
    assert "FAIL limit-weakening" not in out
    assert (
        f"INFO module-split core -> core.api, core.db: verified {kind_label} split "
        f"(budget 100 -> {b1 + b2}, delta {delta_str})"
    ) in out

    # JSON check carries guardrail-notes and zero limit-weakening findings.
    code_json = main(["check", "--root", str(root), "--no-update", "--format", "json"])
    payload = json.loads(capsys.readouterr().out)
    assert code_json == 0
    assert [f for f in payload["findings"] if f["kind"] == "limit-weakening"] == []
    assert any(
        "verified" in n for n in payload["measurement"]["extra"]["guardrail-notes"]
    )

    # Dedicated split-check CLI helper reports exact verified totals (text + JSON).
    assert main(["split-check", "--root", str(root)]) == 0
    text_out = capsys.readouterr().out
    assert (
        f"VERIFIED split core: core.api ({b1}) + core.db ({b2}) = {b1 + b2} <= 100"
        in text_out
    )
    assert main(["split-check", "--root", str(root), "--format", "json"]) == 0
    sc_json = json.loads(capsys.readouterr().out)
    assert sc_json["ok"] is True
    assert sc_json["verified_splits"][0]["delta"] == (b1 + b2) - 100


def test_valid_carve_out_split_with_sibling_consumers_and_git_mv(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _stub_tools(monkeypatch)
    root = _setup(
        git_repo,
        extra_files={"src/legacy.py": "z = 3\n"},
    )
    # Move legacy.py into src/db/ while carving out core.db before core.
    _git(root, "mv", "src/legacy.py", "src/db/legacy.py")
    carve_toml = (
        HEADER
        + _mod("core.db", ["src/db/**"], 45, caps=["subprocess"], consumers=["core"])
        + _mod("core", ["src/**"], 50, caps=[], consumers=["app"])
    )
    (root / "agent-practice-sprawl.toml").write_text(carve_toml, encoding="utf-8")
    code = main(["check", "--root", str(root), "--no-update"])
    out = capsys.readouterr().out
    assert code == 0
    assert "verified net-negative split (budget 100 -> 95, delta -5)" in out


def test_valid_test_module_and_multi_parent_split(
    git_repo: GitRepo,
) -> None:
    hdr = HEADER.replace(
        'mode = "enforce"\n', 'mode = "enforce"\ntests = ["tests/**"]\n'
    )
    toml = (
        hdr
        + _mod("core", ["src/**"], 100, caps=[], consumers=[])
        + _mod("tests.core", [], 120, tests=["tests/core/**"], caps=[], consumers=[])
    )
    root = _setup(
        git_repo,
        extra_files={
            "tests/core/test_a.py": "def test_a(): assert True\n",
            "tests/core/test_b.py": "def test_b(): assert True\n",
        },
        toml=toml,
    )
    after = (
        hdr
        + _mod("core.api", ["src/api/**"], 45)
        + _mod("core.db", ["src/db/**"], 50)
        + _mod("tests.core.a", [], 55, tests=["tests/core/test_a.py"])
        + _mod("tests.core.b", [], 60, tests=["tests/core/test_b.py"])
    )
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    assert report.items == ()
    assert len(report.verified_splits) == 2
    assert sum(s.delta for s in report.verified_splits) == -10


def test_sneaky_net_positive_splits_and_injections_fail_closed(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _stub_tools(monkeypatch)
    two_mods = BASE_CORE + _mod("other", ["other/**"], 500, caps=[], consumers=[])
    root = _setup(git_repo, extra_files={"other/o.py": "o = 1\n"}, toml=two_mods)

    cases = [
        # 1. Replacement split sum 110 > 100
        (
            HEADER
            + _mod("core.api", ["src/api/**"], 60)
            + _mod("core.db", ["src/db/**"], 50)
            + _mod("other", ["other/**"], 500),
            "module.core.split",
        ),
        # 2. Carve-out split: core lowered 100 -> 70, core.db added at 40 => 110 > 100
        (
            HEADER
            + _mod("core.db", ["src/db/**"], 40)
            + _mod("core", ["src/**"], 70)
            + _mod("other", ["other/**"], 500),
            "module.core.split",
        ),
        # 3. Cross-subsidy: core split 110 > 100 while cutting unrelated other 500 -> 400
        (
            HEADER
            + _mod("core.api", ["src/api/**"], 60)
            + _mod("core.db", ["src/db/**"], 50)
            + _mod("other", ["other/**"], 400),
            "module.core.split",
        ),
        # 4. Sneaky module injection overlapping prior module paths with widened globs
        (
            HEADER
            + _mod("sneaky", ["src/api/**", "extra/**"], 50)
            + _mod("core", ["src/**"], 100)
            + _mod("other", ["other/**"], 500),
            "module.sneaky.budget_lines",
        ),
        # 5. Sneaky carve-out injection keeping parent budget unchanged (100 + 50 = 150)
        (
            HEADER
            + _mod("core.api", ["src/api/**"], 50)
            + _mod("core", ["src/**"], 100)
            + _mod("other", ["other/**"], 500),
            "module.core.split",
        ),
        # 6. 1-to-1 replacement (not a split into >= 2 modules)
        (
            HEADER + _mod("core_v2", ["src/**"], 90) + _mod("other", ["other/**"], 500),
            "module.core.split",
        ),
        # 6. Kept parent widens paths during a carve-out split
        (
            HEADER
            + _mod("core.db", ["src/db/**"], 40)
            + _mod("core", ["src/**", "extra/**"], 50)
            + _mod("other", ["other/**"], 500),
            "module.core.paths",
        ),
    ]
    for mutated, expected_id in cases:
        (root / "agent-practice-sprawl.toml").write_text(mutated, encoding="utf-8")
        assert main(["check", "--root", str(root), "--no-update"]) == 1
        out = capsys.readouterr().out
        assert f"FAIL limit-weakening {expected_id}" in out
        assert main(["split-check", "--root", str(root)]) == 1
        sc_out = capsys.readouterr().out
        assert f"BLOCKED {expected_id}" in sc_out


def test_path_drop_cheating_and_hidden_unassigned_growth_fail_closed(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _stub_tools(monkeypatch)
    # 1. Dropping existing src/extra.py during split
    root = _setup(git_repo, extra_files={"src/extra.py": "e = 1\n"})
    split_drop = (
        HEADER
        + _mod("core.api", ["src/api/**"], 45)
        + _mod("core.db", ["src/db/**"], 45)
    )
    (root / "agent-practice-sprawl.toml").write_text(split_drop, encoding="utf-8")
    assert main(["check", "--root", str(root), "--no-update"]) == 1
    out = capsys.readouterr().out
    assert "FAIL limit-weakening module.core.split" in out
    assert "dropped src/extra.py" in out

    # 2. Moving src/extra.py out to unbudgeted orphan/ during split (hidden unassigned growth)
    (root / "orphan").mkdir()
    _git(root, "mv", "src/extra.py", "orphan/extra.py")
    assert main(["check", "--root", str(root), "--no-update"]) == 1
    out2 = capsys.readouterr().out
    assert "FAIL limit-weakening module.unassigned" in out2
    assert "hidden unassigned growth: orphan/extra.py" in out2

    # 3. Narrowing an unsplit module's paths to drop a file into unassigned
    _git(root, "reset", "--hard", "HEAD")
    narrowed = BASE_CORE.replace('paths = ["src/**"]', 'paths = ["src/api/**"]')
    (root / "agent-practice-sprawl.toml").write_text(narrowed, encoding="utf-8")
    assert main(["check", "--root", str(root), "--no-update"]) == 1
    out3 = capsys.readouterr().out
    assert "FAIL limit-weakening module.core.paths" in out3
    assert "dropped" in out3

    # 4. Creating an untracked file under old paths and excluding it from split children
    _git(root, "reset", "--hard", "HEAD")
    (root / "src" / "extra.py").unlink()
    (root / "src" / "untracked_sneak.py").write_text("u = 9\n", encoding="utf-8")
    (root / "agent-practice-sprawl.toml").write_text(split_drop, encoding="utf-8")
    assert main(["check", "--root", str(root), "--no-update"]) == 1
    out4 = capsys.readouterr().out
    assert "dropped src/untracked_sneak.py" in out4


def test_path_drop_fallthrough_to_wider_existing_module_fails_closed(
    git_repo: GitRepo,
) -> None:
    fall_toml = (
        HEADER + _mod("core", ["src/core/**"], 100) + _mod("catchall", ["src/**"], 500)
    )
    root = _setup(
        git_repo,
        extra_files={
            "src/core/a.py": "a = 1\n",
            "src/core/b.py": "b = 2\n",
            "src/core/sneak.py": "s = 3\n",
        },
        toml=fall_toml,
    )
    fall_split = (
        HEADER
        + _mod("core.a", ["src/core/a.py"], 45)
        + _mod("core.b", ["src/core/b.py"], 45)
        + _mod("catchall", ["src/**"], 500)
    )
    (root / "agent-practice-sprawl.toml").write_text(fall_split, encoding="utf-8")
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    assert any("dropped src/core/sneak.py" in w.after for w in report.items)


def test_empty_child_charter_widening_and_hard_limit_tampering_fail_closed(
    git_repo: GitRepo,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _stub_tools(monkeypatch)
    root = _setup(git_repo)

    # 1. Empty phantom split child matches 0 files
    empty_child = (
        HEADER
        + _mod("core.api", ["src/**"], 50)
        + _mod("core.ghost", ["src/ghost/**"], 40)
    )
    (root / "agent-practice-sprawl.toml").write_text(empty_child, encoding="utf-8")
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    assert any(w.identity == "module.core.ghost.paths" for w in report.items)

    # 2. Charter widening (network capability + unrelated consumer) during budget-preserving split
    widened = (
        HEADER
        + _mod("core.api", ["src/api/**"], 45, caps=["network"], consumers=["app"])
        + _mod("core.db", ["src/db/**"], 45, caps=[], consumers=["other"])
        + _mod("other", ["other/**"], 0)
    )
    (root / "agent-practice-sprawl.toml").write_text(widened, encoding="utf-8")
    report2 = detect_weakenings(root, load_config(root), Baseline(sections={}))
    ids2 = {w.identity for w in report2.items}
    assert "module.core.api.capabilities" in ids2
    assert "module.core.db.consumers" in ids2

    # 3. Hard-limit tampering alongside an otherwise valid net-negative split MUST fail closed!
    tampered = (
        HEADER.replace(
            "hard_max_module_lines = 2500", "hard_max_module_lines = 3000"
        ).replace("hard_max_cyclomatic = 25", "hard_max_cyclomatic = 28")
        + _mod("core.api", ["src/api/**"], 45, caps=[], consumers=["app"])
        + _mod(
            "core.db", ["src/db/**"], 45, caps=["subprocess"], consumers=["core.api"]
        )
    )
    (root / "agent-practice-sprawl.toml").write_text(tampered, encoding="utf-8")
    assert main(["check", "--root", str(root), "--no-update"]) == 1
    out = capsys.readouterr().out
    assert "FAIL limit-weakening hard_limits.hard_max_module_lines" in out
    assert (
        "FAIL limit-weakening hard_limits.languages.python.hard_max_cyclomatic" in out
    )
    assert "INFO module-split" not in out

    assert main(["split-check", "--root", str(root), "--format", "json"]) == 1
    sc = json.loads(capsys.readouterr().out)
    assert sc["ok"] is False
    assert any(
        w["identity"] == "hard_limits.hard_max_module_lines" for w in sc["weakenings"]
    )

    # Clean tree reports 0 splits / 0 blocked; missing config exits 2.
    _git(root, "reset", "--hard", "HEAD")
    assert main(["split-check", "--root", str(root)]) == 0
    assert "0 module splits, 0 blocked" in capsys.readouterr().out
    assert main(["split-check", "--root", str(root.parent)]) == 2
    assert "no agent-practice-sprawl.toml" in capsys.readouterr().err
