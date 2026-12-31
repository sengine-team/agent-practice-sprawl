"""Tests for the no-weakening gate and deterministic approval mechanism."""

from __future__ import annotations

import datetime
import hashlib
import json
import subprocess
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import (
    Baseline,
    Entry,
    save_baseline,
)
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.config import load_config, residual_pair_id
from agent_practice_sprawl.guardrails import (
    GuardrailError,
    detect_weakenings,
    parse_approval_grants,
    weakening_digest,
)
from agent_practice_sprawl.guardrails.exact import validated
from agent_practice_sprawl.names import APPROVAL_CONTEXT_ENV, APPROVAL_ROOT_ENV
from agent_practice_sprawl.weakening.detection import weakening_findings

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

type GitRepo = Callable[[dict[str, str]], Path]

BASE_TOML = """[growth]
mode = "enforce"
cyclomatic_limit = 15
dup_min_lines = 8
warn_lines = 800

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

[[module]]
name = "core"
paths = ["src/**"]
budget_lines = 100
reason = "initial charter"
owns = "Core logic"
capabilities = []
consumers = []
"""


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _setup_repo(git_repo: GitRepo, toml: str = BASE_TOML) -> Path:
    root = git_repo(
        {
            "AGENTS.md": "# a\n",
            "src/__init__.py": "",
            "src/a.py": "x = 1\n",
            "agent-practice-sprawl.toml": toml,
        }
    )
    save_baseline(
        root,
        Baseline(
            sections={
                "functions": {
                    "src/a.py::f": Entry(
                        16, "legacy parser kept for now", "2026-12-01", "2027-03-01"
                    )
                },
                "clones": {},
                "edges": {},
                "exceptions": {},
            }
        ),
    )
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "baseline")
    return root


def _stub_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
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


def test_clean_tree_reports_no_weakenings(git_repo: GitRepo) -> None:
    root = _setup_repo(git_repo)
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    assert report.items == ()
    assert report.digest == ""
    assert report.mode_downgraded is False


def test_strengthening_changes_are_not_weakenings(git_repo: GitRepo) -> None:
    root = _setup_repo(git_repo)
    tightened = (
        BASE_TOML.replace("budget_lines = 100", "budget_lines = 80")
        .replace("cyclomatic_limit = 15", "cyclomatic_limit = 12")
        .replace("max_exceptions = 5", "max_exceptions = 3")
        .replace("hard_max_cyclomatic = 25", "hard_max_cyclomatic = 20")
    )
    (root / "agent-practice-sprawl.toml").write_text(tightened, encoding="utf-8")
    save_baseline(
        root,
        Baseline(
            sections={
                "functions": {
                    "src/a.py::f": Entry(
                        14, "legacy parser kept for now", "2026-12-01", "2027-02-01"
                    )
                },
                "clones": {},
                "edges": {},
                "exceptions": {},
            }
        ),
    )
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    assert report.items == ()


@pytest.mark.parametrize(
    ("mutator", "expected_id"),
    [
        (
            lambda t: t.replace("[growth]\n", '[growth]\nbase = "HEAD"\n'),
            "growth.base",
        ),
        (
            lambda t: t + "[plans]\nreconcile_tolerance = 0.5\n",
            "plans.reconcile_tolerance",
        ),
        (
            lambda t: t.replace("budget_lines = 100", "budget_lines = 150"),
            "module.core.budget_lines",
        ),
        (
            lambda t: t.replace("cyclomatic_limit = 15", "cyclomatic_limit = 20"),
            "growth.cyclomatic_limit",
        ),
        (
            lambda t: t.replace("dup_min_lines = 8", "dup_min_lines = 12"),
            "growth.dup_min_lines",
        ),
        (
            lambda t: t.replace("max_exceptions = 5", "max_exceptions = 8"),
            "guardrails.max_exceptions",
        ),
        (
            lambda t: t.replace(
                "max_accepted = 5", "max_accepted = 5\nmax_expiry_days = 120"
            ),
            "guardrails.max_expiry_days",
        ),
        (
            lambda t: t.replace("hard_max_cyclomatic = 30", "hard_max_cyclomatic = 35"),
            "hard_limits.hard_max_cyclomatic",
        ),
        (
            lambda t: t.replace("hard_max_cyclomatic = 25", "hard_max_cyclomatic = 28"),
            "hard_limits.languages.python.hard_max_cyclomatic",
        ),
        (
            lambda t: t.replace(
                "[hard_limits.languages.python]\nhard_max_cyclomatic = 25\n", ""
            ),
            "hard_limits.languages.python.hard_max_cyclomatic",
        ),
        (
            lambda t: t.replace("pytest_timeout = true", "pytest_timeout = false"),
            "hygiene.pytest_timeout",
        ),
        (
            lambda t: t.replace("capabilities = []", 'capabilities = ["network"]'),
            "module.core.capabilities",
        ),
        (
            lambda t: (
                t
                + '\n[[exception]]\nedge = "a -> b : b.py"\nreason = "temporary migration edge kept briefly"\nsince = 2026-12-11\nexpires = 2027-03-01\n'
            ),
            "exception.a -> b : b.py",
        ),
    ],
)
def test_config_weakenings_are_detected_and_fail_in_enforce_mode(
    git_repo: GitRepo, mutator: Callable[[str], str], expected_id: str
) -> None:
    root = _setup_repo(git_repo)
    (root / "agent-practice-sprawl.toml").write_text(
        mutator(BASE_TOML), encoding="utf-8"
    )
    cfg = load_config(root)
    report = detect_weakenings(root, cfg, Baseline(sections={}))
    assert expected_id in {w.identity for w in report.items}
    findings, force_enforce = weakening_findings(report, cfg.mode, {})
    assert force_enforce == (expected_id == "guardrails.max_expiry_days")
    matching = [f for f in findings if f.identity == expected_id]
    assert len(matching) == 1
    assert matching[0].severity == "fail"
    assert report.digest in matching[0].detail


