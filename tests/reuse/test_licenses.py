"""License inventory and policy (plan 5, Task 3), from recorded tool output."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.baseline import Baseline
from agent_practice_sprawl.checks.model import SharedInputs
from agent_practice_sprawl.checks.registry import REGISTRY
from agent_practice_sprawl.commands.judge import compare
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.readers.tool_result import ToolResult
from agent_practice_sprawl.records import Measurement, SourceResult
from agent_practice_sprawl.reuse.cargo_licenses import parse_cargo_metadata
from agent_practice_sprawl.reuse.license_inventory import (
    LICENSE_CHECKER_VERSION,
    PIP_LICENSES_VERSION,
    EcosystemLicenses,
    ecosystem_inventory,
)
from agent_practice_sprawl.reuse.license_parsers import (
    parse_license_checker,
    parse_pip_licenses,
)
from agent_practice_sprawl.reuse.license_table import load_table
from agent_practice_sprawl.reuse.licenses import build_report, license_rows
from agent_practice_sprawl.reuse.manifests import direct_dependencies
from agent_practice_sprawl.reuse.spdx import judge, verdict
from agent_practice_sprawl.reuse_config import ECOSYSTEMS, SHIPS, LicensePolicy
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.reuse.registry import Run

TABLE = load_table()
FIXTURES = Path(__file__).parents[1] / "fixtures" / "licenses"

PIP = json.dumps(
    [
        {"Name": "PyYAML", "Version": "6.0", "License": "MIT License"},
        {"Name": "some_pkg", "Version": "1", "License": "GPL-3.0-only"},
        {"Name": "mystery", "Version": "1", "License": "UNKNOWN"},
    ]
)
CARGO = json.dumps(
    {
        "packages": [
            {"name": "serde", "license": "MIT OR Apache-2.0", "source": "registry+x"},
            {"name": "mine", "license": None, "source": None},
            {"name": "odd-crate", "license": None, "source": "registry+x"},
        ]
    }
)
NPM = json.dumps(
    {
        "left-pad@1.3.0": {"licenses": "MIT*"},
        "@scope/pkg@2.0.0": {"licenses": ["MIT", "Apache-2.0"]},
        "app@1.0.0": {"licenses": "UNLICENSED"},
    }
)


def licenses_source(ecosystem: str) -> Run:
    """The registered ``licenses-<ecosystem>`` source's run function."""
    return next(s.run for s in REGISTRY if s.name == f"licenses-{ecosystem}")


def cfg(ship: str = "private", overrides: str = "") -> Config:
    return parse_config(f'[licenses]\nship = "{ship}"\n{overrides}')


def policy(ship: str = "private", overrides: str = "") -> LicensePolicy:
    found = cfg(ship, overrides).reuse.licenses
    assert found is not None
    return found


def test_or_expression_picks_permissive() -> None:
    assert verdict("GPL-3.0-only OR MIT", "permissive", TABLE) == "vendor-with-notice"
    assert verdict("(GPL-3.0-only OR LGPL-3.0-only)", "permissive", TABLE) == (
        "dynamic-link-only"
    )
    assert verdict("MIT/GPL-2.0", "permissive", TABLE) == "vendor-with-notice"


def test_and_expression_takes_strictest() -> None:
    assert verdict("MIT AND GPL-3.0-only", "permissive", TABLE) == "clean-room"
    assert verdict("MIT AND LGPL-2.1-or-later", "proprietary", TABLE) == (
        "dynamic-link-only"
    )
    assert verdict("MIT OR Apache-2.0 AND GPL-3.0+", "permissive", TABLE) == (
        "vendor-with-notice"
    )


def test_a_classifier_list_is_a_choice_of_licenses() -> None:
    assert verdict("MIT License; GPL-3.0", "permissive", TABLE) == "vendor-with-notice"
    assert verdict("GPL-3.0; AGPL-3.0", "permissive", TABLE) == "clean-room"


def test_qualifier_classifiers_are_not_licenses() -> None:
    assert verdict("DFSG approved; MIT License", "private", TABLE) == "allow"
    assert verdict("OSI Approved; BSD License", "permissive", TABLE) == (
        "vendor-with-notice"
    )
    assert verdict("Freely Distributable; MIT", "private", TABLE) == "allow"
    assert verdict("OSI Approved :: MIT License", "private", TABLE) == "allow"
    assert verdict("OSI Approved", "private", TABLE) == "avoid"
    assert verdict("DFSG approved; Freely Distributable", "private", TABLE) == "avoid"


