"""Run lizard with two faults of 1.26.1 repaired, taking lizard's own arguments.

Run it from the repo root under ``uv run --no-project --with lizard==1.26.1
python``. The arguments, the output and the exit code are lizard's.

- The ``-ENS`` extension keeps its open structures from one file to the next, so
  a file could inherit nesting from the file read before it. Here every file gets
  an extension of its own.
- Lizard has no shell reader and reads a script as C, where ``/*``, ``//``, ``#``
  and a lone apostrophe hide code, up to whole functions. Here a script goes
  through ``shell_text`` first.

This script imports lizard, which the gate environment does not have, so it
lives outside ``scripts/``.
"""

from __future__ import annotations

import re
import sys
from typing import TYPE_CHECKING, Final

import lizard
from lizard_core import file_analyzer
from lizard_ext.lizardns import LizardExtension
from lizard_languages import CLikeReader, get_reader_for
from shell_text import c_safe

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from typing import override
else:

    def override(method):
        """``typing.override`` came in Python 3.12, and this runs on 3.9 too."""
        return method


SHELL_SUFFIXES: Final = (".sh", ".bash")
SHEBANG: Final = re.compile(r"#!.*\b(?:bash|dash|ash|sh)\b")
_count_nesting: Final = LizardExtension.__call__


def nesting_per_file(
    _: LizardExtension, tokens: Iterator[str], reader: object = None
) -> Iterator[str]:
    """Count one file's nesting with an extension started for that file."""
    return _count_nesting(LizardExtension(), tokens, reader)


class ShellReader(CLikeReader):
    """Lizard's C reader over a script made safe for it."""

    @staticmethod
    @override
    def generate_tokens(
        source_code: str,
        addition: str = "",
        token_class: Callable[[re.Match[str]], str] | None = None,
    ) -> Iterator[str]:
        return CLikeReader.generate_tokens(c_safe(source_code), addition, token_class)


class UnknownReader(CLikeReader):
    """For a name lizard does not know: a script when it has a shell ``#!`` line, else C."""

    @staticmethod
    @override
    def generate_tokens(
        source_code: str,
        addition: str = "",
        token_class: Callable[[re.Match[str]], str] | None = None,
    ) -> Iterator[str]:
        reader = ShellReader if SHEBANG.match(source_code) else CLikeReader
        return reader.generate_tokens(source_code, addition, token_class)


def reader_for(filename: str) -> type[object]:
    if filename.lower().endswith(SHELL_SUFFIXES):
        return ShellReader
    return get_reader_for(filename) or UnknownReader


if __name__ == "__main__":
    LizardExtension.__call__ = nesting_per_file
    file_analyzer.get_reader_for = reader_for
    sys.exit(lizard.main())
