"""Vulture findings on parameters of interface stubs are dropped."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.deadcode.python import vulture_unused

if TYPE_CHECKING:
    from pathlib import Path

SOURCE = '''\
from abc import ABC, abstractmethod
from typing import Protocol, overload


class Rules(Protocol):
    def flag(self, category_ids: list[int]) -> bool:
        ...


class Base(ABC):
    @abstractmethod
    def run(self, job: str) -> None:
        print("not a stub body")


@overload
def conv(value: int, extra: int) -> int: ...
@overload
def conv(value: str, extra: int) -> str: ...
def conv(value: object, extra: int) -> object:
    return value


def doc_only(unused_doc: int) -> None:
    """Documented."""


def not_ready(unused_raise: int) -> None:
    """Documented."""
    raise NotImplementedError("later")


def real(unused_real: int) -> int:
    return 1
'''


def vulture_line(path: str, line: int, name: str) -> str:
    return f"{path}:{line}: unused variable '{name}' (100% confidence)"


def line_of(text: str) -> int:
    return next(i for i, row in enumerate(SOURCE.splitlines(), 1) if text in row)


def findings(tmp_path: Path, source: str = SOURCE) -> dict[str, int]:
    (tmp_path / "m.py").write_text(source, encoding="utf-8")
    names = {
        "category_ids": "def flag",
        "job": "def run",
        "extra": "def conv(value: int",
        "unused_doc": "def doc_only",
        "unused_raise": "def not_ready",
        "unused_real": "def real",
    }
    output = "\n".join(
        vulture_line("m.py", line_of(row), n) for n, row in names.items()
    )
    return dict(vulture_unused(output, {"m.py"}, tmp_path))


def test_only_the_real_function_is_reported(tmp_path: Path) -> None:
    assert findings(tmp_path) == {"m.py::unused_real": 1}


def test_unparseable_file_keeps_findings(tmp_path: Path) -> None:
    assert findings(tmp_path, "def broken(:\n") == {
        f"m.py::{n}": 1
        for n in (
            "category_ids",
            "job",
            "extra",
            "unused_doc",
            "unused_raise",
            "unused_real",
        )
    }


def test_without_root_nothing_is_dropped() -> None:
    out = vulture_line("m.py", 6, "category_ids")
    assert vulture_unused(out, {"m.py"}) == {"m.py::category_ids": 1}


def drop(tmp_path: Path, source: str, *reported: tuple[int, str]) -> dict[str, int]:
    (tmp_path / "m.py").write_text(source, encoding="utf-8")
    out = "\n".join(vulture_line("m.py", line, name) for line, name in reported)
    return dict(vulture_unused(out, {"m.py"}, tmp_path))


def test_async_stub(tmp_path: Path) -> None:
    assert drop(tmp_path, "async def f(a): ...\n", (1, "a")) == {}


def test_nested_function_in_real_function_is_judged_alone(tmp_path: Path) -> None:
    source = "def outer():\n    def inner(a): ...\n    def real(b):\n        return 1\n"
    assert drop(tmp_path, source, (2, "a"), (3, "b")) == {"m.py::b": 1}


def test_protocol_spellings(tmp_path: Path) -> None:
    source = (
        "import typing\nimport typing_extensions as te\n"
        "class A(typing.Protocol):\n    def f(self, a):\n        return 1\n"
        "class B(te.Protocol):\n    def f(self, b):\n        return 1\n"
        "class C(typing.Protocol[int]):\n    def f(self, c):\n        return 1\n"
    )
    assert drop(tmp_path, source, (4, "a"), (7, "b"), (10, "c")) == {}


def test_overload_attribute_form(tmp_path: Path) -> None:
    source = "import typing\n@typing.overload\ndef f(a):\n    return 1\n"
    assert drop(tmp_path, source, (3, "a")) == {}


def test_non_parameter_finding_on_stub_line_survives(tmp_path: Path) -> None:
    source = (
        "from typing import Protocol\nclass P(Protocol):\n    def f(self, a): x = 1\n"
    )
    assert drop(tmp_path, source, (3, "a"), (3, "x")) == {"m.py::x": 1}


def test_non_docstring_constant_is_not_a_stub(tmp_path: Path) -> None:
    source = "def f(a):\n    1\n    return 2\n"
    assert drop(tmp_path, source, (1, "a")) == {"m.py::a": 1}
    late = 'def g(b):\n    pass\n    "text"\n    return 1\n'
    assert drop(tmp_path, late, (1, "b")) == {"m.py::b": 1}


def test_a_parameter_the_base_class_fixes_is_no_finding(tmp_path: Path) -> None:
    marked = (
        "class A(Handler):\n    @override\n    def log(self, size):\n        go()\n"
    )
    assert drop(tmp_path, marked, (3, "size")) == {}
    seen = (
        "class A:\n    def run(self, job):\n        go(job)\n"
        "class B(A):\n    def other(self): go()\n"
        "class C(B):\n    def run(self, job, extra=1):\n        go()\n"
    )
    assert drop(tmp_path, seen, (7, "job"), (7, "extra")) == {"m.py::extra": 1}


def test_a_method_that_overrides_nothing_known_is_still_a_finding(
    tmp_path: Path,
) -> None:
    source = "class A(Handler):\n    def log(self, size):\n        go()\n"
    assert drop(tmp_path, source, (2, "size")) == {"m.py::size": 1}
    init = (
        "class A:\n    def __init__(self, a): go(a)\n"
        "class B(A):\n    def __init__(self, a): go()\n"
    )
    assert drop(tmp_path, init, (4, "a")) == {"m.py::a": 1}