def test_recorded_pip_licenses_output_all_allowed_when_private() -> None:
    recorded = (FIXTURES / "pip-licenses-5.5.5.json").read_text(encoding="utf-8")
    found = parse_pip_licenses(recorded)
    assert len(found) == 9
    assert "python:pytest-timeout" in found
    judged = {name: verdict(text, "private", TABLE) for name, text in found.items()}
    assert judged == dict.fromkeys(found, "allow")


PERMISSIVE_SPELLINGS = {
    "python:pillow": "MIT-CMU",
    "python:protobuf": "3-Clause BSD License",
    "python:transformers": "Apache 2.0 License",
    "python:pypdfium2": "BSD-3-Clause, Apache-2.0, dependency licenses",
}
"""Four permissive license spellings from pip-licenses."""


def test_common_license_spellings_pass_a_permissive_ship() -> None:
    for text in PERMISSIVE_SPELLINGS.values():
        assert verdict(text, "private", TABLE) == "allow", text
    direct = frozenset(PERMISSIVE_SPELLINGS)
    report = build_report(PERMISSIVE_SPELLINGS, policy("permissive"), TABLE, direct)
    assert {entry["severity"] for entry in report.values()} == {""}
    assert {entry["verdict"] for entry in report.values()} == {"vendor-with-notice"}


def test_a_comma_list_is_judged_together() -> None:
    assert verdict("MIT, GPL-3.0", "permissive", TABLE) == "clean-room"
    assert verdict("MIT, dependency licenses", "private", TABLE) == "allow"
    assert verdict("dependency licenses", "private", TABLE) == "avoid"
    assert verdict("Apache License, Version 2.0", "private", TABLE) == "allow"


@pytest.mark.parametrize(
    "name",
    [
        "HPND",
        "MIT-CMU",
        "GNU Library or Lesser General Public License (LGPL)",
        "CC-BY-3.0",
        "CC-BY-4.0",
        "CC0-1.0",
        "Public Domain",
        "Apache 2",
        "Apache License 2.0",
        "BSD-2-Clause",
        "BSD 2-Clause License",
        "BSD-3-Clause",
        "BSD 3-Clause License",
        "3-Clause BSD License",
        "Modified BSD License",
        "New BSD License",
        "Simplified BSD License",
        "PSF-2.0",
        "PSF License",
        "Unlicense",
        "The Unlicense",
        "0BSD",
        "Zlib",
        "zlib/libpng License",
        "BlueOak-1.0.0",
    ],
)
def test_common_ids_and_names_are_known(name: str) -> None:
    assert verdict(name, "private", TABLE) == "allow", name


def test_with_uses_the_base_license_and_known_exceptions() -> None:
    gpl = "GPL-2.0-only"
    assert verdict(gpl, "proprietary", TABLE) == "avoid"
    assert verdict(f"{gpl} WITH Classpath-exception-2.0", "proprietary", TABLE) == (
        "dynamic-link-only"
    )
    assert verdict(f"{gpl} WITH Made-up-exception", "proprietary", TABLE) == "avoid"
    assert verdict("Apache-2.0 WITH LLVM-exception", "permissive", TABLE) == (
        "vendor-with-notice"
    )


def test_gpl_in_permissive_ship_fails() -> None:
    report = build_report(
        {"python:some-pkg": "GPL-3.0-only"},
        policy("permissive"),
        TABLE,
        frozenset({"python:some-pkg"}),
    )
    assert report["python:some-pkg"]["verdict"] == "clean-room"
    assert report["python:some-pkg"]["severity"] == "fail"
    transitive = build_report(
        {"python:some-pkg": "GPL-3.0-only"}, policy("permissive"), TABLE, frozenset()
    )
    assert transitive["python:some-pkg"]["severity"] == "warn"
    proprietary = build_report(
        {"python:x": "GPL-3.0-only"},
        policy("proprietary"),
        TABLE,
        frozenset({"python:x"}),
    )
    assert proprietary["python:x"]["severity"] == "fail"


