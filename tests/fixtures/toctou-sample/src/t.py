import os
import shutil
import tempfile
from pathlib import Path


def create(path):
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write("x")


def create_fixed(path):
    with open(path, "x") as f:
        f.write("x")


def make_dir(out):
    if not Path(out).is_dir():
        os.makedirs(out)


def make_dir_fixed(out):
    os.makedirs(out, exist_ok=True)


def delete(path):
    if os.path.exists(path):
        os.remove(path)


def delete_fixed(path):
    Path(path).unlink(missing_ok=True)


def access(path):
    if os.access(path, os.W_OK):
        Path(path).write_text("x")


def replace(path):
    if os.path.isfile(path):
        Path(path).write_text("new")


def create_after_return(path):
    if os.path.exists(path):
        return
    Path(path).write_text("x")


def message_only(path):
    if not os.path.exists(path):
        print("missing", path)


def fresh_temp():
    work = tempfile.mkdtemp()
    target = os.path.join(work, "a")
    if not os.path.exists(work):
        os.makedirs(work)
    return target
