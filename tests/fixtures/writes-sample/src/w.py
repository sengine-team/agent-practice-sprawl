import os
import shutil
import sqlite3
from pathlib import Path
from typing import Final

import pkg.state
from pkg import config as cfg

BASELINE: Final = ".sprawl/baseline.json"
OUT = Path("out") / "report.txt"


def writes(db: sqlite3.Connection, name: str) -> None:
    open("log.txt", "w")
    open(name, mode="a")
    open("read.txt")
    Path("data/x.json").write_text("{}")
    Path(BASELINE).write_text("{}")
    OUT.unlink()
    Path("a").rename("b")
    "abc".replace("a", "b")
    os.makedirs("build/cache")
    os.replace("tmp.json", "final.json")
    shutil.rmtree("dist")
    shutil.copy("a", "copied")
    os.environ["SPRAWL_HOME"] = "/x"
    os.environ.pop("SPRAWL_X", None)
    os.environ.update({})
    os.putenv(name, "1")
    db.execute("INSERT INTO findings VALUES (?)", (1,))
    db.execute("SELECT * FROM findings")
    db.executescript("""
        create table if not exists runs (id int)
    """)
    pkg.state.counter = 1
    cfg.value += 2
    del cfg.other
    name.attr = 3
