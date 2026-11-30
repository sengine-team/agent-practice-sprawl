"""The generated and vendored globs ``init`` proposes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.files import matches

if TYPE_CHECKING:
    from collections.abc import Sequence

ANYWHERE: Final = ("**/generated/**", "**/*_pb2.py", "**/*_pb2_grpc.py")
ROOTED: Final = ("dist/**", "build/**", "docs/**/templates/**")
MOCKUPS: Final = ("design_handoff", "mockup", "mock-ups", "mocks")
GENERATED: Final = (*ANYWHERE, *ROOTED, *(f"docs/**/*{n}*/**" for n in MOCKUPS))
VENDOR: Final = ("node_modules/**", "vendor/**", "third_party/**")


def _found(candidates: Sequence[str], files: Sequence[str]) -> tuple[str, ...]:
    return tuple(g for g in candidates if any(matches(f, (g,)) for f in files))


class Excluded(NamedTuple):
    generated: tuple[str, ...]
    vendor: tuple[str, ...]


def propose_excluded(files: Sequence[str]) -> Excluded:
    """Return the generated and vendor globs that match at least one file."""
    return Excluded(_found(GENERATED, files), _found(VENDOR, files))
