"""Per-language base standards for read-only sprawl audits."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Final

DEFAULT_MAX_MODULE_DECISIONS: Final = 350
DEFAULT_MAX_MODULE_LINES: Final = 2500
DEFAULT_MAX_FILES_PER_DIR: Final = 25


@dataclass(frozen=True)
class LanguageStandard:
    """Base quality limits for one source language."""

    language: str
    max_func_ccn: int
    max_func_nloc: int
    max_func_params: int
    max_module_decisions: int = DEFAULT_MAX_MODULE_DECISIONS
    max_module_lines: int = DEFAULT_MAX_MODULE_LINES
    max_files_per_dir: int = DEFAULT_MAX_FILES_PER_DIR


LANGUAGE_STANDARDS: Final[dict[str, LanguageStandard]] = {
    "python": LanguageStandard(
        language="python",
        max_func_ccn=12,
        max_func_nloc=60,
        max_func_params=6,
    ),
    "typescript": LanguageStandard(
        language="typescript",
        max_func_ccn=15,
        max_func_nloc=80,
        max_func_params=6,
    ),
    "javascript": LanguageStandard(
        language="javascript",
        max_func_ccn=15,
        max_func_nloc=80,
        max_func_params=6,
    ),
    "rust": LanguageStandard(
        language="rust",
        max_func_ccn=15,
        max_func_nloc=80,
        max_func_params=6,
    ),
    "cpp": LanguageStandard(
        language="cpp",
        max_func_ccn=15,
        max_func_nloc=80,
        max_func_params=6,
    ),
    "shell": LanguageStandard(
        language="shell",
        max_func_ccn=10,
        max_func_nloc=60,
        max_func_params=6,
    ),
    "qml": LanguageStandard(
        language="qml",
        max_func_ccn=12,
        max_func_nloc=80,
        max_func_params=6,
    ),
    "css": LanguageStandard(
        language="css",
        max_func_ccn=0,
        max_func_nloc=0,
        max_func_params=0,
        max_module_decisions=0,
    ),
}

_SUFFIX_TO_LANGUAGE: Final[dict[str, str]] = {
    ".py": "python",
    ".pyi": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".rs": "rust",
    ".c": "cpp",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cxx": "cpp",
    ".h": "cpp",
    ".hh": "cpp",
    ".hpp": "cpp",
    ".hxx": "cpp",
    ".inl": "cpp",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
    ".ksh": "shell",
    ".fish": "shell",
    ".bats": "shell",
    ".qml": "qml",
    ".css": "css",
    ".scss": "css",
    ".less": "css",
}


def language_for_path(path: str) -> str | None:
    """Return the canonical language name for ``path``, or ``None``."""
    return _SUFFIX_TO_LANGUAGE.get(PurePosixPath(path).suffix.lower())
