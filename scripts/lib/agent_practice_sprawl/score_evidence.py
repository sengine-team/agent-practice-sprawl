"""Keep local weekly measurements outside the project and its tracked baseline."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import date
from pathlib import Path
from statistics import mean, pvariance

from agent_practice_sprawl.jsonshape import is_list, is_object


def _project(root: Path) -> Path:
    """The main checkout of ``root``, so every linked worktree shares its evidence."""
    root = root.resolve()
    try:
        link = (root / ".git").read_text(encoding="utf-8")
        gitdir = root / link.removeprefix("gitdir:").strip()
        shared = (gitdir / "commondir").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return root
    common = (gitdir / shared).resolve()
    return common.parent if common.name == ".git" else common


def _file(root: Path) -> Path:
    state = Path(os.environ.get("XDG_STATE_HOME", ""))
    if not state.is_absolute():
        state = Path.home() / ".local/state"
    key = hashlib.sha256(os.fsencode(_project(root))).hexdigest()
    return (
        state
        / "agent-practice-sprawl"
        / "scorecard"
        / key
        / date.today().strftime("%G-W%V.jsonl")
    )


def _append(root: Path, row: dict[str, object]) -> None:
    path = _file(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            _ = stream.write(json.dumps(row) + "\n")
    except OSError:
        # Optional diagnostics cannot change the test or performance verdict.
        return


def record_selection(root: Path, selected: bool) -> None:
    _append(root, {"selected": selected})


def record_wall(root: Path, samples: list[float]) -> None:
    if samples:
        _append(root, {"gate_ms": samples})


def weekly(root: Path) -> dict[str, object]:
    """Report successful wall samples and test choices, keeping missing values unknown."""
    try:
        lines = _file(root).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return {}
    times: list[float] = []
    choices: list[bool] = []
    for line in lines:
        try:
            row: object = json.loads(line)
        except ValueError:
            continue
        if not is_object(row):
            continue
        if isinstance(selected := row.get("selected"), bool):
            choices.append(selected)
        samples = row.get("gate_ms")
        if is_list(samples):
            times.extend(
                v
                for v in samples
                if isinstance(v, (int, float))
                and not isinstance(v, bool)
                and 0 <= v < 1e10
            )
    return {
        "gate_samples": len(times),
        "gate_mean_ms": round(mean(times), 2) if times else None,
        "gate_variance_ms2": round(pvariance(times), 2) if len(times) > 1 else None,
        "test_runs": len(choices),
        "selected_runs_pct": round(100 * sum(choices) / len(choices), 1)
        if choices
        else None,
    }