NVIDIA = {
    "python:torch": (
        "Apache-2.0 AND Apache-2.0 WITH LLVM-exception AND BSD-2-Clause AND "
        "BSD-3-Clause AND BSL-1.0 AND ISC AND MIT AND Zlib"
    ),
    "python:nvidia-cublas": "LicenseRef-NVIDIA-Proprietary",
    "python:nvidia-cusparselt-cu13": "NVIDIA Proprietary Software",
    "python:cuda-toolkit": "UNKNOWN",
}
"""torch and three CUDA dependencies as reported by pip-licenses."""


def test_a_transitive_avoid_warns_unless_the_repo_bundles_its_environment() -> None:
    direct = frozenset({"python:torch"})
    report = build_report(NVIDIA, policy("permissive"), TABLE, direct)
    assert report["python:torch"]["severity"] == ""
    for name in ("python:nvidia-cublas", "python:nvidia-cusparselt-cu13"):
        assert report[name]["verdict"] == "avoid"
        assert report[name]["severity"] == "warn"
    assert report["python:cuda-toolkit"]["severity"] == "warn"
    bundled = policy("permissive", "bundles = true\n")
    assert bundled.bundles
    shipped = build_report(NVIDIA, bundled, TABLE, direct)
    assert shipped["python:nvidia-cublas"]["severity"] == "fail"
    assert shipped["python:cuda-toolkit"]["severity"] == "fail"


def test_a_direct_dependency_with_an_avoid_license_still_fails() -> None:
    report = build_report(
        {"python:nvidia-cublas": "LicenseRef-NVIDIA-Proprietary"},
        policy("permissive"),
        TABLE,
        frozenset({"python:nvidia-cublas"}),
    )
    assert report["python:nvidia-cublas"]["severity"] == "fail"
    with pytest.raises(ConfigError, match="bundles"):
        parse_config('[licenses]\nbundles = "yes"\n')


def test_agpl_private_allows_fork_only_note() -> None:
    judged = judge("AGPL-3.0-only", "private", TABLE)
    assert judged.verdict == "allow"
    assert "fork only if never served to others" in judged.note
    assert verdict("AGPL-3.0-only", "permissive", TABLE) == "avoid"
    report = build_report({"python:a": "AGPL-3.0"}, policy(), TABLE, frozenset())
    assert report["python:a"]["severity"] == "warn"


def test_unknown_license_fails_without_override() -> None:
    assert verdict("UNKNOWN", "private", TABLE) == "avoid"
    assert verdict("Custom: see LICENSE.txt", "private", TABLE) == "avoid"
    assert verdict("MIT AND", "private", TABLE) == "avoid"
    direct = frozenset({"python:mystery"})
    report = build_report({"python:mystery": "UNKNOWN"}, policy(), TABLE, direct)
    assert report["python:mystery"]["severity"] == "fail"
    overridden = policy(
        overrides='[licenses.overrides."python:mystery"]\n'
        'license = "MIT"\nreason = "upstream readme says MIT licensed"\n'
    )
    again = build_report({"python:mystery": "UNKNOWN"}, overridden, TABLE, frozenset())
    assert again["python:mystery"]["verdict"] == "allow"
    assert again["python:mystery"]["severity"] == ""


def test_override_needs_reason() -> None:
    with pytest.raises(ConfigError, match="at least 5 words"):
        cfg(
            overrides='[licenses.overrides."python:m"]\nlicense = "MIT"\n'
            'reason = "it is fine"\n'
        )
    with pytest.raises(ConfigError, match="reason"):
        cfg(overrides='[licenses.overrides."python:m"]\nlicense = "MIT"\n')
    with pytest.raises(ConfigError, match="ecosystem"):
        cfg(overrides='[licenses.overrides.m]\nlicense = "MIT"\nreason = "a b c d e"\n')
    with pytest.raises(ConfigError, match="ship must be"):
        parse_config('[licenses]\nship = "open"\n')


def test_busl_is_clean_room() -> None:
    assert verdict("BUSL-1.1", "permissive", TABLE) == "clean-room"
    assert verdict("BUSL-1.1", "proprietary", TABLE) == "clean-room"
    assert verdict("LGPL-3.0-only", "permissive", TABLE) == "dynamic-link-only"
    assert verdict("MPL-2.0", "proprietary", TABLE) == "vendor-with-notice"
    assert verdict("MIT", "private", TABLE) == "allow"


