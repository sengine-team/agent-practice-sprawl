"""C++ ABI drift, with ``abidw`` and ``abidiff`` faked through their override variables."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.config.model import Contracts, CppLibrary
from agent_practice_sprawl.contracts.check import Drift, contract_drift

if TYPE_CHECKING:
    from pathlib import Path

REPORT = """\
Functions changes summary: 1 Removed, 1 Changed, 0 Added functions

1 Removed function:

  [D] 'function void engine::stop(int)'    {_ZN6engine4stopEi}

1 function with some indirect sub-type change:

  [C] 'function int engine::run(const engine::Config&)' at run.cc:3:1 has some indirect sub-type changes:

1 Removed variable:

  [D] 'variable int engine::level'    {_ZN6engine5levelE}
"""


LIB = CppLibrary("engine", "build/libengine.so", ("include/engine",))


def fake_tool(tmp_path: Path, name: str, text: str, code: int) -> str:
    """A command for one fake tool that prints ``text`` and exits ``code``."""
    out = tmp_path / f"{name}.out"
    out.write_text(text, encoding="utf-8")
    script = tmp_path / f"{name}.py"
    script.write_text(
        "import sys\n"
        f"sys.stdout.write(open({str(out)!r}, encoding='utf-8').read())\n"
        f"sys.exit({code})\n",
        encoding="utf-8",
    )
    return f"{sys.executable} {script}"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    repo = tmp_path / "repo"
    (repo / "build").mkdir(parents=True)
    (repo / "build" / "libengine.so").write_bytes(b"\x7fELF")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ABIDW", fake_tool(tmp_path, "abidw", "<abi-corpus/>\n", 0))  # fmt: skip
    return repo


def run(root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int) -> object:  # fmt: skip
    (root / ".sprawl" / "abi").mkdir(parents=True, exist_ok=True)
    (root / ".sprawl" / "abi" / "engine.abi").write_text("<abi-corpus/>\n", encoding="utf-8")  # fmt: skip
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ABIDIFF", fake_tool(tmp_path, "abidiff", REPORT, code))  # fmt: skip
    return contract_drift(root, Contracts(cpp_libraries=(LIB,)), None)


def test_incompatible_gives_one_finding_per_symbol(root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    found = run(root, tmp_path, monkeypatch, 12)
    assert found == Drift(
        {
            "engine::void engine::stop(int): incompatible": 1,
            "engine::int engine::run(const engine::Config&): incompatible": 1,
            "engine::int engine::level: incompatible": 1,
        }
    )


def test_compatible_change_gives_none(root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    assert run(root, tmp_path, monkeypatch, 4) == Drift({})
    assert run(root, tmp_path, monkeypatch, 0) == Drift({})


@pytest.mark.parametrize("code", [1, 2, 3, 9])
def test_error_bits_are_unavailable(root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int) -> None:  # fmt: skip
    assert not isinstance(run(root, tmp_path, monkeypatch, code), Drift)


def test_missing_abidiff_is_unavailable(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    (root / ".sprawl" / "abi").mkdir(parents=True)
    (root / ".sprawl" / "abi" / "engine.abi").write_text("x", encoding="utf-8")
    monkeypatch.setenv("AGENT_PRACTICE_SPRAWL_ABIDIFF", str(root / "no-such-abidiff"))
    assert not isinstance(contract_drift(root, Contracts(cpp_libraries=(LIB,)), None), Drift)  # fmt: skip


def test_unbuilt_library_is_unavailable(root: Path) -> None:
    (root / "build" / "libengine.so").unlink()
    assert not isinstance(contract_drift(root, Contracts(cpp_libraries=(LIB,)), None), Drift)  # fmt: skip


def test_no_stored_dump_writes_one_and_notes(root: Path) -> None:
    found = contract_drift(root, Contracts(cpp_libraries=(LIB,)), None)
    assert isinstance(found, Drift)
    assert found.counts == {}
    assert found.carry == ("engine::",)
    assert "wrote .sprawl/abi/engine.abi" in found.notes[0]
    assert (root / ".sprawl" / "abi" / "engine.abi").read_text(encoding="utf-8") == "<abi-corpus/>\n"  # fmt: skip
