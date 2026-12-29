"""What ``agent-practice-sprawl library-search`` may send: the ecosystems and the terms.

Terms are 1 to ``MAX_WORDS`` words of ASCII letters, digits and spaces. A run
of words that equals (case-insensitively) a repo folder name under the
portfolio roots is refused, so no repo name leaves the machine.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final, Literal, get_args

from agent_practice_sprawl.portfolio.tools.repo_config import load_portfolio_config
from agent_practice_sprawl.sidecar import ConfigError

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

Source = Literal["pypi", "npm", "crates", "github"]
SOURCES: Final[tuple[Source, ...]] = get_args(Source)
MAX_WORDS: Final = 5
_TERMS: Final = re.compile(r"[A-Za-z0-9]+(?: [A-Za-z0-9]+)*", re.ASCII)
_SEPARATORS: Final = re.compile(r"[-_ .]+")


class SearchInputError(ConfigError):
    """Bad ``--ecosystems`` or terms; ``agent-practice-sprawl`` prints it and exits 2."""


class TermsError(SearchInputError):
    """Terms the command refuses to send."""


def portfolio_roots(config: Path, given: Sequence[Path] = ()) -> tuple[Path, ...]:
    """The folders whose repo names terms must not match.

    ``given`` (``--roots``) wins; else the roots of ``portfolio.toml``. With
    neither, or with a root that is not a folder, raise ``SearchInputError``:
    the check must never run on nothing.
    """
    if given:
        roots = tuple(given)
    elif config.is_file():
        roots = load_portfolio_config(config).roots
    else:
        raise SearchInputError(
            f"no portfolio roots: {config} does not exist; pass --roots PATH... "
            "so terms can be checked against your repo names"
        )
    for root in roots:
        if not root.is_dir():
            raise SearchInputError(f"portfolio root {root} is not a folder")
    return roots


def repo_names(roots: Iterable[Path]) -> frozenset[str]:
    """Lower-case names of the git repos directly under ``roots``.

    Raises ``SearchInputError`` when there are none, since the check would be empty.
    """
    folders = list(roots)
    names = frozenset(
        child.name.lower()
        for root in folders
        if root.is_dir()
        for child in root.iterdir()
        if child.is_dir() and (child / ".git").exists()
    )
    if not names:
        listed = ", ".join(str(root) for root in folders)
        raise SearchInputError(
            f"no git repos under the portfolio roots ({listed}); "
            "the repo-name check would run on nothing"
        )
    return names


def _spellings(words: Sequence[str]) -> Iterable[tuple[str, str]]:
    """Every run of consecutive words, joined four ways, with the words it used."""
    for start in range(len(words)):
        for end in range(start + 1, len(words) + 1):
            run = words[start:end]
            for joiner in (" ", "-", "_", ""):
                yield joiner.join(run), " ".join(run)


def validate_terms(terms: str, private: Iterable[str]) -> str:
    """Return ``terms`` when they are safe to send, else raise ``TermsError``.

    Refused when any run of consecutive words, joined by a space, ``-``, ``_``
    or nothing, equals (case-insensitively) a name in ``private``.
    """
    if not _TERMS.fullmatch(terms) or len(terms.split()) > MAX_WORDS:
        raise TermsError(
            f"terms must be 1 to {MAX_WORDS} words of ASCII letters, digits and "
            "single spaces, with no / @ or ."
        )
    names = {n for name in private for n in (name, _SEPARATORS.sub("", name))}
    for spelling, used in _spellings(terms.lower().split()):
        if spelling in names:
            raise TermsError(
                f"the words {used!r} match a repo name under the portfolio roots; "
                "choose another generic word"
            )
    return terms


def _source(name: str) -> Source:
    for known in SOURCES:
        if known == name:
            return known
    raise SearchInputError(
        f"unknown ecosystem {name!r}; choose from {', '.join(SOURCES)}"
    )


def parse_ecosystems(value: str) -> list[Source]:
    """Split ``pypi,npm,...`` into known sources, in the order given, once each."""
    chosen: list[Source] = []
    for part in value.split(","):
        source = _source(part.strip().lower())
        if source not in chosen:
            chosen.append(source)
    return chosen
