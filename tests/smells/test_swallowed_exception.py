"""A broad ``except`` is swallowed only when nothing learns of the error."""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.readers.capabilities import RULES_DIR
from agent_practice_sprawl.smells import Tally, python_smells
from agent_practice_sprawl.smells.catalogue import load_catalogue
from agent_practice_sprawl.smells.python_output import UnparsedFiles
from agent_practice_sprawl.smells.ruff import RUFF_ENV

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.skipif(
    shutil.which("uvx") is None,
    reason="uvx is not installed, so ruff cannot run",
)


@pytest.fixture(autouse=True)
def real_ruff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(RUFF_ENV, raising=False)


def swallowed(root: Path, handler: str) -> int:
    source = f"def f():\n    try:\n        go()\n    {handler}\n"
    (root / "a.py").write_text(source, encoding="utf-8")
    cat = load_catalogue(RULES_DIR / "smells/catalogue.toml", parse_config(""))
    found = python_smells(
        root, ["a.py"], cat, Tally([], [], cat), unparsed=UnparsedFiles()
    )
    assert isinstance(found, dict)
    return sum(found["smell-swallowed-exception"].values())


@pytest.mark.parametrize(
    "handler",
    [
        "except Exception as exc:\n        log.warning('no go: %s', exc)",
        "except Exception as exc:\n        return {'ok': False, 'error': str(exc)}",
        "except Exception as exc:\n        state['error'] = f'{exc!r}'",
        "except Exception as exc:\n        errors.append(exc)",
        "except (\n        Exception\n    ) as exc:\n        report(exc)",
        "except Exception as exc:\n        if exc.errno == 2:\n            log.warning('gone: %s', exc)",
        "except Exception as exc:\n        log.bind(error=exc).warning('no go')",
        "except Exception:\n        log.exception('no go')",
        "except Exception:\n        log.debug('no go', exc_info=True)",
    ],
)
def test_a_handler_that_reports_the_error_is_no_finding(
    tmp_path: Path, handler: str
) -> None:
    assert swallowed(tmp_path, handler) == 0


@pytest.mark.parametrize(
    "handler",
    [
        "except Exception:\n        pass",
        "except Exception:\n        return None",
        "except Exception:\n        log.warning('no go')",
        "except Exception:\n        log.debug('no go', exc_info=False)",
        "except Exception as exc:\n        return None",
        "except Exception as exc:\n        _ = exc",
        "except Exception as exc:\n        return isinstance(exc, KeyError)",
        "except Exception as exc:\n        if exc.errno == 2:\n            pass\n        return None",
        "except Exception as exc:\n        if type(exc) is KeyError:\n            return None",
        "except Exception as exc:\n        return 'gone' in str(exc)",
        "except Exception as exc:\n        return 1 if exc.args else 2",
        "except Exception as exc:\n        match exc:\n            case KeyError():\n                return None",
        "except Exception as exc:\n        exc.close()",
        "except Exception as exc:\n        exc.args",
        "except Exception as exc:\n        exc = None\n        return exc2",
    ],
)
def test_a_handler_that_hides_the_error_is_still_a_finding(
    tmp_path: Path, handler: str
) -> None:
    assert swallowed(tmp_path, handler) == 1
