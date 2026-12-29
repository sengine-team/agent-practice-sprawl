"""A broad ``except`` is swallowed only when nothing learns of the error."""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.readers.capabilities import RULES_DIR
from agent_practice_sprawl.smells import Tally, python_smells
from agent_practice_sprawl.smells.catalogue import load_catalogue
from agent_practice_sprawl.smells.handlers import reporting_handlers
from agent_practice_sprawl.smells.python_output import UnparsedFiles
from agent_practice_sprawl.smells.ruff import RUFF_ENV

if TYPE_CHECKING:
    from pathlib import Path


def reported(root: Path, handler: str) -> bool:
    source = f"async def f():\n    try:\n        go()\n    {handler}\n"
    (root / "a.py").write_text(source, encoding="utf-8")
    return 4 in reporting_handlers(root / "a.py")


@pytest.mark.parametrize(
    "handler",
    [
        "except Exception as exc:\n        log.warning('no go: %s', exc)",
        "except Exception as exc:\n        return {'ok': False, 'error': str(exc)}",
        "except Exception as exc:\n        state['error'] = f'{exc!r}'",
        "except Exception as exc:\n        self.error = exc",
        "except Exception as exc:\n        errors.append(exc)",
        "except Exception as exc:\n        message = f'{exc}'\n        log.error(message)",
        "except Exception as exc:\n        if exc.errno == 2:\n            log.info('gone: %s', exc)\n        else:\n            raise",
        "except Exception as exc:\n        log.bind(error=exc).warning('no go')",
        "except Exception as exc:\n        try:\n            go()\n        finally:\n            log.error(exc)",
        "except Exception as exc:\n        for line in str(exc).splitlines():\n            print(line)",
        "except Exception as exc:\n        with lock:\n            failed(exc)",
        "except Exception as exc:\n        return [f'{name}: {exc}' for name in names]",
        "except Exception as exc:\n        await tell(exc)",
        "except Exception as exc:\n        yield str(exc)",
        "except Exception as exc:\n        exc.add_note('here')\n        return exc",
        "except (\n        Exception\n    ) as exc:\n        report(exc)",
        "except Exception:\n        log.exception('no go')",
        "except Exception:\n        self.logger.exception('no go')",
        "except Exception:\n        log.warning('no go', exc_info=True)",
        "except Exception:\n        traceback.print_exc(file=sys.stderr)",
        "except Exception as exc:\n        _ = sys.stderr.write(f'{exc!r}')",
        "except Exception as exc:\n        log.log(logging.WARNING, 'no go: %s', exc)",
    ],
)
def test_a_handler_that_reports_the_error_is_no_finding(
    tmp_path: Path, handler: str
) -> None:
    assert reported(tmp_path, handler)


@pytest.mark.parametrize(
    "handler",
    [
        "except Exception:\n        pass",
        "except Exception:\n        return None",
        "except Exception:\n        log.warning('no go')",
        "except Exception:\n        log.warning('no go', exc_info=False)",
        "except Exception:\n        log.debug('no go', exc_info=True)",
        "except Exception:\n        return future.exception()",
        "except Exception:\n        future.exception(3)",
        "except Exception:\n        log.warning('no go', exc_info=verbose)",
        "except Exception as exc:\n        return None",
        "except Exception as exc:\n        _ = exc",
        "except Exception as exc:\n        _ = str(exc)",
        "except Exception as exc:\n        _ = log.debug('no go: %s', exc)",
        "except Exception as exc:\n        message = describe(exc)",
        "except Exception:\n        traceback.format_exc()",
        "except Exception:\n        table.print_exc()",
        "except Exception as exc:\n        log.log(logging.DEBUG, 'no go: %s', exc)",
        "except Exception as exc:\n        _unused = exc",
        "except Exception as exc:\n        last = exc",
        "except Exception as exc:\n        message = f'{exc}'",
        "except Exception as exc:\n        count = exc.args",
        "except Exception as exc:\n        str(exc)",
        "except Exception as exc:\n        type(exc)",
        "except Exception as exc:\n        assert exc",
        "except Exception as exc:\n        exc.args",
        "except Exception as exc:\n        exc.close()",
        "except Exception as exc:\n        exc = None\n        return exc",
        "except Exception as exc:\n        if False:\n            print(exc)",
        "except Exception as exc:\n        if verbose:\n            print(exc)",
        "except Exception as exc:\n        if quiet:\n            return None\n        print(exc)",
        "except Exception as exc:\n        log.debug('no go: %s', exc)",
        "except Exception as exc:\n        return isinstance(exc, KeyError)",
        "except Exception as exc:\n        return 'gone' in str(exc)",
        "except Exception as exc:\n        return 1 if exc.args else 2",
        "except Exception as exc:\n        if exc.errno == 2:\n            pass\n        return None",
        "except Exception as exc:\n        if type(exc) is KeyError:\n            return None",
        "except Exception as exc:\n        match exc:\n            case KeyError():\n                return None",
        "except Exception as exc:\n        return [exc for exc in rows]",
        "except Exception as exc:\n        return lambda exc: exc",
        "except Exception as exc:\n        return {exc: 1 for exc in rows}",
        "except Exception as exc:\n        try:\n            go()\n        except ValueError as inner:\n            log.error(inner)",
        "except Exception as exc:\n        try:\n            go()\n        except ValueError as exc:\n            log.error(exc)",
        "except Exception as exc:\n        try:\n            go()\n        except ValueError:\n            log.exception('no go')",
        "except Exception as exc:\n        for row in rows:\n            print(exc)",
    ],
)
def test_a_handler_that_can_hide_the_error_is_still_a_finding(
    tmp_path: Path, handler: str
) -> None:
    assert not reported(tmp_path, handler)


@pytest.mark.parametrize(
    ("source", "seen"),
    [
        ("def f():\n    last = None\n{}    raise last\n", True),
        ("def f():\n    last = None\n{}    return None\n", False),
        ("def f():\n    global last\n{}def g():\n    return last\n", True),
        ("def f():\n{}def g():\n    last = 1\n    return last\n", False),
    ],
)
def test_an_error_kept_in_a_name_is_seen_only_when_the_name_is_read(
    tmp_path: Path, source: str, seen: bool
) -> None:
    part = "    try:\n        go()\n    except Exception as exc:\n        last = exc\n"
    (tmp_path / "a.py").write_text(source.format(part), encoding="utf-8")
    assert bool(reporting_handlers(tmp_path / "a.py")) is seen


@pytest.mark.skipif(shutil.which("uvx") is None, reason="ruff cannot run without uvx")
def test_only_the_handler_that_hides_its_error_is_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(RUFF_ENV, raising=False)
    (tmp_path / "a.py").write_text(
        "def f():\n    try:\n        go()\n    except Exception as exc:\n        print(exc)\n"
        "def g():\n    try:\n        go()\n    except Exception as exc:\n        str(exc)\n",
        encoding="utf-8",
    )
    cat = load_catalogue(RULES_DIR / "smells/catalogue.toml", parse_config(""))
    found = python_smells(
        tmp_path, ["a.py"], cat, Tally([], [], cat), unparsed=UnparsedFiles()
    )
    assert isinstance(found, dict)
    assert sum(found["smell-swallowed-exception"].values()) == 1
