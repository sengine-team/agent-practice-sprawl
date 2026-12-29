"""Write each kind of result as snapshot JSON."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent_practice_sprawl.portfolio.deps.osv import Advisory
    from agent_practice_sprawl.portfolio.deps.packages import Candidate
    from agent_practice_sprawl.portfolio.deps.supply import CopiedScan
    from agent_practice_sprawl.portfolio.reuse.clones import CloneGroup
    from agent_practice_sprawl.portfolio.reuse.helper_groups import HelperGroup
    from agent_practice_sprawl.portfolio.reuse.helper_scan import Unavailable
    from agent_practice_sprawl.portfolio.reuse.links import Link, Unresolved
    from agent_practice_sprawl.portfolio.tools.repos import Repo
    from agent_practice_sprawl.portfolio.tools.splits import SplitCandidate

type Json = dict[str, object]


def repo_json(name: str, repo: Repo) -> Json:
    return {
        "id": name,
        "name": name,
        "path": str(repo.path),
        "root_commit": repo.root_commit,
        "clones": repo.clones,
        "head": repo.head,
        "last_commit": repo.last_commit,
        "mid_rebase": repo.mid_rebase,
        "languages": sorted(repo.languages),
        "toolchains": sorted(repo.toolchains),
    }


def unavailable_json(item: Unavailable) -> Json:
    return {"repo": item.repo, "tool": item.tool, "error": item.error}


def clone_json(group: CloneGroup, drifted: bool, untouched: bool) -> Json:
    return {
        "id": group.id,
        "repos": sorted({member[0] for member in group.members}),
        "members": [list(member) for member in group.members],
        "lines": group.lines,
        "fragments": group.fragments,
        "drift": drifted,
        "stale": untouched,
    }


def helper_json(group: HelperGroup) -> Json:
    ident = (
        f"purpose:{group.key}"
        if group.kind == "purpose"
        else f"name:{group.label}:{group.key}"
    )
    return {
        "id": ident,
        "kind": group.kind,
        "key": group.key,
        "label": group.label,
        "repos": list(group.repos),
        "members": [[d.repo, d.path, d.line, d.name] for d in group.members],
        "purposes": list(group.purposes),
    }


def package_json(repo: str, candidate: Candidate) -> Json:
    return {
        "id": f"{repo}:{candidate.module}",
        "repo": repo,
        "module": candidate.module,
        "instability": candidate.instability,
        "consumers": [[name, value] for name, value in candidate.consumers],
        "tests": list(candidate.tests),
    }


def split_json(repo: str, split: SplitCandidate) -> Json:
    first, second = sorted(split.groups)
    return {
        "id": f"{repo}:{first}|{second}",
        "repo": repo,
        "groups": [first, second],
        "share": split.share,
        "commits_a": split.commits_a,
        "commits_b": split.commits_b,
        "divergences": list(split.divergences),
        "shared_deps": split.shared_deps,
    }


def link_json(link: Link) -> Json:
    return {
        "id": f"{link.repo}:{link.path}:{link.line}:{link.into}",
        "repo": link.repo,
        "path": link.path,
        "line": link.line,
        "kind": link.kind,
        "target": link.target,
        "into": link.into,
        "outside": link.outside,
    }


def unresolved_json(item: Unresolved) -> Json:
    return {
        "repo": item.repo,
        "path": item.path,
        "line": item.line,
        "expression": item.expression,
    }


def copied_json(repo: str, found: CopiedScan) -> Json:
    return {
        "id": repo,
        "repo": repo,
        "files": [[f.path, list(f.holders), list(f.licenses)] for f in found.files],
        "unreadable": found.unreadable,
    }


def advisories_json(repo: str, found: list[Advisory]) -> Json:
    return {
        "id": repo,
        "repo": repo,
        "advisories": [
            [a.ecosystem, a.package, a.version, a.ident, a.summary, a.source]
            for a in found
        ],
    }
