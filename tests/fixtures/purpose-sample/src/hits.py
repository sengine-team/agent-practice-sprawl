"""One function per purpose; every function here is a hand-written helper."""

import json
import os
import sys
import tempfile
import time
import hashlib
from datetime import date
from pathlib import Path


def write_atomic(path, text):
    with open(path + ".tmp", "w") as handle:
        handle.write(text)
    os.replace(path + ".tmp", path)


def write_atomic_path(path: Path, text):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.replace(path)


def write_atomic_mkstemp(path, data):
    fd, tmp = tempfile.mkstemp()
    os.write(fd, data)
    os.close(fd)
    os.rename(tmp, path)


def read_config(path):
    with open(path) as handle:
        return json.load(handle)


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(8192):
            h.update(chunk)
    return h.hexdigest()


def retry(call):
    delay = 1.0
    for _ in range(5):
        try:
            return call()
        except OSError:
            time.sleep(delay)
            delay *= 2
    return None


def parse_args():
    verbose = False
    for arg in sys.argv[1:]:
        if arg == "--verbose":
            verbose = True
    return verbose


def inside(base: Path, target: str) -> bool:
    return str((base / target).resolve()).startswith(str(base.resolve()))


def to_hex(data: bytes) -> str:
    return "".join("%02x" % b for b in data)


def read_ini(path):
    values = {}
    for line in open(path):
        if line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def parse_day(text):
    year, month, day = text.split("-")
    return date(int(year), int(month), int(day))


def inside_realpath(base: str, target: str) -> bool:
    real = os.path.realpath(target)
    return real.startswith(base)


def safe_name(name: str) -> bool:
    return ".." not in name and ".." in name.strip()