def test_source_available_private_warns_and_does_not_fail() -> None:
    assert verdict("BUSL-1.1", "private", TABLE) == "allow"
    report = build_report(
        {"python:b": "BUSL-1.1"}, policy(), TABLE, frozenset({"python:b"})
    )
    assert report["python:b"]["severity"] == "warn"
    assert "read the terms" in report["python:b"]["note"]
    shipped = build_report(
        {"python:b": "BUSL-1.1"}, policy("permissive"), TABLE, frozenset({"python:b"})
    )
    assert shipped["python:b"]["severity"] == "fail"


def test_licenses_table_without_ship_means_private() -> None:
    assert parse_config("[licenses]\n").reuse.licenses == LicensePolicy("private", {})
    overridden = parse_config(
        '[licenses.overrides."python:m"]\nlicense = "MIT"\n'
        'reason = "upstream readme says MIT licensed"\n'
    ).reuse.licenses
    assert overridden is not None
    assert overridden.ship == "private"
    assert list(overridden.overrides) == ["python:m"]


def test_policy_rejects_unknown_keys_and_ecosystems() -> None:
    with pytest.raises(ConfigError, match="unknown key"):
        parse_config('[licenses]\nship = "private"\nshipp = "x"\n')
    with pytest.raises(ConfigError, match="ecosystem"):
        cfg(
            overrides='[licenses.overrides."ruby:m"]\nlicense = "MIT"\n'
            'reason = "a b c d e"\n'
        )
    assert parse_config("").reuse.licenses is None


def test_common_free_text_names_resolve() -> None:
    cases = {
        "MIT License": "vendor-with-notice",
        "BSD License": "vendor-with-notice",
        "Apache Software License": "vendor-with-notice",
        "Apache License, Version 2.0": "vendor-with-notice",
        "Apache 2.0": "vendor-with-notice",
        "GNU General Public License v3 (GPLv3)": "clean-room",
        "GNU General Public License v3 or later (GPLv3+)": "clean-room",
        "GNU Lesser General Public License v3 (LGPLv3)": "dynamic-link-only",
        "Mozilla Public License 2.0 (MPL 2.0)": "vendor-with-notice",
        "ISC License (ISCL)": "vendor-with-notice",
        "Python Software Foundation License": "vendor-with-notice",
        "The Unlicense (Unlicense)": "vendor-with-notice",
    }
    for name, expected in cases.items():
        assert verdict(name, "permissive", TABLE) == expected, name


def test_table_has_the_spec_rows() -> None:
    rows = {
        "mit": ("depend; vendor part", "vendor with notice", "vendor with notice"),
        "apache-2.0": (
            "depend; vendor part",
            "vendor with NOTICE and change marks",
            "same as permissive: vendor with NOTICE and change marks",
        ),
        "mpl-2.0": (
            "depend; fork",
            "vendored files stay MPL",
            "keep MPL files separate",
        ),
        "none": ("no license: avoid",) * 3,
    }
    notes = {
        "mit": TABLE.rules["permissive"],
        "apache-2.0": TABLE.rules["apache-2.0"],
        "mpl-2.0": TABLE.rules["mpl-2.0"],
        "none": TABLE.rules["none"],
    }
    for name, expected in rows.items():
        got = tuple(notes[name][ship].note for ship in SHIPS)
        assert got == expected


def test_inventory_parsers_read_recorded_output() -> None:
    assert parse_pip_licenses(PIP) == {
        "python:pyyaml": "MIT License",
        "python:some-pkg": "GPL-3.0-only",
        "python:mystery": "UNKNOWN",
    }
    assert parse_cargo_metadata(CARGO) == {
        "rust:serde": "MIT OR Apache-2.0",
        "rust:odd-crate": "UNKNOWN",
    }
    assert parse_license_checker(NPM, "app") == {
        "npm:left-pad": "MIT",
        "npm:@scope/pkg": "MIT AND Apache-2.0",
    }
    assert verdict("MIT License", "permissive", TABLE) == "vendor-with-notice"


