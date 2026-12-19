import os
import pkg.state as st
from pathlib import Path


def regressions(name: str) -> None:
    open("out/" + name + ".txt", "w")
    open("a.txt", "w"); open("a.txt", "w")
    Path("x").mkdir(0o755, True)
    st.counter = 1
    os.sep = "x"
