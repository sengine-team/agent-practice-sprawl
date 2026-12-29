"""The ESLint config a scan runs with."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Final

from agent_practice_sprawl.root import TOOL_ROOT

if TYPE_CHECKING:
    from agent_practice_sprawl.smells.entries import Smell
ESLINT_DEFAULT: Final = (
    "npx",
    "--yes",
    "-p",
    "eslint@10.15.0",
    "-p",
    "eslint-plugin-sonarjs@4.2.2",
    "-p",
    "typescript-eslint@8.73.0",
    "eslint",
)
PINS: Final = {
    name: version
    for name, _, version in (
        pin.rpartition("@") for pin in ESLINT_DEFAULT if "@" in pin[1:]
    )
}
"""Package name to exact version, read from ``ESLINT_DEFAULT`` so the pins live once."""
ESLINT = "eslint"
TEMPLATE: Final = TOOL_ROOT / "rules" / "smells" / "eslint.config.template.mjs"
PLACEHOLDER: Final = "__RULES__"
PINS_PLACEHOLDER: Final = "__PINS__"
EXTENSIONS: Final = {
    "typescript": (".ts", ".tsx", ".mts", ".cts"),
    "javascript": (".js", ".jsx", ".mjs", ".cjs"),
}
THRESHOLD_RULES: Final = frozenset({"sonarjs/cognitive-complexity"})
FLAT_RULES: Final = frozenset({"sonarjs/no-commented-code"})
NO_EMPTY: Final = "no-empty"
"""Rules the generated config can enable. None of them needs type information.

A rule the catalogue lists for ESLint that is not here is not run, so its smell
has no ESLint findings. That is how a rule needing type information is skipped.
"""


def rule_config(rule: str, threshold: int | None) -> object | None:
    """Return the config value for ``rule``, or ``None`` when it cannot run."""
    if rule in THRESHOLD_RULES:
        return None if threshold is None else ["error", threshold]
    if rule == NO_EMPTY:
        return ["error", {"allowEmptyCatch": False}]
    if rule in FLAT_RULES:
        return "error"
    return None


def config_text(rules: dict[str, str], cat: dict[str, Smell]) -> str | None:
    """Fill the template with the runnable rules; ``None`` when there are none."""
    chosen: dict[str, object] = {}
    for rule, smell_id in sorted(rules.items()):
        value = rule_config(rule, cat[smell_id].threshold)
        if value is not None:
            chosen[rule] = value
    if not chosen:
        return None
    return _filled(TEMPLATE.read_text(encoding="utf-8"), chosen)


def _filled(template: str, chosen: dict[str, object]) -> str:
    with_rules = template.replace(PLACEHOLDER, json.dumps(chosen))
    return with_rules.replace(PINS_PLACEHOLDER, json.dumps(PINS))


def extensions(cat: dict[str, Smell], rules: dict[str, str]) -> tuple[str, ...]:
    """File suffixes of the languages the enabled ESLint rules cover."""
    names: set[str] = set()
    for smell_id in set(rules.values()):
        for source in cat[smell_id].sources:
            if source.tool == ESLINT:
                names.update(source.languages)
    return tuple(
        suffix for name in sorted(names) for suffix in EXTENSIONS.get(name, ())
    )
