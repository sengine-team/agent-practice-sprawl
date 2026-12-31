"""Schema coexistence (plan 2026-12-18-public-contract-drift, U3)."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from agent_practice_sprawl.contracts.schema_shapes import Shape, shapes
from agent_practice_sprawl.contracts.schemas import MAX_MESSAGE, coexistence, normalize
from agent_practice_sprawl.readers.astgrep import ASTGREP_ENV, SGCONFIG, run_astgrep
from agent_practice_sprawl.readers.tool_result import ToolResult

if TYPE_CHECKING:
    from agent_practice_sprawl.readers.matches import Match

SAMPLE = Path(__file__).parent.parent / "fixtures" / "schema-sample"
FILES = [
    "api/order.rs",
    "api/models.py",
    "web/order.ts",
    "web/user.tsx",
    "gen/order.ts",
    "tests/status.py",
]
ast_grep_needed = pytest.mark.skipif(
    shutil.which("uvx") is None and not os.environ.get(ASTGREP_ENV),
    reason="uvx is not installed, so ast-grep cannot run",
)


@pytest.fixture(autouse=True)
def _real_astgrep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(ASTGREP_ENV, raising=False)


@dataclass(frozen=True)
class SchemaSource:
    shape: str
    source: str
    generated: tuple[str, ...] = ()
    hand_kept: tuple[str, ...] = ()


@pytest.fixture(scope="module")
def sample() -> list[Match]:
    found = run_astgrep(SAMPLE, FILES, SGCONFIG)
    assert not isinstance(found, ToolResult), found
    return [m for m in found if m.rule.startswith("schema-")]


@ast_grep_needed
def test_rules_read_each_language_with_renames(sample: list[Match]) -> None:
    found = {(s.path, s.name): s for s in shapes(sample, {"tests/status.py"})}
    assert sorted(found) == [
        ("api/models.py", "OrderModel"),
        ("api/models.py", "UserModel"),
        ("api/order.rs", "Order"),
        ("api/order.rs", "Status"),
        ("gen/order.ts", "Order"),
        ("web/order.ts", "OrderSchema"),
        ("web/user.tsx", "userSchema"),
    ]
    assert found["api/order.rs", "Order"] == Shape("Order", "rust", "api/order.rs", ("order_id", "qty"))  # fmt: skip
    assert found["api/order.rs", "Status"].fields == ("Open", "Closed")
    assert found["api/models.py", "OrderModel"].fields == ("order_id", "qty")
    assert found["web/order.ts", "OrderSchema"].fields == ("orderId", "qty", "inner", "extra")  # fmt: skip
    assert found["web/user.tsx", "userSchema"].language == "ts"


@ast_grep_needed
def test_test_modules_are_skipped(sample: list[Match]) -> None:
    every = {s.path for s in shapes(sample, set())}
    assert "tests/status.py" in every
    assert "tests/status.py" not in {s.path for s in shapes(sample, {"tests/status.py"})}  # fmt: skip


def test_normalize_groups_suffixes() -> None:
    names = ["OrderSchema", "Order", "OrderModel", "orderSchema", "OrderInDto", "Model"]
    assert {normalize(n) for n in names} == {"order", "model"}


def shape(name: str, language: str, path: str, *fields: str) -> Shape:
    return Shape(name, language, path, fields)


ORDER = [
    shape("Order", "rust", "api/order.rs", "order_id", "qty"),
    shape("OrderModel", "python", "api/models.py", "orderId", "qty"),
    shape("OrderSchema", "ts", "web/order.ts", "orderId", "qty", "extra"),
]


def test_group_with_no_source_fires() -> None:
    assert coexistence(ORDER, []) == {
        "order: defined in python, rust, ts; name one source": 1
    }


def test_one_language_is_not_a_group() -> None:
    found = [shape("Order", "ts", "a.ts", "x"), shape("OrderSchema", "ts", "b.ts", "y")]
    assert coexistence(found, []) == {}


def test_undeclared_copy_fires() -> None:
    entry = SchemaSource("order", "rust", hand_kept=("python",))
    assert coexistence(ORDER, [entry]) == {
        "order: ts copy at web/order.ts is not declared": 1
    }


def test_hand_kept_copy_with_equal_fields_passes() -> None:
    entry = SchemaSource("order", "rust", hand_kept=("python",))
    assert "order: fields differ" not in " ".join(coexistence(ORDER, [entry]))


def test_hand_kept_copy_with_other_fields_fires() -> None:
    entry = SchemaSource("order", "rust", hand_kept=("python", "ts"))
    assert coexistence(ORDER, [entry]) == {"order: fields differ: none / extra": 1}
    short = [*ORDER[:1], shape("OrderSchema", "ts", "web/order.ts", "orderId")]
    assert coexistence(short, [entry]) == {"order: fields differ: qty / none": 1}


def test_copy_under_generated_path_is_not_compared() -> None:
    entry = SchemaSource("order", "rust", generated=("web/**",), hand_kept=("python",))
    assert coexistence(ORDER, [entry]) == {}


def test_long_field_message_is_cut() -> None:
    wide = [
        shape("Order", "rust", "a.rs", *(f"field_number_{i}" for i in range(40))),
        shape("Order", "python", "b.py"),
    ]
    entry = SchemaSource("order", "rust", hand_kept=("python",))
    (key,) = coexistence(wide, [entry])
    assert len(key) == len("order: ") + MAX_MESSAGE
