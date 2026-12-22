"""New module names at head: a new name counts, a split or a rename does not."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agent_practice_sprawl.config import parse_config
from agent_practice_sprawl.planfit.measure import new_modules
from planfit_repo import module

if TYPE_CHECKING:
    from collections.abc import Sequence

TESTS = module("tests", "", '"tests/**"')


def _new(base_toml: str, head_toml: str, base: Sequence[str], head: Sequence[str]) -> tuple[str, ...]:  # fmt: skip
    return new_modules(parse_config(base_toml), parse_config(head_toml), base, head)


def test_new_name_with_new_files_counts_even_under_a_catch_all() -> None:
    base = module("app", '"src/**"') + TESTS
    head = module("fit", '"src/fit/**"') + module("app", '"src/**"') + TESTS
    files = ["src/a.py"]
    assert _new(base, head, files, [*files, "src/fit/x.py"]) == ("fit",)


def test_split_of_one_module_is_not_new() -> None:
    base = module("app", '"src/**"') + TESTS
    head = module("fit", '"src/fit/**"') + module("app", '"src/**"') + TESTS
    files = ["src/a.py", "src/fit/x.py"]
    assert _new(base, head, files, files) == ()


def test_rename_is_neither_new_nor_removed() -> None:
    base = module("old", '"src/**"') + TESTS
    head = module("new", '"src/**"') + TESTS
    assert _new(base, head, ["src/a.py"], ["src/a.py"]) == ()


def test_name_merging_files_of_two_modules_counts() -> None:
    base = module("a", '"src/a/**"') + module("b", '"src/b/**"') + TESTS
    head = module("ab", '"src/**"') + TESTS
    files = ["src/a/x.py", "src/b/y.py"]
    assert _new(base, head, files, files) == ("ab",)


def test_new_test_module_with_new_files_counts() -> None:
    base = module("app", '"src/**"') + TESTS
    head = module("app", '"src/**"') + module("tests.fit", "", '"tests/fit/**"') + TESTS
    assert _new(base, head, [], ["tests/fit/test_x.py"]) == ("tests.fit",)
