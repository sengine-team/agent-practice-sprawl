"""The generated and vendored globs ``init`` proposes, plus status rendering."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final, NamedTuple

from agent_practice_sprawl.baseline import BASELINE_PATH
from agent_practice_sprawl.files import matches
from agent_practice_sprawl.names import CONFIG

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agent_practice_sprawl.baseline import Baseline
    from agent_practice_sprawl.config import Config
    from agent_practice_sprawl.target import Target

ANYWHERE: Final = ("**/generated/**", "**/*_pb2.py", "**/*_pb2_grpc.py")
ROOTED: Final = ("dist/**", "build/**", "docs/**/templates/**")
MOCKUPS: Final = ("design_handoff", "mockup", "mock-ups", "mocks")
GENERATED: Final = (*ANYWHERE, *ROOTED, *(f"docs/**/*{n}*/**" for n in MOCKUPS))
VENDOR: Final = ("node_modules/**", "vendor/**", "third_party/**")


def _found(candidates: Sequence[str], files: Sequence[str]) -> tuple[str, ...]:
    return tuple(g for g in candidates if any(matches(f, (g,)) for f in files))


class Excluded(NamedTuple):
    generated: tuple[str, ...]
    vendor: tuple[str, ...]


def propose_excluded(files: Sequence[str]) -> Excluded:
    """Return the generated and vendor globs that match at least one file."""
    return Excluded(_found(GENERATED, files), _found(VENDOR, files))


def render_status(target: Target, cfg: Config, baseline: Baseline, fmt: str) -> str:
    """Render target resolution, config mode and baseline summary as text or JSON."""
    cfg_path = target.state_root / CONFIG
    base_path = target.state_root / BASELINE_PATH
    entries = sum(len(rows) for rows in baseline.sections.values())
    if fmt == "json":
        payload = {
            "app_root": str(target.app_root),
            "baseline": str(base_path),
            "baseline_entries": entries,
            "baseline_exists": base_path.is_file(),
            "config": str(cfg_path),
            "exceptions": len(cfg.exceptions),
            "mode": cfg.mode,
            "modules": len(cfg.modules),
            "resolution": target.source,
            "sidecar": None if target.sidecar is None else str(target.sidecar),
            "state_root": str(target.state_root),
        }
        return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False)
    lines = [
        f"app_root: {target.app_root}",
        f"state_root: {target.state_root}",
        f"sidecar: {target.sidecar or 'none'} ({target.source})",
        f"config: {cfg_path} (mode={cfg.mode}, modules={len(cfg.modules)}, exceptions={len(cfg.exceptions)})",
        f"baseline: {base_path} ({'present' if base_path.is_file() else 'missing'}, {entries} entries)",
    ]
    return "\n".join(lines)