def _fake(directory: Path, name: str, output: str) -> Path:
    script = directory / name
    script.write_text(
        f"#!/bin/sh\necho \"$@\" >> '{directory}/{name}.log'\ncat <<'EOF'\n{output}\nEOF\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def _read(repo: Path, ecosystem: str) -> EcosystemLicenses:
    found = ecosystem_inventory(repo, ecosystem)
    assert isinstance(found, EcosystemLicenses), found
    return found


def _python_repo(repo: Path, pyproject: str = "") -> None:
    (repo / ".venv" / "bin").mkdir(parents=True)
    (repo / ".venv" / "bin" / "python").write_text("")
    if pyproject:
        (repo / "pyproject.toml").write_text(pyproject)


def test_inventory_runs_each_ecosystem_tool_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, tools = tmp_path / "repo", tmp_path / "tools"
    _python_repo(repo)
    (repo / "Cargo.toml").write_text('[package]\nname = "mine"\n')
    (repo / "Cargo.lock").write_text("")
    (repo / "package.json").write_text('{"name": "app"}')
    (repo / "node_modules").mkdir()
    tools.mkdir()
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_PIP_LICENSES", str(_fake(tools, "pip", PIP))
    )
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_CARGO", str(_fake(tools, "cargo", CARGO)))
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_LICENSE_CHECKER", str(_fake(tools, "lc", NPM))
    )
    assert _read(repo, "python").licenses["python:pyyaml"] == "MIT License"
    assert _read(repo, "rust").licenses["rust:serde"] == "MIT OR Apache-2.0"
    npm = _read(repo, "npm").licenses
    assert npm["npm:left-pad"] == "MIT"
    assert "app" not in " ".join(npm)
    assert sorted(p.name for p in repo.iterdir()) == [
        ".venv",
        "Cargo.lock",
        "Cargo.toml",
        "node_modules",
        "package.json",
    ]


def test_inventory_skips_ecosystems_the_repo_lacks(tmp_path: Path) -> None:
    assert [ecosystem_inventory(tmp_path, e) for e in ECOSYSTEMS] == [None] * 3


def test_declared_dependencies_without_an_environment_fail(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\ndependencies = ["PyYAML"]\n'
    )
    (tmp_path / "package.json").write_text('{"dependencies": {"left-pad": "1"}}')
    config = cfg("permissive")
    shared = SharedInputs(files=[], test_files=[])
    python = licenses_source("python")(tmp_path, config, shared)
    npm = licenses_source("npm")(tmp_path, config, shared)
    assert isinstance(python, ToolResult)
    assert isinstance(npm, ToolResult)
    assert python.error == ("no installed environment to read; run `uv sync` first")
    assert npm.error == "no installed environment to read; run `npm ci` first"


SAMPLE_UI_PACKAGE = json.dumps(
    {
        "name": "@sample-org/widget-ui",
        "license": "Unlicense",
        "dependencies": {
            "@dnd-kit/core": "^6.3.1",
            "@dnd-kit/sortable": "^10.0.0",
            "@radix-ui/react-accordion": "^1.2.12",
        },
        "devDependencies": {"@playwright/test": "^1.57.0"},
    }
)


