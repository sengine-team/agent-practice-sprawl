"""Print verified and blocked module splits, for ``split-check``."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agent_practice_sprawl.weakening.detection import WeakeningReport
    from agent_practice_sprawl.weakening.split_check import ModuleSplit


def _split_dict(split: ModuleSplit) -> dict[str, object]:
    kids = [{"name": n, "budget_lines": b} for n, b in split.children]
    data: dict[str, object] = {
        "parent": split.parent,
        "children": kids,
        "before_budget": split.before_budget,
        "after_budget": split.after_budget,
        "delta": split.delta,
    }
    if split.reasons:
        data["reasons"] = list(split.reasons)
    return data


def render_split_check(report: WeakeningReport, fmt: str = "text") -> str:
    """Render verified splits and blocked raises/weakenings as text or JSON."""
    if fmt == "json":
        payload = {
            "ok": not report.items,
            "verified_splits": [_split_dict(s) for s in report.verified_splits],
            "blocked_splits": [_split_dict(s) for s in report.blocked_splits],
            "weakenings": [
                {"identity": w.identity, "before": w.before, "after": w.after}
                for w in report.items
            ],
            "digest": report.digest,
        }
        return json.dumps(payload, indent=2, sort_keys=True)

    def _parts(s: ModuleSplit) -> str:
        return " + ".join(f"{n} ({b})" for n, b in s.children)

    lines = [
        f"VERIFIED split {s.parent}: {_parts(s)} = {s.after_budget} <= {s.before_budget} (delta {f'{s.delta:+d}' if s.delta else '0'})"
        for s in report.verified_splits
    ]
    lines += [
        f"BLOCKED split {s.parent}: {_parts(s)} = {s.after_budget} vs {s.before_budget} ({'; '.join(s.reasons)})"
        for s in report.blocked_splits
    ]
    lines.extend(f"BLOCKED {w.identity}: {w.before} -> {w.after}" for w in report.items)
    if report.items:
        lines.append(
            f"{len(report.verified_splits)} verified split(s), {len(report.items)} blocked (digest {report.digest})"
        )
    elif report.verified_splits:
        net = sum(s.delta for s in report.verified_splits)
        delta = f"{net:+d}" if net else "0"
        lines.append(
            f"{len(report.verified_splits)} verified split(s) (net {delta} lines), 0 blocked"
        )
    else:
        lines.append("0 module splits, 0 blocked")
    return "\n".join(lines)
