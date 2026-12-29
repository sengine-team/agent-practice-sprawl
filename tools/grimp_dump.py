"""Print the import graph between a repo's Python files as JSON.

Run it from the repo root under ``uv run --no-project --with grimp==3.20
python``. Each ``--package SOURCE_ROOT NAME`` names a top-level package and the
source root that holds it, relative to the current directory. The output is
``{"edges": [[importer_path, imported_path], ...]}`` with repo-relative POSIX
paths. Imports of modules outside these packages are left out.

Every source root goes on ``sys.path`` at once and grimp builds one graph of
all the packages. That way an import from a package under one root into a
package under another root is found, as it is when the code runs with both
roots on its path. A name given under two different roots would make the
graph ambiguous, so it is left out with a note on stderr; agent-practice-sprawl's
graph.py already drops such names before it calls this script. A name the
interpreter would import from somewhere else, such as a standard library
module that shadows the package, is left out with a note too: grimp would
read the wrong module or fail on the whole graph.

This script imports grimp, which the gate environment does not have, so it
lives outside ``scripts/``.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path, PurePosixPath

import grimp


def _parse(argv: list[str]) -> list[tuple[str, str]]:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--package",
        nargs=2,
        action="append",
        metavar=("SOURCE_ROOT", "NAME"),
        required=True,
    )
    args = parser.parse_args(argv)
    packages: list[list[str]] = args.package
    return [(root, name) for root, name in packages]


def _module_path(module: str, roots: dict[str, str]) -> str | None:
    """Return the repo-relative file of ``module``, or None when it has none."""
    parts = module.split(".")
    root = roots.get(parts[0])
    if root is None:
        return None
    base = PurePosixPath(root, *parts)
    for candidate in (base / "__init__.py", base.with_suffix(".py")):
        if Path(candidate).is_file():
            return candidate.as_posix()
    return None


def _resolves_under(name: str, root: str) -> bool:
    """True when importing ``name`` would load the package under ``root``."""
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return False
    if spec is None or spec.origin is None:
        return False
    package = (Path(root) / name).resolve()
    return Path(spec.origin).resolve().is_relative_to(package)


def _skip(name: str, why: str) -> None:
    sys.stderr.write(f"skipped {name}: {why}\n")


def _single_roots(packages: list[tuple[str, str]]) -> dict[str, str]:
    """Each package name with its source root; one given under two roots is left out."""
    roots_of: dict[str, set[str]] = {}
    for root, name in packages:
        roots_of.setdefault(name, set()).add(root)
    roots: dict[str, str] = {}
    for name, where in roots_of.items():
        if len(where) == 1:
            roots[name] = next(iter(where))
        else:
            _skip(name, f"under {', '.join(sorted(where))}")
    return roots


def _edges(roots: dict[str, str]) -> set[tuple[str, str]]:
    """The imports between files of the packages in ``roots``."""
    names = list(roots)
    graph = grimp.build_graph(*names, include_external_packages=False, cache_dir=None)
    edges: set[tuple[str, str]] = set()
    for importer in graph.modules:
        importer_path = _module_path(importer, roots)
        if importer_path is None:
            continue
        for imported in graph.find_modules_directly_imported_by(importer):
            imported_path = _module_path(imported, roots)
            if imported_path is not None and imported_path != importer_path:
                edges.add((importer_path, imported_path))
    return edges


def main(argv: list[str]) -> int:
    roots = _single_roots(_parse(argv))
    for root in dict.fromkeys(roots.values()):
        sys.path.insert(0, str(Path(root).resolve()))
    for name, root in list(roots.items()):
        if not _resolves_under(name, root):
            _skip(name, f"imports from outside {root}")
            del roots[name]
    if roots:
        json.dump({"edges": sorted(_edges(roots))}, sys.stdout, indent=2)
    else:
        json.dump({"edges": []}, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
