"""Parse one surface charter and resolve the reading order a module names."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal

from agent_practice_sprawl.decisions.front_matter import parse_front_matter

if TYPE_CHECKING:
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.decisions.front_matter import FrontMatter

FIXED_KEYS: Final = ("surface", "parent", "applies_to", "reference", "enforced_by")
StepKind = Literal["module", "layer", "surface", "app"]


class CharterError(ValueError):
    """A surface charter is missing, unreadable, or lacks a required key."""


@dataclass(frozen=True)
class SurfaceCharter:
    path: str
    surface: str
    parent: str
    applies_to: tuple[str, ...]
    reference: str
    enforced_by: tuple[str, ...]


@dataclass(frozen=True)
class ReadingStep:
    kind: StepKind
    name: str
    path: str = ""


def _values(front: FrontMatter, key: str) -> tuple[str, ...]:
    if key in front.lists:
        return front.lists[key]
    scalar = front.fields.get(key, "")
    return (scalar,) if scalar else ()


def _repo_relative(path: str, where: str) -> str:
    posix = path.replace("\\", "/")
    if not posix or posix.startswith("/") or ".." in Path(posix).parts:
        raise CharterError(f"{where}: parent must be a repo-relative path")
    return posix


def read_charter(path: Path) -> SurfaceCharter:
    """Read the five fixed front-matter keys from one charter file."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CharterError(f"{path}: cannot read charter") from exc
    front = parse_front_matter(text)
    if front is None:
        raise CharterError(f"{path}: missing front matter between --- lines")
    missing = [
        key for key in FIXED_KEYS if key not in front.fields and key not in front.lists
    ]
    if missing:
        raise CharterError(f"{path}: missing {', '.join(missing)}")
    applies = _values(front, "applies_to")
    enforced = _values(front, "enforced_by")
    if not applies:
        raise CharterError(f"{path}: applies_to is empty")
    if not enforced:
        raise CharterError(f"{path}: enforced_by is empty")
    surface = front.fields.get("surface", "")
    reference = front.fields.get("reference", "")
    if not surface:
        raise CharterError(f"{path}: surface is empty")
    if not reference:
        raise CharterError(f"{path}: reference is empty")
    return SurfaceCharter(
        path=path.as_posix(),
        surface=surface,
        parent=_repo_relative(front.fields.get("parent", ""), str(path))
        if front.fields.get("parent", "")
        else "",
        applies_to=applies,
        reference=reference,
        enforced_by=enforced,
    )


def reading_order(cfg: Config, module_name: str, root: Path) -> tuple[ReadingStep, ...]:
    """Return module, then layer, then surface charter, then app charter, and stop."""
    modules = {module.name: module for module in cfg.modules}
    module = modules.get(module_name)
    if module is None:
        raise CharterError(f"no module named {module_name}")
    steps = [ReadingStep("module", module.name)]
    if module.layer:
        steps.append(ReadingStep("layer", module.layer))
    parent = module.parent or ""
    if not parent:
        return tuple(steps)
    parent = _repo_relative(parent, module.name)
    surface = read_charter(root / parent)
    steps.append(ReadingStep("surface", surface.surface, parent))
    if surface.parent:
        app = read_charter(root / surface.parent)
        steps.append(ReadingStep("app", app.surface, surface.parent))
    return tuple(steps)
