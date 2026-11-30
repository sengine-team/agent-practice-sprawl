"""Fill ``__PLUGIN_ROOT__`` into the Grok gate template and write the hook file.

A string reached under a ``command`` key is substituted with a shell-quoted
path, because that string is later executed by a shell. Every other string
gets the raw path. The template must not add its own quotes around the marker.
"""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path
from typing import TYPE_CHECKING, TypeGuard

if TYPE_CHECKING:
    from collections.abc import Sequence


def _is_list(value: object) -> TypeGuard[list[object]]:
    return isinstance(value, list)


def _is_object(value: object) -> TypeGuard[dict[str, object]]:
    return isinstance(value, dict)


def replace_root(
    value: object, plugin_root: str, *, inside_command: bool = False
) -> object:
    """Replace the marker, quoting ``plugin_root`` only under a command key."""
    if isinstance(value, str):
        replacement = shlex.quote(plugin_root) if inside_command else plugin_root
        return value.replace("__PLUGIN_ROOT__", replacement)
    if _is_list(value):
        return [
            replace_root(item, plugin_root, inside_command=inside_command)
            for item in value
        ]
    if _is_object(value):
        return {
            key: replace_root(
                item,
                plugin_root,
                inside_command=inside_command or key == "command",
            )
            for key, item in value.items()
        }
    return value


def main(argv: Sequence[str] | None = None) -> int:
    """Write one rendered gate file. Args: root, template, target."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 3:
        print("usage: install_gate.py ROOT TEMPLATE TARGET", file=sys.stderr)
        return 2
    plugin_root, template_path, target_path = args
    template = Path(template_path)
    try:
        text = template.read_text(encoding="utf-8")
    except FileNotFoundError:
        print(f"missing {template}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"cannot read {template}: {error}", file=sys.stderr)
        return 1
    try:
        payload: object = json.loads(text)
    except json.JSONDecodeError as error:
        print(f"invalid JSON in {template}: {error}", file=sys.stderr)
        return 1
    target = Path(target_path)
    rendered = replace_root(payload, plugin_root)
    try:
        target.write_text(json.dumps(rendered, indent=2) + "\n", encoding="utf-8")
    except OSError as error:
        print(f"cannot write {target}: {error}", file=sys.stderr)
        return 1
    print(f"installed {target}")
    print(
        "New Grok session or /hooks reload required. Global hooks need no folder trust."
    )
    print("Note: the Stop hook does nothing in a repo without the untracked marker")
    print(".claude/agent-practice-sprawl-gate.local.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
