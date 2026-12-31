"""What the reimplementation rules leave alone, and the near cases they still catch."""

from __future__ import annotations

import textwrap
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.readers.astgrep import ASTGREP_ENV, run_astgrep
from agent_practice_sprawl.readers.capabilities import RULES_DIR
from agent_practice_sprawl.readers.packages import PythonTargets
from agent_practice_sprawl.reuse.reimplementation import reimplementations

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


def purposes(root: Path, code: str, pyproject: str = "") -> set[str]:
    source = "import hashlib\nimport json\n\n\n" + textwrap.dedent(code)
    (root / "src").mkdir()
    (root / "src" / "a.py").write_text(source, encoding="utf-8")
    (root / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    found = run_astgrep(root, ["src/a.py"], RULES_DIR / "purpose" / "sgconfig.yml")
    assert isinstance(found, list)
    counts = reimplementations(found, parse_config(""), [], PythonTargets(root))
    return {ident.rpartition("#")[2] for ident in counts}


@pytest.mark.parametrize(
    "body",
    [
        "return json.loads(path.read_text())",
        "return json.loads(path.read_text(encoding='utf-8'))",
        "data = json.loads(path.read_text())\n    return json.dumps(data)",
    ],
)
def test_the_json_read_the_guide_asks_for_is_no_finding(
    tmp_path: Path, body: str
) -> None:
    assert purposes(tmp_path, f"def f(path):\n    {body}\n") == set()


@pytest.mark.parametrize(
    "body",
    [
        "text = path.read_text()\n    return json.loads(text)",
        "with open(path) as f:\n        return json.loads(f.read())",
        "with open(path) as f:\n        return json.load(f)",
        "path.write_text(json.dumps(1))",
        "data = json.loads(path.read_text())\n    path.write_text(json.dumps(data))",
        "return json.loads(clean(path.read_text()))",
    ],
)
def test_other_json_file_code_is_still_a_finding(tmp_path: Path, body: str) -> None:
    assert purposes(tmp_path, f"def f(path):\n    {body}\n") == {"json-io"}


HASH = "def f(path):\n    return hashlib.sha256(path.read_bytes()).hexdigest()\n"
OLD_FOLDER = """
[project]
requires-python = ">=3.12"
[tool.basedpyright]
executionEnvironments = [{ root = "%s", pythonVersion = "3.10" }]
"""


@pytest.mark.parametrize(
    "pyproject",
    ['[project]\nrequires-python = ">=3.10"\n', OLD_FOLDER % "src", OLD_FOLDER % "."],
)
def test_file_hash_is_no_finding_before_file_digest_exists(
    tmp_path: Path, pyproject: str
) -> None:
    assert purposes(tmp_path, HASH, pyproject) == set()


@pytest.mark.parametrize(
    "pyproject",
    ["", "not toml [", '[project]\nrequires-python = ">=3.11"\n', OLD_FOLDER % "lib"],
)
def test_file_hash_is_a_finding_where_file_digest_exists(
    tmp_path: Path, pyproject: str
) -> None:
    assert purposes(tmp_path, HASH, pyproject) == {"file-hash"}