def test_an_npm_install_that_left_no_packages_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A UI project after a failed offline pnpm install: only .cache and .pnpm."""
    (tmp_path / "package.json").write_text(SAMPLE_UI_PACKAGE)
    (tmp_path / "node_modules" / ".cache").mkdir(parents=True)
    (tmp_path / "node_modules" / ".pnpm").mkdir()
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_LICENSE_CHECKER", str(_fake(tmp_path, "lc", "{}"))
    )
    result = licenses_source("npm")(
        tmp_path, cfg("permissive"), SharedInputs(files=[], test_files=[])
    )
    assert isinstance(result, ToolResult)
    assert result.error == (
        "no installed environment to read: node_modules holds none of the 3 "
        "declared dependencies; run `npm ci` first"
    )
    assert not (tmp_path / "lc.log").exists()


def test_some_npm_packages_missing_is_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "package.json").write_text(SAMPLE_UI_PACKAGE)
    installed = tmp_path / "node_modules" / "@dnd-kit" / "core"
    installed.mkdir(parents=True)
    (installed / "package.json").write_text("{}")
    lc = json.dumps({"@dnd-kit/core@6.3.1": {"licenses": "MIT"}})
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_LICENSE_CHECKER", str(_fake(tmp_path, "lc", lc))
    )
    found = _read(tmp_path, "npm")
    assert found.licenses == {"npm:@dnd-kit/core": "MIT"}
    assert found.note == (
        "npm: node_modules lacks 2 of 3 declared dependencies "
        "(@dnd-kit/sortable, @radix-ui/react-accordion); their licenses were not read"
    )


def test_a_venv_without_the_declared_packages_is_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _python_repo(
        tmp_path,
        '[project]\nname = "x"\ndependencies = ["torch>=2", "pillow"]\n',
    )
    only_tools = json.dumps([{"Name": "ruff", "Version": "1", "License": "MIT"}])
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_PIP_LICENSES", str(_fake(tmp_path, "pip", only_tools))
    )
    result = ecosystem_inventory(tmp_path, "python")
    assert isinstance(result, ToolResult)
    assert result.error == (
        "no installed environment to read: .venv holds none of the 2 "
        "declared dependencies; run `uv sync` first"
    )


def test_no_declared_dependencies_and_no_environment_judge_nothing(
    tmp_path: Path,
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\n[dependency-groups]\ndev = ["pytest"]\n'
    )
    (tmp_path / "package.json").write_text('{"devDependencies": {"jest": "1"}}')
    assert ecosystem_inventory(tmp_path, "python") is None
    assert _read(tmp_path, "npm") == EcosystemLicenses()


def test_a_missing_npx_still_yields_the_python_verdicts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _python_repo(tmp_path, '[project]\nname = "x"\ndependencies = ["mystery"]\n')
    (tmp_path / "package.json").write_text("{}")
    (tmp_path / "node_modules").mkdir()
    tools = tmp_path / "tools"
    tools.mkdir()
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_PIP_LICENSES", str(_fake(tools, "pip", PIP))
    )
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_LICENSE_CHECKER", str(tools / "missing-npx")
    )
    config = cfg("permissive")
    shared = SharedInputs(files=[], test_files=[])
    npm = licenses_source("npm")(tmp_path, config, shared)
    assert isinstance(npm, ToolResult)
    assert "not found" in npm.error
    python = licenses_source("python")(tmp_path, config, shared)
    assert isinstance(python, SourceResult)
    rows = license_rows(python.extra)
    assert ("python:mystery", "fail") in [(r[0], r[2]) for r in rows]


def test_inventory_reports_unreadable_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "Cargo.toml").write_text("")
    (tmp_path / "Cargo.lock").write_text("")
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_CARGO", str(_fake(tmp_path, "cargo", "not json"))
    )
    result = ecosystem_inventory(tmp_path, "rust")
    assert isinstance(result, ToolResult)
    assert "unreadable" in result.error


def test_the_repos_own_python_package_is_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _python_repo(
        tmp_path,
        '[project]\nname = "Some_Pkg"\ndependencies = ["PyYAML", "some-pkg"]\n',
    )
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_PIP_LICENSES", str(_fake(tmp_path, "pip", PIP))
    )
    found = _read(tmp_path, "python").licenses
    assert "python:some-pkg" not in found
    assert "python:pyyaml" in found


GPL_DEV_PIP = json.dumps(
    [
        {"Name": "PyYAML", "Version": "6.0", "License": "MIT License"},
        {"Name": "gpl_tool", "Version": "1", "License": "GPL-3.0-only"},
        {"Name": "lint-thing", "Version": "1", "License": "GPL-3.0-only"},
        {"Name": "pkg-deep", "Version": "1", "License": "BSD License"},
    ]
)
GPL_DEV_PYPROJECT = (
    '[project]\nname = "app"\ndependencies = ["PyYAML"]\n'
    '[project.optional-dependencies]\ndev = ["lint-thing"]\nfast = ["pkg-deep"]\n'
    '[dependency-groups]\ndev = ["gpl-tool"]\n'
)


def test_a_gpl_dev_tool_does_not_fail_a_permissive_ship(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _python_repo(tmp_path, GPL_DEV_PYPROJECT)
    (tmp_path / "uv.lock").write_text("")
    tools = tmp_path / "tools"
    tools.mkdir()
    exported = "pyyaml==6.0\npkg-deep==1 ; sys_platform == 'linux'\n"
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_UV", str(_fake(tools, "uv", exported)))
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_PIP_LICENSES", str(_fake(tools, "pip", GPL_DEV_PIP))
    )
    result = licenses_source("python")(
        tmp_path, cfg("permissive"), SharedInputs(files=[], test_files=[])
    )
    assert isinstance(result, SourceResult)
    report = result.extra["licenses:python"]
    assert isinstance(report, dict)
    assert sorted(report) == ["python:pkg-deep", "python:pyyaml"]
    assert license_rows(result.extra) == []
    logged = (tools / "uv.log").read_text()
    for flag in ("export", "--no-dev", "--frozen", "--offline", "--all-extras"):
        assert flag in logged
    assert "--no-extra dev" in logged
    assert "--no-extra fast" not in logged


def test_without_uv_export_the_direct_runtime_dependencies_are_judged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _python_repo(tmp_path, GPL_DEV_PYPROJECT)
    tools = tmp_path / "tools"
    tools.mkdir()
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_PIP_LICENSES", str(_fake(tools, "pip", GPL_DEV_PIP))
    )
    found = _read(tmp_path, "python")
    assert sorted(found.licenses) == ["python:pkg-deep", "python:pyyaml"]
    assert found.note.startswith("python: no uv.lock, so only the direct runtime")
    (tmp_path / "uv.lock").write_text("")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_UV", str(tools / "missing-uv"))
    failed_export = _read(tmp_path, "python")
    assert "uv export failed" in failed_export.note
    result = licenses_source("python")(
        tmp_path, cfg("permissive"), SharedInputs(files=[], test_files=[])
    )
    assert isinstance(result, SourceResult)
    [(identity, detail, severity)] = license_rows(result.extra)
    assert (identity, severity) == ("python", "warn")
    assert "direct runtime dependencies" in detail


def test_nothing_shipped_runs_no_license_tool(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _python_repo(tmp_path, '[project]\nname = "x"\n[dependency-groups]\ndev = ["a"]\n')
    (tmp_path / "uv.lock").write_text("")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_UV", str(_fake(tmp_path, "uv", "")))
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_PIP_LICENSES", str(_fake(tmp_path, "pip", PIP))
    )
    assert _read(tmp_path, "python") == EcosystemLicenses()
    assert not (tmp_path / "pip.log").exists()


CARGO_RESOLVED = json.dumps(
    {
        "workspace_members": ["mine 0.1.0"],
        "packages": [
            {"id": "mine 0.1.0", "name": "mine", "license": None, "source": None},
            {"id": "serde 1", "name": "serde", "license": "MIT", "source": "reg"},
            {"id": "cc 1", "name": "cc", "license": "MIT", "source": "reg"},
            {"id": "gpl 1", "name": "gpl-test", "license": "GPL-3.0", "source": "reg"},
            {"id": "deep 1", "name": "deep", "license": "GPL-3.0", "source": "reg"},
        ],
        "resolve": {
            "nodes": [
                {
                    "id": "mine 0.1.0",
                    "deps": [
                        {"pkg": "serde 1", "dep_kinds": [{"kind": None}]},
                        {"pkg": "cc 1", "dep_kinds": [{"kind": "build"}]},
                        {"pkg": "gpl 1", "dep_kinds": [{"kind": "dev"}]},
                    ],
                },
                {"id": "gpl 1", "deps": [{"pkg": "deep 1", "dep_kinds": [{}]}]},
            ]
        },
    }
)


def test_cargo_follows_only_normal_and_build_edges() -> None:
    assert parse_cargo_metadata(CARGO_RESOLVED) == {
        "rust:serde": "MIT",
        "rust:cc": "MIT",
    }


def test_rust_without_a_lock_is_not_run_so_none_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "Cargo.toml").write_text("")
    monkeypatch.setenv(
        "AGENT_PRACTICE_SPRAWL_CARGO", str(_fake(tmp_path, "cargo", CARGO))
    )
    result = ecosystem_inventory(tmp_path, "rust")
    assert isinstance(result, ToolResult)
    assert "Cargo.lock" in result.error
    assert not (tmp_path / "cargo.log").exists()


@pytest.mark.skipif(
    os.name != "posix",
    reason="the stand-in tools are extensionless shell scripts on a POSIX PATH",
)
def test_tool_commands_pin_versions_and_stay_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, bin_dir = tmp_path / "repo", tmp_path / "bin"
    _python_repo(repo)
    (repo / "Cargo.toml").write_text("")
    (repo / "Cargo.lock").write_text("")
    (repo / "package.json").write_text("{}")
    (repo / "node_modules").mkdir()
    bin_dir.mkdir()
    for name, output in (("uvx", PIP), ("cargo", CARGO), ("npx", NPM)):
        _fake(bin_dir, name, output)
    for var in (
        "AGENT_PRACTICE_SPRAWL_PIP_LICENSES",
        "AGENT_PRACTICE_SPRAWL_CARGO",
        "AGENT_PRACTICE_SPRAWL_LICENSE_CHECKER",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    for ecosystem in ECOSYSTEMS:
        assert not isinstance(ecosystem_inventory(repo, ecosystem), ToolResult)
    logged = {n: (bin_dir / f"{n}.log").read_text() for n in ("uvx", "cargo", "npx")}
    assert f"pip-licenses=={PIP_LICENSES_VERSION}" in logged["uvx"]
    assert f"license-checker-rseidelsohn@{LICENSE_CHECKER_VERSION}" in logged["npx"]
    assert "--offline --locked" in logged["cargo"]
    assert set(ECOSYSTEMS) == {"python", "rust", "npm"}


def test_direct_dependencies_come_from_the_manifests(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\ndependencies = ["PyYAML>=6", "some_pkg[extra]"]\n'
        '[project.optional-dependencies]\ntest = ["pytest-cov"]\nfast = ["orjson"]\n'
        '[dependency-groups]\ndev = ["pytest", {include-group = "other"}]\n'
    )
    (tmp_path / "Cargo.toml").write_text(
        '[dependencies]\nserde = "1"\nrenamed = { package = "real_name", version = "1" }\n'
        '[dev-dependencies]\nproptest = "1"\n'
    )
    (tmp_path / "package.json").write_text(
        '{"dependencies": {"left-pad": "1"}, "devDependencies": {"jest": "1"}}'
    )
    assert direct_dependencies(tmp_path) == {
        "python:pyyaml",
        "python:some-pkg",
        "python:orjson",
        "rust:serde",
        "rust:real-name",
        "npm:left-pad",
    }


def test_findings_fail_for_avoid_and_warn_for_link_only() -> None:
    report = build_report(
        {
            "python:a": "UNKNOWN",
            "python:b": "LGPL-3.0-only",
            "python:c": "MIT",
        },
        policy("permissive"),
        TABLE,
        frozenset({"python:a"}),
    )
    measured = Measurement({}, {}, {"licenses:python": report}, {}, {}, {})
    config = cfg("permissive")
    findings = [
        f
        for f in compare(measured, Baseline(sections={}), config)
        if f.kind == "license"
    ]
    assert [(f.identity, f.severity) for f in findings] == [
        ("python:a", "fail"),
        ("python:b", "warn"),
    ]
    assert "do not copy" in findings[1].detail


def test_the_licenses_source_is_registered_as_full() -> None:
    names = {src.name: src.cost for src in REGISTRY}
    assert {names[f"licenses-{e}"] for e in ECOSYSTEMS} == {"full"}


@pytest.mark.parametrize("with_venv", [False, True])
@pytest.mark.parametrize("manifest", ["requirements.txt", "setup.py", "setup.cfg"])
def test_a_non_pyproject_python_repo_is_unavailable(
    tmp_path: Path, manifest: str, *, with_venv: bool
) -> None:
    (tmp_path / manifest).write_text("requests\n")
    if with_venv:
        (tmp_path / ".venv" / "bin").mkdir(parents=True)
        (tmp_path / ".venv" / "bin" / "python").write_text("")
    result = ecosystem_inventory(tmp_path, "python")
    assert isinstance(result, ToolResult)
    assert result.error == (
        "no pyproject.toml dependency list to read; "
        "licenses-python reads pyproject projects only"
    )
