"""Rewrite a shell script so that a C tokenizer keeps every function in it.

A C tokenizer loses its place in a script: ``/*`` and ``//`` start comments, a
``#`` starts a preprocessor line, and an apostrophe in a comment or a heredoc
opens a string that runs to the next one. Each can swallow the functions behind
it. ``c_safe`` blanks those characters and keeps the words, the braces and the
line numbers, so the code still counts as it did. A heredoc is data, often in
another language, and is blanked whole, as a quoted string already hides its text.

It also changes what C counts as a branch and shell does not: a ``?`` outside
arithmetic, an operator inside ``${...}``, and a word such as ``for`` that is an
argument or part of a name.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

from shell_ends import (
    command_end,
    double_quote_end,
    end_of,
    line_end,
    single_quote_end,
)
from shell_words import WORD, plain

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

HEREDOC: Final = re.compile(r"<<(-?)[ \t]*(\\?[\w.-]+|'[^'\n]*'|\"[^\"\n]*\")")
WORD_BREAK: Final = " \t\n;&|()"
DEFINITION: Final = re.compile(
    r"^([ \t]*)(?:function[ \t]+([\w:.-]+)(?:[ \t]*\([ \t]*\))?|([\w:.-]+)[ \t]*\([ \t]*\))(?=\s*[{(])",
    re.MULTILINE,
)
"""``name()``, ``function name`` or both, at the start of a line."""
SUBSHELL_BODY: Final = re.compile(
    r"^([ \t]*;[\w:.-]+\(\)\s*)\((.*?)^([ \t]*)\)", re.MULTILINE | re.DOTALL
)
"""A function whose body is ``( ... )``, closed by a parenthesis on a line of its own."""
LONE_DOT: Final = re.compile(r"\.(?![\w.])")
"""C reads a dot as member access and skips the word after it, a brace included."""
_MISREAD: Final = str.maketrans(dict.fromkeys("'\"`\\#/<>", " "))
"""What a C tokenizer misreads in text that is not shell code."""
_CODE: Final = str.maketrans("/<>`=", "    -")
"""The same for one character of shell code.

A redirection looks like a template, and ``a && b=1`` like an rvalue reference,
for which lizard takes a branch away.
"""
_VALUE: Final = re.compile(r"[^\n{}$]")
"""The text of a ``${...}``, which is data; its braces and line ends stay."""


def _blank(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


class _Script:
    """A reader that moves through one script."""

    def __init__(self, text: str) -> None:
        self.text: str = text
        self.at: int = 0
        self.heredocs: list[tuple[str, bool]] = []
        self.arithmetic: int = 0
        """Where the ``((...))`` around the reader ends."""
        self.names: list[range] = [range(*m.span()) for m in DEFINITION.finditer(text)]

    def pieces(self) -> Iterator[str]:
        while self.at < len(self.text):
            yield self._next()

    def _take(self, end: int) -> str:
        start, self.at = self.at, end
        return self.text[start:end]

    def _next(self) -> str:
        two = self.text[self.at : self.at + 2]
        if WORD.match(two):
            return self._word()
        read = _READERS.get(two, _READERS.get(two[0], _Script._plain))
        return read(self)

    def _plain(self) -> str:
        return self._take(self.at + 1).translate(_CODE)

    def _word(self) -> str:
        """A word. The name in a function definition stays as it is."""
        start = self.at
        word = self._take(end_of(WORD, self.text, start))
        if any(start in name for name in self.names):
            return word
        return plain(self.text, start, self.at)

    def _question(self) -> str:
        """A ternary inside ``((...))``, else one character of a pattern."""
        return "?" if self._take(self.at + 1) and self.at <= self.arithmetic else "_"

    def _status(self) -> str:
        """``$?``, the status of the last command."""
        self.at += 2
        return "$_"

    def _double_paren(self) -> str:
        """``((...))``, unless it is one subshell at the start of another."""
        end = command_end(self.text, self.at + 2)
        if self.text.startswith(")", end):
            self.arithmetic = max(self.arithmetic, end)
        return self._take(self.at + 1)

    def _newline(self) -> str:
        return self._take(self.at + 1) + self._heredoc_bodies()

    def _hash(self) -> str:
        """A comment, unless the ``#`` is inside a word such as ``10#$n``."""
        if self.at and self.text[self.at - 1] not in WORD_BREAK:
            self.at += 1
            return "_"
        return _blank(self._take(line_end(self.text, self.at)))

    def _escape(self) -> str:
        two = self._take(self.at + 2)
        return two if two == "\\\n" else _blank(two)

    def _single_quoted(self) -> str:
        return self._quoted(single_quote_end(self.text, self.at))

    def _double_quoted(self) -> str:
        return self._quoted(double_quote_end(self.text, self.at + 1))

    def _count(self) -> str:
        """``$#``, the number of arguments."""
        return self._take(self.at + 2).translate(_MISREAD)

    def _quoted(self, end: int) -> str:
        inner = self._take(end)[1:].removesuffix(self.text[end - 1])
        return f'"{inner.translate(_MISREAD)}"'

    def _expansion(self) -> str:
        """``${...}`` with its braces, and with only the code of its ``$(...)``."""
        at, depth = self.at + 2, 1
        while at < len(self.text) and depth:
            char = self.text[at]
            if char == "\\":
                at += 1
            depth += {"{": self.text[at - 1] == "$", "}": -1}.get(char, 0)
            at += 1
        end = min(at, len(self.text))
        value = ""
        while (code := self.text.find("$(", self.at, end)) >= 0:
            value += _VALUE.sub("_", self._take(code))
            value += c_code(self._take(min(command_end(self.text, code + 2), end)))
        return value + _VALUE.sub("_", self._take(end))

    def _heredoc_start(self) -> str:
        found = HEREDOC.match(self.text, self.at)
        line = self.text[self.text.rfind("\n", 0, self.at) + 1 : self.at]
        shift = line.count("((") > line.count("))")
        if found is None or shift or self.text.startswith("<<<", self.at):
            return self._take(self.at + 3).translate(_CODE)
        self.heredocs.append((found[2].strip("'\"\\"), bool(found[1])))
        return self._take(found.end()).translate(_MISREAD)

    def _heredoc_bodies(self) -> str:
        """The bodies the line just read has opened, each with its closing word."""
        body = ""
        for word, tabs in self.heredocs:
            while self.at < len(self.text):
                line = self._take(min(line_end(self.text, self.at) + 1, len(self.text)))
                bare = line.rstrip("\n")
                body += _blank(line)
                if (bare.lstrip("\t") if tabs else bare) == word:
                    break
        self.heredocs.clear()
        return body


_READERS: Final[dict[str, Callable[[_Script], str]]] = {
    "\n": _Script._newline,
    "#": _Script._hash,
    "\\": _Script._escape,
    "'": _Script._single_quoted,
    '"': _Script._double_quoted,
    "${": _Script._expansion,
    "$#": _Script._count,
    "$?": _Script._status,
    "?": _Script._question,
    "((": _Script._double_paren,
    "<<": _Script._heredoc_start,
}


def c_code(script: str) -> str:
    return "".join(_Script(script).pieces())


def c_safe(script: str) -> str:
    """``script`` with the same lines, words and braces, safe for a C tokenizer."""
    text = c_code(script)
    # C joins a definition to the line above it unless a semicolon ends that line.
    text = DEFINITION.sub(lambda m: f"{m[1]};{m[2] or m[3]}()", text)
    return LONE_DOT.sub(" ", SUBSHELL_BODY.sub(r"\1{\2\3}", text))
