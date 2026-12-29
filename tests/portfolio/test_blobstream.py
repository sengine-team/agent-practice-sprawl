"""Tests which write errors mean that a file name is too long."""

from __future__ import annotations

import errno
from pathlib import Path

from agent_practice_sprawl.portfolio.tools.blobstream import _name_too_long


def test_name_too_long_recognizes_windows_errors() -> None:
    class _WinOSError(OSError):
        def __init__(self, code: int, err: int | None = None) -> None:
            super().__init__(err, f"winerror {code}")
            self._code = code

        @property
        def winerror(self) -> int:
            return self._code

    long_path = Path("deep") / ("x" * 300 + ".py")
    assert _name_too_long(Path("a.py"), _WinOSError(206))
    assert _name_too_long(long_path, _WinOSError(3))
    assert not _name_too_long(Path("short.py"), _WinOSError(3))
    assert not _name_too_long(
        long_path, _WinOSError(15, errno.ENOENT), platform="win32"
    )
    assert not _name_too_long(
        long_path, _WinOSError(53, errno.EINVAL), platform="win32"
    )
    crt_enoent = FileNotFoundError(errno.ENOENT, "No such file or directory")
    crt_einval = OSError(errno.EINVAL, "Invalid argument")
    crt_eacces = PermissionError(errno.EACCES, "Permission denied")
    assert _name_too_long(long_path, crt_enoent, platform="win32")
    assert _name_too_long(long_path, crt_einval, platform="win32")
    assert not _name_too_long(long_path, crt_eacces, platform="win32")
    assert not _name_too_long(Path("short.py"), crt_enoent, platform="win32")
    assert not _name_too_long(long_path, crt_enoent, platform="linux")
    assert not _name_too_long(long_path, crt_einval, platform="linux")
