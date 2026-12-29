"""deps.dev facts for a library-search candidate: license, advisories, Scorecard.

deps.dev v3, https://docs.deps.dev/api/v3/: ``GET /v3/systems/{system}/packages/{name}``
(default version), ``.../versions/{version}`` (``licenses``, ``advisoryKeys``,
``relatedProjects``) and ``GET /v3/projects/{id}`` (``scorecard.overallScore``,
the ``Maintained`` check).
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Final
from urllib.parse import quote

from agent_practice_sprawl.jsonshape import is_list
from agent_practice_sprawl.library_search.fetching import (
    get_json,
    obj_field,
    objects_field,
)
from agent_practice_sprawl.portfolio.tools.jsonfields import str_field

if TYPE_CHECKING:
    from agent_practice_sprawl.library_search.fetching import Fetch
    from agent_practice_sprawl.library_search.library_search import Candidate

DEPS: Final = "https://api.deps.dev/v3/"
SYSTEMS: Final = {"pypi": "pypi", "npm": "npm", "crates": "cargo"}
"""Source to deps.dev system."""


def _safe(name: str) -> str:
    return quote(name, safe="")


def _version_facts(c: Candidate, system: str, fetch: Fetch) -> Candidate:
    package = f"{DEPS}systems/{system}/packages/{_safe(c.name)}"
    try:
        versions = objects_field(get_json(fetch, package), "versions")
        default = next((v for v in versions if v.get("isDefault") is True), None)
        if default is None:
            raise ValueError("no default version")
        key = str_field(obj_field(default, "versionKey"), "version")
        data = get_json(fetch, f"{package}/versions/{_safe(key)}")
    except (OSError, ValueError) as error:
        return replace(c, notes=(*c.notes, f"deps.dev version: {error}"))
    raw = data.get("licenses")
    licenses = [x for x in raw if isinstance(x, str)] if is_list(raw) else []
    repos = [
        str_field(obj_field(p, "projectKey"), "id")
        for p in objects_field(data, "relatedProjects")
        if str_field(p, "relationType") == "SOURCE_REPO"
    ]
    return replace(
        c,
        license="; ".join(licenses) or c.license,
        advisories=len(objects_field(data, "advisoryKeys")),
        last_release=str_field(default, "publishedAt")[:10] or c.last_release,
        project=next((r for r in repos if r), c.project),
    )


def _project_facts(c: Candidate, fetch: Fetch) -> Candidate:
    if not c.project:
        return c
    try:
        data = get_json(fetch, f"{DEPS}projects/{_safe(c.project)}")
    except (OSError, ValueError) as error:
        return replace(c, notes=(*c.notes, f"deps.dev project: {error}"))
    card = obj_field(data, "scorecard")
    overall = card.get("overallScore")
    maintained = next(
        (
            x.get("score")
            for x in objects_field(card, "checks")
            if x.get("name") == "Maintained"
        ),
        None,
    )
    return replace(
        c,
        license=c.license or str_field(data, "license"),
        scorecard=float(overall) if isinstance(overall, (int, float)) else None,
        maintained=float(maintained) if isinstance(maintained, (int, float)) else None,
    )


def enrich(c: Candidate, fetch: Fetch) -> Candidate:
    """Add license, advisories, last release and Scorecard from deps.dev.

    A request that fails leaves that fact empty and adds a note to the candidate.
    """
    system = SYSTEMS.get(c.source)
    with_version = _version_facts(c, system, fetch) if system else c
    return _project_facts(with_version, fetch)
