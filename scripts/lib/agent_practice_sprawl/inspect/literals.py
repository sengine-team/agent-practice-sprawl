"""Section ``arch-repeated-literal``: one decision written as a literal in many files.

The ``arch-literal-*`` and ``arch-envvar-*`` rules (``rules/architecture/literals.yml``)
cut out string literals and environment-variable reads. This module keeps only
the values shaped like a decision, so ``"utf-8"``, ``"\\n"``, ``"GET"`` and
numbers are never grouped:

- a path under a known root (``/tmp``, ``/var``, ``/run``, ``/etc``, ``/usr``,
  ``/opt``, ``/home``, ``/dev``, ``/proc``, ``/mnt``, ``~/``) or with three or
  more segments, so ``/health``, ``/loop`` and ``/api/x`` are not paths here;
  globs (``*``, ``[``, ``?``), parameters (``/users/:id``) and regex tails
  are not paths either;
- a socket name ending ``.sock``;
- a port (``:8080``, ``localhost:8080``, ``10.0.0.1:80``; the host is
  ``localhost``, an IPv4 address or empty) or a URL on ``localhost``,
  ``127.0.0.1`` or ``0.0.0.0``;
- an ``UPPER_SNAKE`` name read through ``os.environ``, ``os.getenv``,
  ``process.env``, ``std::env::var`` or ``getenv``.

Rules for the count:

- The unit is the source file, not a ``agent-practice-sprawl.toml`` module (Ruling 3b-J):
  modules are coarse, so counting them found nothing. A literal repeated
  inside one module also counts.
- Paths, sockets, ports and URLs are counted across all languages: each copy has to
  change with the others, whatever language it is in.
- An environment variable's name is set outside the code, so one read per
  language is no copy. Its files are counted per language, TypeScript and
  JavaScript as one: a name in two Python files and a Rust file counts 2.
- Docstrings and comments are never captured. Route paths (decorator or
  route-call arguments such as ``@app.get("/x")`` or ``app.get("/x", ...)``)
  are skipped by the rules. A Python f-string or a JavaScript template string
  with an interpolation is ignored whole, even if its prefix is path-shaped.
  A string holding ``{`` or ``}`` is not a path, which skips Rust format
  strings. A Rust raw string (``r#"/run/x.sock"#``) is captured.
- ``[architecture] literal_allowlist`` lists values that may repeat.
- Test files are left out by the caller; the identity is ``literal::<value>``
  and the value is the number of files.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.baseline import ID_SEP
from agent_practice_sprawl.inspect.architecture import REPEATED_LITERAL

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.readers.matches import Match

LITERAL_PREFIX: Final = "arch-literal-"
ENVVAR_PREFIX: Final = "arch-envvar-"
LITERAL: Final = "literal"
_SCRIPT_LANGUAGES: Final = frozenset({"ts", "tsx", "javascript"})
_QUOTED: Final = re.compile(r"""^[A-Za-z]{0,2}("{3}|'{3}|"|'|`)(.*)\1$""", re.DOTALL)
_RAW_RUST: Final = re.compile(r'^r(#*)"(.*)"\1$', re.DOTALL)
_PATH: Final = re.compile(r"^(?:/|~/)[\w.@+-][^\s{}$\\()^|<>\"'`*\[\]?]+$")
_ROOT: Final = re.compile(
    r"^(?:~/|/(?:tmp|var|run|etc|usr|opt|home|dev|proc|mnt)(?:/|$))"
)
_PARAM: Final = re.compile(r"/:\w")
_SOCKET: Final = re.compile(r"^[\w./~-]+\.sock$")
_HOST: Final = r"(?:localhost|\d{1,3}(?:\.\d{1,3}){3})"
_PORT: Final = re.compile(rf"^(?:{_HOST})?:\d{{2,5}}$")
_URL: Final = re.compile(
    r"^https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0)(?::\d+)?(?:/\S*)?$"
)
_ENV_NAME: Final = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$")


def _unquote(text: str) -> str | None:
    """The text between the quotes, else ``None`` for a non-literal."""
    raw = _RAW_RUST.match(text.strip())
    if raw:
        return raw.group(2)
    found = _QUOTED.match(text.strip())
    return found.group(2) if found else None


def _is_path(value: str) -> bool:
    """A path with a known root or three or more segments, no glob or parameter."""
    if _PARAM.search(value) or not _PATH.match(value):
        return False
    return bool(_ROOT.match(value)) or value.count("/") >= 3


def _shaped(value: str) -> bool:
    """True for a path, socket, port or localhost URL."""
    if value.startswith("//"):
        return False
    return _is_path(value) or any(p.match(value) for p in (_SOCKET, _PORT, _URL))


def literal_value(match: Match) -> str | None:
    """The decision-shaped value of one match, else ``None``."""
    if match.rule.startswith(LITERAL_PREFIX):
        text = _unquote(match.captures.get("LIT", ""))
        return text if text is not None and _shaped(text) else None
    if match.rule.startswith(ENVVAR_PREFIX):
        raw = match.captures.get("NAME", "")
        name = _unquote(raw) if raw[:1] in "\"'" else raw
        return name if name and _ENV_NAME.match(name) and len(name) > 1 else None
    return None


def _sharers(rule: str) -> str:
    """Which files a match can repeat: every language's, or its own for a variable."""
    if not rule.startswith(ENVVAR_PREFIX):
        return ""
    language = rule.removeprefix(ENVVAR_PREFIX).partition("-")[0]
    return "script" if language in _SCRIPT_LANGUAGES else language


def repeated_literals(matches: Sequence[Match], cfg: Config) -> dict[str, list[str]]:
    """Map each value used in two or more files that could share it to those files.

    Values in ``[architecture] literal_allowlist`` are left out.
    """
    used: dict[tuple[str, str], set[str]] = defaultdict(set)
    for match in matches:
        value = literal_value(match)
        if value is not None:
            used[value, _sharers(match.rule)].add(match.path)
    allowed = set(cfg.architecture.literal_allowlist)
    repeated: dict[str, list[str]] = defaultdict(list)
    for (value, _), files in sorted(used.items()):
        if len(files) >= 2 and value not in allowed:
            repeated[value] += files
    return {value: sorted(files) for value, files in repeated.items()}


def literal_counts(
    matches: Sequence[Match], cfg: Config, sources: Collection[str]
) -> dict[str, dict[str, int]]:
    """Section ``arch-repeated-literal``: ``literal::<value>`` -> file count.

    Only the source files in ``sources`` are read.
    """
    own = [m for m in matches if m.path in sources]
    repeated = repeated_literals(own, cfg)
    return {
        REPEATED_LITERAL: {
            f"{LITERAL}{ID_SEP}{value}": len(files) for value, files in repeated.items()
        }
    }


def literal_detail(section: str, ident: str, value: int, was: str) -> str | None:
    """The finding detail for the section, else ``None``."""
    if section != REPEATED_LITERAL:
        return None
    return (
        f"{ident.removeprefix(LITERAL + ID_SEP)} is written in {value} files "
        f"(baseline {was}); name it once and import it, or list it in "
        "[architecture] literal_allowlist"
    )