def test_mode_downgrade_from_enforce_to_observe_still_blocks_cli(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _stub_tools(tmp_path, monkeypatch)
    root = _setup_repo(git_repo)
    (root / "agent-practice-sprawl.toml").write_text(
        BASE_TOML.replace('mode = "enforce"', 'mode = "observe"'), encoding="utf-8"
    )
    code = main(["check", "--root", str(root), "--no-update"])
    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL limit-weakening growth.mode" in out
    assert "(enforce: blocking)" in out


def _enable_stop_hook(root: Path) -> None:
    marker = root / ".claude" / "agent-practice-sprawl-gate.local"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("", encoding="utf-8")
    (root / ".git" / "info" / "exclude").write_text(
        ".claude/agent-practice-sprawl-gate.local\n", encoding="utf-8"
    )


def test_stop_hook_blocks_unapproved_mode_downgrade(
    git_repo: GitRepo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_practice_sprawl.hook import entry

    _stub_tools(tmp_path, monkeypatch)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    root = _setup_repo(git_repo)
    _enable_stop_hook(root)
    (root / "agent-practice-sprawl.toml").write_text(
        BASE_TOML.replace('mode = "enforce"', 'mode = "observe"'), encoding="utf-8"
    )
    code, raw = entry.handle({"cwd": str(root)}, "claude", 1_700_000_000.0)
    assert code == 0
    reply = json.loads(raw)
    assert reply["decision"] == "block"
    assert "FAIL limit-weakening growth.mode" in reply["reason"]


def test_observe_repo_weakening_warns_and_exits_0(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _stub_tools(tmp_path, monkeypatch)
    obs = BASE_TOML.replace('mode = "enforce"', 'mode = "observe"')
    root = _setup_repo(git_repo, obs)
    (root / "agent-practice-sprawl.toml").write_text(
        obs.replace("budget_lines = 100", "budget_lines = 200"), encoding="utf-8"
    )
    code = main(["check", "--root", str(root), "--no-update"])
    out = capsys.readouterr().out
    assert code == 0
    assert "WARN limit-weakening module.core.budget_lines" in out


def test_baseline_weakening_detects_new_raised_and_extended_expiry(
    git_repo: GitRepo,
) -> None:
    root = _setup_repo(git_repo)
    weakened = Baseline(
        sections={
            "functions": {
                "src/a.py::f": Entry(
                    19, "legacy parser kept for now", "2026-12-01", "2027-04-01"
                ),
                "src/a.py::g": Entry(
                    18,
                    "added another complex function here",
                    "2026-12-11",
                    "2027-03-01",
                ),
            },
            "clones": {},
            "edges": {},
            "exceptions": {},
        }
    )
    save_baseline(root, weakened)
    report = detect_weakenings(root, load_config(root), weakened)
    ids = {w.identity for w in report.items}
    assert "baseline:functions/src/a.py::f" in ids
    assert "baseline:functions/src/a.py::f.expires" in ids
    assert "baseline:functions/src/a.py::g" in ids


def test_cli_approve_weakening_requires_exact_digest(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _stub_tools(tmp_path, monkeypatch)
    root = _setup_repo(git_repo)
    (root / "agent-practice-sprawl.toml").write_text(
        BASE_TOML.replace("budget_lines = 100", "budget_lines = 150"), encoding="utf-8"
    )
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    assert report.digest == weakening_digest(report.items)

    argv = ["check", "--root", str(root), "--no-update"]
    # Wrong digest fails and explains the mismatch.
    code = main([*argv, "--approve-weakening", "000000000000"])
    out = capsys.readouterr().out
    assert code == 1
    assert "does not match" in out

    # Exact digest turns FAIL into auditable WARN and exits 0.
    code = main([*argv, "--approve-weakening", report.digest])
    out = capsys.readouterr().out
    assert code == 0
    assert (
        f"WARN limit-weakening module.core.budget_lines: weakened 100 -> 150 vs HEAD (approved by cli, digest {report.digest})"
        in out
    )

    # Further silent edit invalidates the previous digest!
    (root / "agent-practice-sprawl.toml").write_text(
        BASE_TOML.replace("budget_lines = 100", "budget_lines = 151"), encoding="utf-8"
    )
    code = main([*argv, "--approve-weakening", report.digest])
    out = capsys.readouterr().out
    assert code == 1
    assert "FAIL limit-weakening module.core.budget_lines" in out


def test_approval_context_grant_and_checkout_scope(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _stub_tools(tmp_path, monkeypatch)
    root = _setup_repo(git_repo)
    (root / "agent-practice-sprawl.toml").write_text(
        BASE_TOML.replace("budget_lines = 100", "budget_lines = 150").replace(
            "cyclomatic_limit = 15", "cyclomatic_limit = 18"
        ),
        encoding="utf-8",
    )
    # Per-item grant approves only budget_lines; cyclomatic_limit still fails.
    monkeypatch.setenv(
        APPROVAL_CONTEXT_ENV, "limit-weakening:module.core.budget_lines=ap-lead"
    )
    monkeypatch.setenv(APPROVAL_ROOT_ENV, str(root))
    code = main(["check", "--root", str(root), "--no-update", "--format", "json"])
    findings = json.loads(capsys.readouterr().out)["findings"]
    assert code == 1
    by_id = {
        f["identity"]: f["severity"] for f in findings if f["kind"] == "limit-weakening"
    }
    assert by_id == {
        "module.core.budget_lines": "warn",
        "growth.cyclomatic_limit": "fail",
    }

    # Exact digest grant approves all items in the scoped checkout.
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    monkeypatch.setenv(APPROVAL_CONTEXT_ENV, f"limit-weakening:{report.digest}=ap-lead")
    code = main(["check", "--root", str(root), "--no-update"])
    out = capsys.readouterr().out
    assert code == 0
    assert "approved by ap-lead" in out

    # Wrong APPROVAL_ROOT_ENV revokes the grant.
    monkeypatch.setenv(APPROVAL_ROOT_ENV, str(tmp_path))
    code = main(["check", "--root", str(root), "--no-update"])
    _ = capsys.readouterr()
    assert code == 1


def test_parse_approval_grants_rejects_bad_lines() -> None:
    grants = parse_approval_grants(
        "limit-weakening:abc123def456=lead\nbatch-accept:exceptions=lead\n"
    )
    assert grants == {
        "limit-weakening:abc123def456": "lead",
        "batch-accept:exceptions": "lead",
    }
    with pytest.raises(GuardrailError):
        _ = parse_approval_grants("unknown:scope=lead")
    with pytest.raises(GuardrailError):
        _ = parse_approval_grants("limit-weakening:abc=lead\nlimit-weakening:abc=lead")
    with pytest.raises(GuardrailError):
        _ = parse_approval_grants("limit-weakening:abc=two words")


CALLER = """[[module]]
name = "caller"
paths = ["src/caller/**"]
budget_lines = 100
reason = "r"
layer = "app"
may_import = ["api"]
"""
API = """[[module]]
name = "api"
paths = ["src/api/**"]
budget_lines = 100
reason = "r"
layer = "core"
consumers = ["caller"]
public = ["src/api/*.py"]
"""
LAYERS = '[layers]\norder = ["app", "core"]\n'
PERMISSION = f"charter-import:{residual_pair_id('caller', 'api')}"


@pytest.mark.parametrize(
    ("missing", "inserted"),
    [
        ('may_import = ["api"]\n', ""),
        ('consumers = ["caller"]\n', ""),
        ('public = ["src/api/*.py"]\n', ""),
        ('"app", "core"', '"core", "app"'),
        ('paths = ["src/api/**"]', 'paths = ["src/api/legacy.py"]'),
        ('paths = ["src/caller/**"]', 'paths = ["src/caller/legacy.py"]'),
        ('public = ["src/api/*.py"]', 'public = ["src/api/legacy.py"]'),
    ],
)
def test_new_exemptions_need_a_scoped_grant(
    git_repo: GitRepo, missing: str, inserted: str
) -> None:
    after = "[growth]\nmode = 'enforce'\n" + LAYERS + CALLER + API
    root = _setup_repo(git_repo, after.replace(missing, inserted))
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    findings, _ = weakening_findings(report, "enforce", {}, None)
    assert any(f.identity == PERMISSION and f.severity == "fail" for f in findings)
    grants = {f"limit-weakening:{PERMISSION}": "lead"}
    findings, _ = weakening_findings(report, "enforce", grants, None)
    [finding] = [f for f in findings if f.identity == PERMISSION]
    assert finding.severity == "warn"
    assert "approved by lead" in finding.detail


def test_first_match_ownership_change_can_exempt_a_file(git_repo: GitRepo) -> None:
    shadow = """[[module]]
name = "shadow"
paths = ["src/api/shared.py"]
budget_lines = 100
reason = "r"
"""
    before = "[growth]\n" + LAYERS + CALLER + shadow + API
    root = git_repo({"agent-practice-sprawl.toml": before, "src/api/shared.py": ""})
    path = root / "agent-practice-sprawl.toml"
    path.write_text("[growth]\n" + LAYERS + CALLER + API + shadow, encoding="utf-8")
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    [permission] = [item for item in report.items if item.identity == PERMISSION]
    assert "unshadowed target globs ['src/api/shared.py']" in permission.after


def test_added_residual_baseline_section_needs_review(git_repo: GitRepo) -> None:
    root = _setup_repo(git_repo)
    pair = residual_pair_id("caller", "api")
    baseline = Baseline(sections={"boundary-edges": {pair: Entry(1), "a->b": Entry(1)}})
    report = detect_weakenings(root, load_config(root), baseline)
    assert [item.identity for item in report.items] == [
        f"baseline:boundary-edges/{pair}"
    ]


def test_verified_split_still_needs_a_public_import_grant(git_repo: GitRepo) -> None:
    before = """[growth]
[[module]]
name = "parent"
paths = ["src/**"]
budget_lines = 200
reason = "r"
"""
    root = git_repo(
        {
            "agent-practice-sprawl.toml": before,
            "src/caller/main.py": "",
            "src/api/api.py": "",
        }
    )
    (root / "agent-practice-sprawl.toml").write_text(
        "[growth]\n" + LAYERS + CALLER + API, encoding="utf-8"
    )
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    assert [split.parent for split in report.verified_splits] == ["parent"]
    assert [item.identity for item in report.items] == [PERMISSION]


def test_adding_expires_to_legacy_exception_is_not_a_weakening(
    git_repo: GitRepo,
) -> None:
    legacy = (
        BASE_TOML
        + '\n[[exception]]\nedge = "a -> b : b.py"\nreason = "legacy split crossing before migration"\nsince = 2026-12-01\n'
    )
    root = _setup_repo(git_repo, legacy)
    (root / "agent-practice-sprawl.toml").write_text(
        legacy + "expires = 2027-03-01\n", encoding="utf-8"
    )
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    assert report.items == ()
    # Extending that expiry later IS a weakening.
    _git(root, "commit", "-qam", "add expires")
    (root / "agent-practice-sprawl.toml").write_text(
        legacy + "expires = 2027-05-01\n", encoding="utf-8"
    )
    report2 = detect_weakenings(root, load_config(root), Baseline(sections={}))
    assert [(w.identity, w.before, w.after) for w in report2.items] == [
        ("exception.a -> b : b.py.expires", "2027-03-01", "2027-05-01")
    ]
    assert datetime.date(2027, 5, 1) > datetime.date(2027, 3, 1)


def test_max_expiry_over_90_blocks_even_in_observe_or_committed_until_approved(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from agent_practice_sprawl.hook import entry

    _stub_tools(tmp_path, monkeypatch)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    obs = BASE_TOML.replace('mode = "enforce"', 'mode = "observe"')
    raised = obs.replace("max_accepted = 5", "max_accepted = 5\nmax_expiry_days = 120")
    root = _setup_repo(git_repo, raised)
    argv = ["check", "--root", str(root), "--no-update"]
    assert main(argv) == 1
    out = capsys.readouterr().out
    assert "FAIL limit-weakening guardrails.max_expiry_days" in out
    assert "hard limit 90" in out
    _enable_stop_hook(root)
    _, raw = entry.handle({"cwd": str(root)}, "claude", 1_700_000_000.0)
    assert json.loads(raw)["decision"] == "block"
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    assert main([*argv, "--approve-weakening", report.digest]) == 0
    assert "WARN limit-weakening guardrails.max_expiry_days" in capsys.readouterr().out
    (root / "agent-practice-sprawl.toml").write_text(
        raised.replace("120", "121"), encoding="utf-8"
    )
    assert main([*argv, "--approve-weakening", report.digest]) == 1
    new_digest = detect_weakenings(
        root, load_config(root), Baseline(sections={})
    ).digest
    monkeypatch.setenv(APPROVAL_CONTEXT_ENV, f"limit-weakening:{new_digest}=owner")
    monkeypatch.setenv(APPROVAL_ROOT_ENV, str(root))
    assert main(argv) == 0
    # Untracked config (no HEAD config) above 90 is also detected and blocked.
    untracked = tmp_path / "untracked"
    untracked.mkdir()
    (untracked / "agent-practice-sprawl.toml").write_text(raised, encoding="utf-8")
    u_report = detect_weakenings(
        untracked, load_config(untracked), Baseline(sections={})
    )
    assert u_report.max_expiry_exceeded
    assert u_report.items[0].identity == "guardrails.max_expiry_days"


PAIR = """[[module]]
name = "left"
paths = ["src/left/**"]
budget_lines = 100
reason = "r"

[[module]]
name = "right"
paths = ["src/right/**"]
budget_lines = 100
reason = "r"
"""
ALLOW = (
    'cycles_allowed = [{ module = "right", '
    'reason = "shared registry kept mutual during migration" }]\n'
)


def test_widening_untested_is_a_weakening(git_repo: GitRepo) -> None:
    root = _setup_repo(git_repo)
    toml = BASE_TOML.replace("[growth]", '[growth]\nuntested = ["**"]')
    (root / "agent-practice-sprawl.toml").write_text(toml, encoding="utf-8")
    assert _identities(root)["growth.untested"] == ("none", "added **")


def test_adding_a_cycles_allowed_entry_is_a_weakening(git_repo: GitRepo) -> None:
    root = _setup_repo(git_repo, PAIR)
    after = PAIR.replace('reason = "r"\n', 'reason = "r"\n' + ALLOW, 1)
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    [item] = [i for i in report.items if i.identity == "module.left.cycles_allowed"]
    assert item.after == "added right"


def test_removing_a_cycles_allowed_entry_is_not_a_weakening(git_repo: GitRepo) -> None:
    before = PAIR.replace('reason = "r"\n', 'reason = "r"\n' + ALLOW, 1)
    root = _setup_repo(git_repo, before)
    (root / "agent-practice-sprawl.toml").write_text(PAIR, encoding="utf-8")
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    assert report.items == ()


CONTRACTS = """
[contracts]
ts_packages = ["packages/api", "packages/ui"]
rust_required = ["core-crate", "io-crate"]

[[contracts.cpp_libraries]]
name = "engine"
lib = "build/libengine.so"
headers = ["include/engine.h"]

[[contracts.cpp_libraries]]
name = "codec"
lib = "build/libcodec.so"
headers = ["include/codec.h"]

[adr_trace]
since = 2026-12-01
"""


def _identities(root: Path) -> dict[str, tuple[str, str]]:
    report = detect_weakenings(root, load_config(root), Baseline(sections={}))
    return {i.identity: (i.before, i.after) for i in report.items}


def test_removing_contracts_entries_is_a_weakening(git_repo: GitRepo) -> None:
    root = _setup_repo(git_repo, BASE_TOML + CONTRACTS)
    after = (
        (BASE_TOML + CONTRACTS)
        .replace('"packages/api", ', "")
        .replace(', "io-crate"', "")
        .replace(
            '[[contracts.cpp_libraries]]\nname = "codec"\n'
            'lib = "build/libcodec.so"\nheaders = ["include/codec.h"]\n',
            "",
        )
    )
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    found = _identities(root)
    assert found["contracts.ts_packages"] == ("packages/api", "removed")
    assert found["contracts.rust_required"] == ("io-crate", "removed")
    assert found["contracts.cpp_libraries"] == ("codec", "removed")


def test_moving_adr_trace_since_later_is_a_weakening(git_repo: GitRepo) -> None:
    root = _setup_repo(git_repo, BASE_TOML + CONTRACTS)
    after = (BASE_TOML + CONTRACTS).replace("since = 2026-12-01", "since = 2027-01-01")
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    assert _identities(root) == {"adr_trace.since": ("2026-12-01", "2027-01-01")}


def test_adding_contracts_or_moving_since_earlier_is_not_a_weakening(
    git_repo: GitRepo,
) -> None:
    root = _setup_repo(git_repo, BASE_TOML + CONTRACTS)
    after = (
        (BASE_TOML + CONTRACTS)
        .replace('"packages/ui"]', '"packages/ui", "packages/cli"]')
        .replace('"io-crate"]', '"io-crate", "net-crate"]')
        .replace("since = 2026-12-01", "since = 2026-11-01")
    )
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    assert _identities(root) == {}


GENERATED = """
[contracts]
generated_timeout = 100
generated = [
  { name = "client", command = ["just", "gen"], outputs = ["web/api/**", "docs/api.md"] },
  { name = "proto", command = ["buf", "generate"], outputs = ["gen/**"] },
]
schema_sources = [
  { shape = "order", source = "rust", generated = ["web/api/**"] },
]
"""


def test_generated_and_schema_source_changes_are_weakenings(
    git_repo: GitRepo,
) -> None:
    root = _setup_repo(git_repo, BASE_TOML + GENERATED)
    after = (
        (BASE_TOML + GENERATED)
        .replace(
            '  { name = "proto", command = ["buf", "generate"], outputs = ["gen/**"] },\n',
            "",
        )
        .replace('"web/api/**", "docs/api.md"]', '"web/api/**"]')
        .replace("generated_timeout = 100", "generated_timeout = 201")
        .replace('source = "rust"', 'source = "python"')
    )
    after = after.replace(
        '{ shape = "order", source = "python", generated = ["web/api/**"] },\n',
        '{ shape = "order", source = "python", generated = ["web/api/**"] },\n'
        '  { shape = "user", source = "python", hand_kept = ["ts"] },\n',
    )
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    assert _identities(root) == {
        "contracts.generated": ("proto", "removed"),
        "contracts.generated.client.outputs": ("docs/api.md", "narrowed"),
        "contracts.generated_timeout": ("100", "201"),
        "contracts.schema_sources.order": ("rust", "python"),
        "contracts.schema_sources.user": ("none", "python"),
    }


def test_safe_generated_changes_are_not_weakenings(git_repo: GitRepo) -> None:
    root = _setup_repo(git_repo, BASE_TOML + GENERATED)
    after = (
        (BASE_TOML + GENERATED)
        .replace('outputs = ["gen/**"]', 'outputs = ["gen/**", "more/**"]')
        .replace('"docs/api.md"]', '"docs/**"]')
        .replace("generated_timeout = 100", "generated_timeout = 200")
        .replace(
            '  { shape = "order", source = "rust", generated = ["web/api/**"] },\n', ""
        )
    )
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    assert _identities(root) == {}


def test_adding_an_owns_writes_entry_is_a_weakening(git_repo: GitRepo) -> None:
    root = _setup_repo(git_repo)
    after = BASE_TOML.replace(
        "capabilities = []", 'owns_writes = ["fs:out/**"]\ncapabilities = []'
    )
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    assert _identities(root)["module.core.owns_writes"] == ("none", "added fs:out/**")


def test_removing_an_owns_writes_entry_is_a_weakening(git_repo: GitRepo) -> None:
    before = BASE_TOML.replace(
        "capabilities = []", 'owns_writes = ["fs:out/**", "env"]\ncapabilities = []'
    )
    root = _setup_repo(git_repo, before)
    after = before.replace('"fs:out/**", "env"', '"env"')
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    assert _identities(root)["module.core.owns_writes"] == ("fs:out/**", "removed")


def test_changing_an_owns_writes_entry_is_a_weakening(git_repo: GitRepo) -> None:
    before = BASE_TOML.replace(
        "capabilities = []", 'owns_writes = ["fs:out/**"]\ncapabilities = []'
    )
    root = _setup_repo(git_repo, before)
    after = before.replace("fs:out/**", "fs:out/a/**")
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    assert _identities(root)["module.core.owns_writes"] == (
        "fs:out/**",
        "fs:out/a/**",
    )


FAN = 'owns = "Core logic"\n'
MODSHAPE = """
[modshape]
max_fan_in = 12
max_fan_out = 8
min_depth = 15
max_forwarding = 0.5
min_lines = 80
min_cohesion = 0.5
"""


def test_raising_module_fan_limits_or_setting_entry_is_a_weakening(
    git_repo: GitRepo,
) -> None:
    before = BASE_TOML.replace(FAN, FAN + "max_fan_in = 6\n", 1)
    root = _setup_repo(git_repo, before)
    after = BASE_TOML.replace(
        FAN, FAN + "max_fan_in = 7\nmax_fan_out = 9\nentry = true\n", 1
    )
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    assert _identities(root) == {
        "module.core.max_fan_in": ("6", "7"),
        "module.core.max_fan_out": ("8", "9"),
        "module.core.entry": ("false", "true"),
    }


def test_dropping_a_module_fan_limit_above_its_default_is_a_weakening(
    git_repo: GitRepo,
) -> None:
    root = _setup_repo(git_repo, BASE_TOML.replace(FAN, FAN + "max_fan_in = 4\n", 1))
    (root / "agent-practice-sprawl.toml").write_text(BASE_TOML, encoding="utf-8")
    assert _identities(root) == {"module.core.max_fan_in": ("4", "12")}


def test_lowering_fan_limits_or_clearing_entry_is_not_a_weakening(
    git_repo: GitRepo,
) -> None:
    root = _setup_repo(git_repo, BASE_TOML.replace(FAN, FAN + "entry = true\n", 1))
    after = BASE_TOML.replace(FAN, FAN + "max_fan_in = 3\nmax_fan_out = 6\n", 1)
    after = after.replace("[hygiene]", "[modshape]\nmax_fan_out = 20\n\n[hygiene]")
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    assert _identities(root) == {"modshape.max_fan_out": ("8", "20")}


def test_loosening_modshape_thresholds_is_a_weakening(git_repo: GitRepo) -> None:
    root = _setup_repo(git_repo, BASE_TOML + MODSHAPE)
    after = (
        (BASE_TOML + MODSHAPE)
        .replace("max_fan_in = 12", "max_fan_in = 13")
        .replace("max_fan_out = 8", "max_fan_out = 9")
        .replace("min_depth = 15", "min_depth = 10")
        .replace("max_forwarding = 0.5", "max_forwarding = 0.75")
        .replace("min_lines = 80", "min_lines = 40")
        .replace("min_cohesion = 0.5", "min_cohesion = 0.25")
    )
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    assert _identities(root) == {
        "modshape.max_fan_in": ("12", "13"),
        "modshape.max_fan_out": ("8", "9"),
        "modshape.min_depth": ("15", "10"),
        "modshape.max_forwarding": ("0.5", "0.75"),
        "modshape.min_lines": ("80", "40"),
        "modshape.min_cohesion": ("0.5", "0.25"),
    }


def test_tightening_modshape_thresholds_is_not_a_weakening(git_repo: GitRepo) -> None:
    root = _setup_repo(git_repo, BASE_TOML + MODSHAPE)
    after = (
        (BASE_TOML + MODSHAPE)
        .replace("max_fan_in = 12", "max_fan_in = 10")
        .replace("min_depth = 15", "min_depth = 20")
        .replace("max_forwarding = 0.5", "max_forwarding = 0.4")
        .replace("min_cohesion = 0.5", "min_cohesion = 0.6")
    )
    (root / "agent-practice-sprawl.toml").write_text(after, encoding="utf-8")
    assert _identities(root) == {}


def _write_candidate(root: Path, key: str, candidate: str, file: str) -> str:
    """Write the candidate charter and return the exact grant that covers it."""
    name = "agent-practice-sprawl.toml"
    parent, blob = subprocess.check_output(
        ["git", "rev-parse", "HEAD", f"HEAD:{name}"], cwd=root, text=True
    ).splitlines()
    (root / name).write_text(candidate)
    digest = hashlib.sha256(candidate.encode()).hexdigest()
    day = datetime.date.today().isoformat()
    return f"exact:{key} parent={parent} charter={name}@{blob} importers={file} review_by={day} candidate={digest}=practice"


def test_check_honours_an_exact_grant_only_for_a_named_checkout(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _stub_tools(tmp_path, monkeypatch)
    before = BASE_TOML.replace("[growth]", '[growth]\ntests = ["tests/**"]')
    root = _setup_repo(git_repo, before)
    after = before.replace('["tests/**"]', '["tests/**", "src/a.py"]')
    token = _write_candidate(root, "growth.tests", after, "src/a.py")
    monkeypatch.setenv(APPROVAL_CONTEXT_ENV, token)
    argv = ["check", "--root", str(root), "--no-update"]
    assert main(argv) == 1
    assert "FAIL limit-weakening growth.tests" in capsys.readouterr().out
    monkeypatch.setenv(APPROVAL_ROOT_ENV, str(root))
    assert main(argv) == 0
    assert "approved by practice" in capsys.readouterr().out


@pytest.mark.parametrize(
    "key",
    [
        "growth.tests",
        "module.core.exceptions.helper",
        "module.child.budget_lines",
        "module.child.paths",
        "module.sibling.paths",
        "module.sibling_path.paths",
    ],
)
def test_exact_checkout_grant(git_repo: GitRepo, key: str) -> None:
    name = "agent-practice-sprawl.toml"
    original = BASE_TOML.replace("[growth]", '[growth]\ntests = ["tests/**"]')
    if "sibling_path" in key:
        original = original.replace('["src/**"]', '["src/**", "tests/*.py"]')
    elif "sibling" in key:
        original += 'tests=["tests/a.py"]\n'
    root = _setup_repo(git_repo, original)
    (root / "tests").mkdir(exist_ok=True)
    (root / "tests/a.py").write_text("pass\n")
    (root / "src/a.py").write_text("import helper\n")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "sources")
    day = datetime.date.today().isoformat()
    file = "src/a.py"
    if key == "growth.tests":
        candidate = original.replace('["tests/**"]', '["tests/**", "src/a.py"]')
    elif "child" in key or "sibling" in key:
        file = "tests/a.py"
        candidate = (
            original
            + '[[module]]\nname="child"\npaths=["tests/a.py"]\nbudget_lines=10\nreason="child tests"\n'
        )
    else:
        candidate = (
            original
            + f'exceptions=[{{import="helper", reason="temporary access for core unit tests", expires={day}}}]\n'
        )
    if "sibling" in key:
        candidate = candidate.replace('name="child"', f'name="{key.split(".")[1]}"')
    token = _write_candidate(root, key, candidate, file)
    parent = token.partition("parent=")[2][:40]
    if "sibling" in key:
        assert validated(token, root, root) == ""
        return
    assert validated(token, root, root) == f"limit-weakening:{key}=practice"
    for invalid in (
        token.replace(day, "2000-01-01"),
        token.replace(parent, "0" * 40),
        token.replace(file, "src/__init__.py"),
    ):
        assert validated(invalid, root, root) == ""
    (root / name).write_text(candidate + "# edited\n")
    assert validated(token, root, root) == ""
    if "exceptions" in key:
        (root / name).write_text(candidate)
        (root / "src/b.py").write_text("import helper\n")
        assert validated(token, root, root) == ""


@pytest.mark.parametrize("sidecar", [False, True])
@pytest.mark.parametrize(
    ("budget", "verdict"), [(2, "approved by practice"), (3, "explicit")]
)
def test_exact_carve_approves_only_a_bounded_split(
    git_repo: GitRepo,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    sidecar: bool,
    budget: int,
    verdict: str,
) -> None:
    _stub_tools(tmp_path, monkeypatch)
    module = '[[module]]\nname="{}"\n{}\nbudget_lines={}\nreason="a suite"\n'
    base = '[growth]\ntests=["tests/**"]\n' + module.format(
        "tests", 'paths=["tests/**"]', 9
    )
    name = "agent-practice-sprawl.toml"
    source = "tests/a.py"
    root = git_repo(
        {source: "pass\n\n"} if sidecar else {source: "pass\n\n", name: base}
    )
    state = root
    argv = ["check", "--root", str(root), "--no-update", "--all-warnings"]
    if sidecar:
        state = tmp_path / "state"
        state.mkdir()
        (state / name).write_text(base)
        _git(state, "init", "-q")
        _git(state, "add", ".")
        _git(
            state,
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.test",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "base",
        )
        argv.extend(["--sidecar", str(state)])
    text = base + module.format("child", 'paths=[]\ntests=["tests/a.py"]', budget)
    token = _write_candidate(state, "module.child.budget_lines", text, source)
    monkeypatch.setenv(APPROVAL_ROOT_ENV, str(root))
    monkeypatch.setenv(APPROVAL_CONTEXT_ENV, token)
    main(argv)
    (line,) = [s for s in capsys.readouterr().out.splitlines() if "limit-weak" in s]
    assert "module.tests.split" in line
    assert ("explicit" if sidecar else verdict) in line
    if sidecar:
        assert validated(token, root, state) == ""
