"""The tool root is this checkout, which holds the rules and scripts/agent-practice-sprawl."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.cli import main
from agent_practice_sprawl.root import SHIM, TOOL_ROOT, resolve_command
from agent_practice_sprawl.sidecar import ConfigError
from agent_practice_sprawl.target import resolve_target

if TYPE_CHECKING:
    from collections.abc import Sequence

ROOT = Path(__file__).resolve().parents[2]


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout


def _make_upstream(path: Path) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "user.name", "Test")
    pkg = path / "src" / "pkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "core.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8"
    )
    _git(path, "add", ".")
    _git(path, "commit", "-m", "initial")
    return path


def _write_pointer(upstream: Path, target: str) -> Path:
    common = Path(_git(upstream, "rev-parse", "--git-common-dir").strip())
    if not common.is_absolute():
        common = (upstream / common).resolve()
    pointer = common / "info" / "agent-practice-sidecar"
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text(f"# local sidecar pointer\n{target}\n", encoding="utf-8")
    return pointer


def _run_cli(
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    cwd: Path,
    argv: Sequence[str],
) -> tuple[int, str, str]:
    monkeypatch.chdir(cwd)
    code = main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_tool_root_is_the_checkout() -> None:
    assert TOOL_ROOT == ROOT
    assert (TOOL_ROOT / "rules" / "licenses.toml").is_file()
    assert (TOOL_ROOT / "tools" / "grimp_dump.py").is_file()
    assert SHIM == ROOT / "scripts" / "agent-practice-sprawl"
    assert SHIM.is_file()


def test_missing_shim_uses_a_real_console_script_or_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    root = tmp_path / "pkg"
    root.mkdir()
    script = tmp_path / "bin" / "agent-practice-sprawl"
    script.parent.mkdir()
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    relative = Path("bin/agent-practice-sprawl")
    assert resolve_command(root, relative, None) == script.resolve()
    assert resolve_command(root, Path("pytest"), str(script)) == script
    bare = resolve_command(root, Path("pytest"), None)
    assert bare == Path("agent-practice-sprawl")
    assert bare != root / "scripts" / "agent-practice-sprawl"


def test_sidecar_resolution_4_tier_precedence(tmp_path: Path) -> None:
    upstream = _make_upstream(tmp_path / "upstream")
    s_flag = tmp_path / "sidecar-flag"
    s_env = tmp_path / "sidecar-env"
    s_ptr = tmp_path / "sidecar-ptr"
    s_ops = tmp_path / "sidecar-ops"
    for folder in (s_flag, s_env, s_ptr, s_ops):
        folder.mkdir()
        (folder / "sidecar.toml").write_text(
            'app_root = "../upstream"\n', encoding="utf-8"
        )
    xdg_cfg = tmp_path / "xdg-cfg"
    ops_cfg = xdg_cfg / "agent-ops" / "config.toml"
    ops_cfg.parent.mkdir(parents=True)
    ops_cfg.write_text(
        f'[sidecars.up]\nrepo = "{upstream}"\ndir = "{s_ops}"\n', encoding="utf-8"
    )
    base_env = {"XDG_CONFIG_HOME": str(xdg_cfg), "XDG_STATE_HOME": str(tmp_path / "st")}

    # Tier 4 fallback: agent-ops config.toml from upstream and from sidecar
    t4_up = resolve_target(upstream, env=base_env)
    assert (t4_up.app_root, t4_up.state_root, t4_up.source) == (
        upstream.resolve(),
        s_ops.resolve(),
        "agent-ops-config",
    )
    s_ops_no_toml = tmp_path / "sidecar-ops-plain"
    s_ops_no_toml.mkdir()
    ops_cfg.write_text(
        f'[sidecars.up]\nrepo = "{upstream}"\ndir = "{s_ops_no_toml}"\n',
        encoding="utf-8",
    )
    t4_sc = resolve_target(s_ops_no_toml, env=base_env)
    assert (t4_sc.app_root, t4_sc.state_root, t4_sc.source) == (
        upstream.resolve(),
        s_ops_no_toml.resolve(),
        "agent-ops-config",
    )

    # Tier 3: sidecar.toml from sidecar root and nested subdirectory
    nested = s_ptr / "docs" / "notes"
    nested.mkdir(parents=True)
    t3 = resolve_target(nested, env=base_env)
    assert (t3.app_root, t3.state_root, t3.source) == (
        upstream.resolve(),
        s_ptr.resolve(),
        "sidecar-toml",
    )

    # Tier 2: <git-common-dir>/info/agent-practice-sidecar beats Tier 4 and is invisible to git status
    _write_pointer(upstream, "../sidecar-ptr")
    assert _git(upstream, "status", "--porcelain") == ""
    t2 = resolve_target(upstream / "src", env=base_env)
    assert (t2.app_root, t2.state_root, t2.source) == (
        upstream.resolve(),
        s_ptr.resolve(),
        "git-pointer",
    )

    # Tier 1 env beats Tier 2 pointer (from upstream and from inside the sidecar)
    env_t1 = {**base_env, "AGENT_PRACTICE_SIDECAR": str(s_env)}
    t1_env = resolve_target(upstream, env=env_t1)
    assert (t1_env.app_root, t1_env.state_root, t1_env.source) == (
        upstream.resolve(),
        s_env.resolve(),
        "env",
    )
    t1_env_from_sc = resolve_target(s_env, env=env_t1)
    assert (
        t1_env_from_sc.app_root,
        t1_env_from_sc.state_root,
        t1_env_from_sc.source,
    ) == (upstream.resolve(), s_env.resolve(), "env")

    # Tier 1 --sidecar flag beats AGENT_PRACTICE_SIDECAR env
    t1_flag = resolve_target(upstream, s_flag, env=env_t1)
    assert (t1_flag.app_root, t1_flag.state_root, t1_flag.source) == (
        upstream.resolve(),
        s_flag.resolve(),
        "flag",
    )


def test_sidecar_resolution_errors(tmp_path: Path) -> None:
    upstream = _make_upstream(tmp_path / "upstream")
    empty_env = {"XDG_CONFIG_HOME": str(tmp_path / "none")}
    with pytest.raises(ConfigError, match="does not exist"):
        resolve_target(upstream, tmp_path / "missing", env=empty_env)

    bad_sc = tmp_path / "bad-sidecar"
    bad_sc.mkdir()
    (bad_sc / "sidecar.toml").write_text('app_root = "../nope"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="app_root is not a directory"):
        resolve_target(bad_sc, env=empty_env)

    _write_pointer(upstream, str(tmp_path / "gone"))
    with pytest.raises(ConfigError, match="targets missing directory"):
        resolve_target(upstream, env=empty_env)

    # Non-UTF-8 pointer and sidecar.toml raise ConfigError instead of UnicodeDecodeError
    (upstream / ".git" / "info" / "agent-practice-sidecar").write_bytes(b"\xff\xfe")
    with pytest.raises(ConfigError, match="cannot read sidecar pointer"):
        resolve_target(upstream, env=empty_env)
    (bad_sc / "sidecar.toml").write_bytes(b"\xff\xfe")
    with pytest.raises(ConfigError, match="cannot read"):
        resolve_target(bad_sc, env=empty_env)

    # Nested subdirectory inside sidecar resolves app_root even with explicit root/env
    nested = tmp_path / "good-sc" / "sub" / "dir"
    nested.mkdir(parents=True)
    (tmp_path / "good-sc" / "sidecar.toml").write_text(
        f'app_root = "{upstream}"\n', encoding="utf-8"
    )
    hit = resolve_target(
        nested, env={**empty_env, "AGENT_PRACTICE_SIDECAR": str(tmp_path / "good-sc")}
    )
    assert hit.app_root == upstream.resolve()
    assert hit.state_root == (tmp_path / "good-sc").resolve()


def test_sidecar_parity_upstream_vs_sidecar_and_zero_writes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty-xdg"))
    monkeypatch.delenv("AGENT_PRACTICE_SIDECAR", raising=False)
    upstream = _make_upstream(tmp_path / "upstream")
    sidecar = tmp_path / "sidecar"
    sidecar.mkdir()
    (sidecar / "sidecar.toml").write_text(
        'app_root = "../upstream"\n', encoding="utf-8"
    )
    _write_pointer(upstream, str(sidecar))
    assert _git(upstream, "status", "--porcelain") == ""

    # init writes config and baseline strictly into sidecar, never into upstream
    code, _out, err = _run_cli(
        capsys,
        monkeypatch,
        upstream,
        ("init", "--root", str(upstream), "--sidecar", str(sidecar)),
    )
    assert code == 0, err
    assert (sidecar / "agent-practice-sprawl.toml").is_file()
    assert (sidecar / ".agent-practice-sprawl" / "baseline.json").is_file()
    assert not (upstream / "agent-practice-sprawl.toml").exists()
    assert not (upstream / ".agent-practice-sprawl").exists()
    assert _git(upstream, "status", "--porcelain") == ""

    # status agrees on app_root/state_root from both upstream and sidecar
    c_up, out_up, _ = _run_cli(
        capsys, monkeypatch, upstream, ("status", "--format", "json")
    )
    c_sc, out_sc, _ = _run_cli(
        capsys, monkeypatch, sidecar, ("status", "--format", "json")
    )
    assert c_up == 0
    assert c_sc == 0
    st_up, st_sc = json.loads(out_up), json.loads(out_sc)
    assert st_up["app_root"] == st_sc["app_root"] == str(upstream.resolve())
    assert st_up["state_root"] == st_sc["state_root"] == str(sidecar.resolve())
    assert st_up["resolution"] == "git-pointer"
    assert st_sc["resolution"] == "sidecar-toml"

    # check --no-update produces identical findings, counts, and text from upstream vs sidecar
    c1, j_up, _ = _run_cli(
        capsys, monkeypatch, upstream, ("check", "--no-update", "--format", "json")
    )
    c2, j_sc, _ = _run_cli(
        capsys, monkeypatch, sidecar, ("check", "--no-update", "--format", "json")
    )
    assert c1 == c2 == 0
    d_up, d_sc = json.loads(j_up), json.loads(j_sc)
    assert d_up["findings"] == d_sc["findings"]
    assert d_up["measurement"]["counts"] == d_sc["measurement"]["counts"]
    assert d_up["measurement"]["module_lines"] == d_sc["measurement"]["module_lines"]

    c3, t_up, _ = _run_cli(capsys, monkeypatch, upstream, ("check", "--no-update"))
    c4, t_sc, _ = _run_cli(capsys, monkeypatch, sidecar, ("check", "--no-update"))
    assert c3 == c4 == 0
    assert t_up == t_sc

    # check (updating), update, measure, radar, split-check, doc-sprawl leave upstream 100% clean
    for cmd in (
        ("check",),
        ("update",),
        ("measure", "--json"),
        ("radar", "--format", "json"),
        ("split-check",),
        ("doc-sprawl",),
    ):
        rc, _, stderr = _run_cli(capsys, monkeypatch, upstream, cmd)
        assert rc == 0, f"{cmd}: {stderr}"
    assert not (upstream / ".complexipy_cache").exists()
    assert not (upstream / "src" / "pkg" / "__pycache__").exists()
    assert _git(upstream, "status", "--porcelain") == ""


def test_sidecar_worktree_inheritance_via_git_common_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty-xdg"))
    monkeypatch.delenv("AGENT_PRACTICE_SIDECAR", raising=False)
    upstream = _make_upstream(tmp_path / "upstream")
    sidecar = tmp_path / "sidecar"
    sidecar.mkdir()
    _write_pointer(upstream, str(sidecar))
    code, _, err = _run_cli(capsys, monkeypatch, upstream, ("init",))
    assert code == 0, err

    wt = tmp_path / "upstream-wt"
    _git(upstream, "worktree", "add", str(wt), "-b", "wt-branch")
    resolved = resolve_target(
        wt / "src", env={"XDG_CONFIG_HOME": str(tmp_path / "empty-xdg")}
    )
    assert resolved.source == "git-pointer"
    assert resolved.app_root == wt.resolve()
    assert resolved.state_root == sidecar.resolve()

    c_wt, out_wt, err_wt = _run_cli(
        capsys, monkeypatch, wt, ("check", "--no-update", "--format", "json")
    )
    assert c_wt == 0, err_wt
    assert json.loads(out_wt)["measurement"]["module_lines"]
    assert _git(wt, "status", "--porcelain") == ""
    assert _git(upstream, "status", "--porcelain") == ""

    # An edit only in the worktree is measured when checking from the worktree
    (wt / "src" / "pkg" / "core.py").write_text(
        "def add(a: int, b: int) -> int:\n    return a + b\n"
        + "\n".join(f"x_{i} = {i}" for i in range(40))
        + "\n",
        encoding="utf-8",
    )
    c_mod, out_mod, _ = _run_cli(
        capsys, monkeypatch, wt, ("check", "--no-update", "--format", "json")
    )
    assert c_mod == 0
    assert any(f["kind"] == "module-budget" for f in json.loads(out_mod)["findings"])
    assert _git(upstream, "status", "--porcelain") == ""
