"""The kinds of binding the write rules record, and the shape of a declaration."""

from __future__ import annotations

from typing import Final

NSIMPORT: Final = "nsimport"
FSIMPORT: Final = "fsimport"
ALIAS: Final = "alias"
FSNS: Final = "fsns"
FLOW: Final = "flow"
USE: Final = "use"

OBJECT: Final = "OBJ"


type Span = tuple[int, int]
type Binding = tuple[str, str, str]
type Owned = list[tuple[Span, Binding]]
type ScopedBindings = dict[Span | None, Owned]
type Scopes = list[tuple[Span, str]]
SHADOW: Final = ("local", "", "")
DIRECTIVES: Final = frozenset({"global", "nonlocal"})
LOCAL_KINDS: Final = frozenset({"local", "outer"})
