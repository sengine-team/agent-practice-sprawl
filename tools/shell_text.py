"""Rewrite a shell script so that a C tokenizer keeps every function in it.

A C tokenizer loses its place in a script: ``/*`` and ``//`` start comments, a
``#`` starts a preprocessor line, and an apostrophe in a comment or a heredoc
opens a string that runs to the next one. Each can swallow the functions behind
it. ``c_safe`` blanks those characters and keeps the words, the braces and the
line numbers, so the code still counts as it did. A heredoc is data, often in
another language, and is blanked whole, as a quoted string already hides its text.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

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
LINE: Final = re.compile(r"[^\n]*")
QUOTED: Final = re.compile(r"'[^']*'")
ANSI_START: Final = re.compile(r"(?<!\\)\$'")
ANSI_QUOTED: Final = re.compile(r"'(?:[^'\\]|\\.)*'", re.DOTALL)
LONE_DOT: Final = re.compile(r"\.(?![\w.])")
"""C reads a dot as member access and skips the word after it, a brace included."""
_MISREAD: Final = str.maketrans(dict.fromkeys("'\"`\\#/<>", " "))
"""What a C tokenizer misreads in text that is not shell code."""
_CODE: Final = str.maketrans("/<>`", "    ")
"""The same for one character of shell code; a redirection looks like a template."""


def _blank(text: str) -> str:
    return re.sub(r"[^\n]", " ", text)


class _Script:
    """A reader that moves through one script."""

    def __init__(self, text: str) -> None:
        self.text: str = text
        self.at: int = 0
        self.heredocs: list[tuple[str, bool]] = []

    def pieces(self) -> Iterator[str]:
        while self.at < len(self.text):
            yield self._next()

    def _take(self, end: int) -> str:
        start, self.at = self.at, end
        return self.text[start:end]

    def _next(self) -> str:
        two = self.text[self.at : self.at + 2]
        read = _READERS.get(two, _READERS.get(two[0], _Script._plain))
        return read(self)

    def _plain(self) -> str:
        return self._take(self.at + 1).translate(_CODE)

    def _newline(self) -> str:
        return self._take(self.at + 1) + self._heredoc_bodies()

    def _hash(self) -> str:
        """A comment, unless the ``#`` is inside a word."""
        if self.at and self.text[self.at - 1] not in WORD_BREAK:
            return self._take(self.at + 1)
        return _blank(self._take(self._line_end()))

    def _escape(self) -> str:
        two = self._take(self.at + 2)
        return two if two == "\\\n" else _blank(two)

    def _single_quoted(self) -> str:
        return self._quoted(self._single_end(self.at))

    def _double_quoted(self) -> str:
        return self._quoted(self._double_end(self.at + 1))

    def _count(self) -> str:
        """``$#``, the number of arguments."""
        return self._take(self.at + 2).translate(_MISREAD)

    def _end_of(self, pattern: re.Pattern[str], at: int) -> int:
        found = pattern.match(self.text, at)
        return found.end() if found else len(self.text)

    def _line_end(self) -> int:
        return self._end_of(LINE, self.at)

    def _single_end(self, at: int) -> int:
        """The end of ``'...'``, or of ``$'...'``, where a backslash escapes a quote."""
        ansi = ANSI_START.match(self.text, at - 1)
        return self._end_of(ANSI_QUOTED if ansi else QUOTED, at)

    def _double_end(self, at: int) -> int:
        """The end of a double-quoted string, past the strings in its ``$(...)``."""
        while at < len(self.text):
            if self.text[at] == '"':
                return at + 1
            at = self._past(at)
        return len(self.text)

    def _command_end(self, at: int) -> int:
        """The end of a ``$(...)`` or a ``(...)`` inside one."""
        while at < len(self.text):
            char = self.text[at]
            if char == ")":
                return at + 1
            if char == "'":
                at = self._single_end(at)
            elif char == '"':
                at = self._double_end(at + 1)
            else:
                at = self._command_end(at + 1) if char == "(" else self._past(at)
        return len(self.text)

    def _past(self, at: int) -> int:
        """Past one character of a string, an escape or a whole ``$(...)``."""
        if self.text.startswith("$(", at):
            return self._command_end(at + 2)
        return at + (2 if self.text[at] == "\\" else 1)

    def _quoted(self, end: int) -> str:
        inner = self._take(end)[1:].removesuffix(self.text[end - 1])
        return f'"{inner.translate(_MISREAD)}"'

    def _expansion(self) -> str:
        """``${...}`` with its braces, and with nothing C would misread between them."""
        at, depth = self.at + 2, 1
        while at < len(self.text) and depth:
            char = self.text[at]
            if char == "\\":
                at += 1
            depth += {"{": self.text[at - 1] == "$", "}": -1}.get(char, 0)
            at += 1
        return self._take(min(at, len(self.text))).translate(_MISREAD)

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
                line = self._take(min(self._line_end() + 1, len(self.text)))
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
    "<<": _Script._heredoc_start,
}


def c_safe(script: str) -> str:
    """``script`` with the same lines, words and braces, safe for a C tokenizer."""
    text = "".join(_Script(script).pieces())
    # C joins a definition to the line above it unless a semicolon ends that line.
    text = DEFINITION.sub(lambda m: f"{m[1]};{m[2] or m[3]}()", text)
    return LONE_DOT.sub(" ", SUBSHELL_BODY.sub(r"\1{\2\3}", text))
