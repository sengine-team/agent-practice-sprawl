"""Library search before building: ask package registries what already exists.

This module, with ``fetching`` and ``depsdev`` that it calls, is the only code
in agent-practice-sprawl that talks to the network, and only ``agent-practice-sprawl
library-search`` calls it. The Stop hook and ``check`` never
do. Everything takes an injected ``fetch``, so tests replay recorded responses.

Privacy rules, owner-approved:

- Only the search terms leave the machine, with ``User-Agent:
  agent-practice-sprawl-library-search``. The ``--need`` text, repo names, paths, user
  names and emails never do.
- Terms are 1 to 5 words of ASCII letters, digits and spaces. A word, or the
  whole phrase, that equals (case-insensitively) a folder name under the
  portfolio roots is refused.
- GitHub is queried only when ``github`` is asked for, and never with a token;
  unauthenticated search is rate-limited, and the report says so.
- crates.io gets at most one request a second.

Endpoints, each confirmed against its documentation on 2026-11-24:

- crates.io ``GET /api/v1/crates?q=&per_page=``; policy (user agent, one request
  a second): https://crates.io/policies#crawlers and
  https://crates.io/docs/api
- npm ``GET /-/v1/search?text=&size=``:
  https://github.com/npm/registry/blob/main/docs/REGISTRY-API.md#get-v1search
- ecosyste.ms project search ``GET /api/v1/search?q=&ecosystem=&limit=``. The
  brief named ``/api/v1/packages?q=``, which does not exist; the packages
  service (https://packages.ecosyste.ms/docs/index.html, openapi at
  https://packages.ecosyste.ms/docs/api/v1/openapi.yaml) has no text search.
  The search service does: https://search.ecosyste.ms/openapi.yml
- GitHub ``GET /search/repositories?q=&per_page=``:
  https://docs.github.com/en/rest/search/search#search-repositories
- deps.dev v3, https://docs.deps.dev/api/v3/: the package, version and
  project endpoints that ``depsdev`` lists.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final
from urllib.parse import quote_plus

from agent_practice_sprawl.library_search.depsdev import enrich
from agent_practice_sprawl.library_search.fetching import (
    get_json,
    int_field,
    obj_field,
    objects_field,
)
from agent_practice_sprawl.portfolio.tools.jsonfields import str_field

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from agent_practice_sprawl.library_search.fetching import Fetch
    from agent_practice_sprawl.library_search.search_terms import Source

TOP: Final = 5
"""Candidates kept in the report."""
PER_SOURCE: Final = 5
"""Hits per source that are enriched with deps.dev, in the source's own order."""
_GITHUB_REPO: Final = re.compile(
    r"github\.com[/:]([\w.-]+)/([\w.-]+?)(?:\.git)?(?:[/#?].*)?", re.ASCII
)


@dataclass(frozen=True)
class Candidate:
    """One library a source returned, with whatever deps.dev added."""

    name: str
    url: str
    source: Source
    usage: int = 0
    """Weekly downloads for npm, total downloads for crates, stars for GitHub."""
    license: str = ""
    last_release: str = ""
    scorecard: float | None = None
    maintained: float | None = None
    advisories: int | None = None
    dependents: int | None = None
    project: str = ""
    """deps.dev project id, ``github.com/<owner>/<repo>``, when known."""
    notes: tuple[str, ...] = ()
    """Why a fact is missing, such as a deps.dev request that failed."""


@dataclass(frozen=True)
class Found:
    """What the sources returned: the candidates, and the sources that failed."""

    candidates: tuple[Candidate, ...]
    failed: tuple[str, ...]
    """One ``<source>: <reason>`` per source that gave nothing."""


def _github_project(*urls: str) -> str:
    for url in urls:
        match = _GITHUB_REPO.search(url)
        if match:
            return f"github.com/{match[1]}/{match[2]}"
    return ""


def _crates(body: Mapping[str, object]) -> list[Candidate]:
    return [
        Candidate(
            name=name,
            url=f"https://crates.io/crates/{name}",
            source="crates",
            usage=int_field(item, "downloads"),
            last_release=str_field(item, "updated_at")[:10],
            project=_github_project(str_field(item, "repository")),
        )
        for item in objects_field(body, "crates")
        if (name := str_field(item, "name"))
    ]


def _npm(body: Mapping[str, object]) -> list[Candidate]:
    found: list[Candidate] = []
    for entry in objects_field(body, "objects"):
        package = obj_field(entry, "package")
        links = obj_field(package, "links")
        if name := str_field(package, "name"):
            found.append(
                Candidate(
                    name=name,
                    url=str_field(links, "npm")
                    or f"https://www.npmjs.com/package/{name}",
                    source="npm",
                    usage=int_field(obj_field(entry, "downloads"), "weekly"),
                    license=str_field(package, "license"),
                    last_release=str_field(package, "date")[:10],
                    dependents=int_field(entry, "dependents") or None,
                    project=_github_project(str_field(links, "repository")),
                )
            )
    return found


def _pypi(body: Mapping[str, object]) -> list[Candidate]:
    found: list[Candidate] = []
    for hit in objects_field(body, "hits"):
        public = obj_field(hit, "public")
        packages = [
            p
            for p in objects_field(public, "packages")
            if str_field(p, "ecosystem") == "pypi"
        ]
        if not packages or not (name := str_field(packages[0], "name")):
            continue
        repos = [str_field(r, "url") for r in objects_field(public, "repositories")]
        found.append(
            Candidate(
                name=name,
                url=f"https://pypi.org/project/{name}/",
                source="pypi",
                project=_github_project(*repos),
            )
        )
    return found


def _github(body: Mapping[str, object]) -> list[Candidate]:
    found: list[Candidate] = []
    for item in objects_field(body, "items"):
        full = str_field(item, "full_name")
        if not full:
            continue
        found.append(
            Candidate(
                name=full,
                url=str_field(item, "html_url") or f"https://github.com/{full}",
                source="github",
                usage=int_field(item, "stargazers_count"),
                license=str_field(obj_field(item, "license"), "spdx_id"),
                last_release=str_field(item, "pushed_at")[:10],
                project=f"github.com/{full}",
            )
        )
    return found


_QUERIES: Final[
    dict[Source, tuple[str, Callable[[Mapping[str, object]], list[Candidate]]]]
] = {
    "pypi": (
        "https://search.ecosyste.ms/api/v1/search?q={q}&ecosystem=pypi&limit=10&suggestions=false",
        _pypi,
    ),
    "npm": ("https://registry.npmjs.org/-/v1/search?text={q}&size=10", _npm),
    "crates": ("https://crates.io/api/v1/crates?q={q}&per_page=10", _crates),
    "github": ("https://api.github.com/search/repositories?q={q}&per_page=10", _github),
}


def query_sources(terms: str, ecosystems: Sequence[Source], fetch: Fetch) -> Found:
    """Search each source for ``terms``. A source that fails is listed, not raised."""
    candidates: list[Candidate] = []
    failed: list[str] = []
    for source in ecosystems:
        template, parse = _QUERIES[source]
        try:
            candidates += parse(get_json(fetch, template.format(q=quote_plus(terms))))
        except (OSError, ValueError) as error:
            failed.append(f"{source}: {error}")
    return Found(tuple(candidates), tuple(failed))


def _rank(c: Candidate) -> tuple[bool, float, int]:
    return (c.scorecard is None, -(c.scorecard or 0.0), -c.usage)


def search(terms: str, ecosystems: Sequence[Source], fetch: Fetch) -> Found:
    """Query the sources, enrich the first hits of each, and keep the top 5.

    Ranked by Scorecard overall, then by usage; a candidate without a Scorecard
    ranks after every one with one.
    """
    found = query_sources(terms, ecosystems, fetch)
    picked = [
        c
        for source in ecosystems
        for c in [x for x in found.candidates if x.source == source][:PER_SOURCE]
    ]
    rich = sorted((enrich(c, fetch) for c in picked), key=_rank)
    return Found(tuple(rich[:TOP]), found.failed)
