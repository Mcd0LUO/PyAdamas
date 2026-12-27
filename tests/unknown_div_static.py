# (PYADAMAS_UNKNOWN_DIV): when one side of `/` is unknown it must not always be typed float.
#
# Single-file `check` does not resolve imports: in the first two lines below pathlib.Path is unknown,
# `ROOT / "x"` was typed float by the old rule, and downstream `.read_text()` / `.parent` all reported
# "'float' object has no method ..." (the largest single false-positive cluster across tools/*.py).
# When the other side is non-numeric (str/bytes/container/Path/class instance) `/` is either a runtime TypeError
# or a custom __truediv__ (Path / str -> Path), so statically it stays unknown for the dynamic lane;
# when the other side is numeric it is still float (Python int/int is float too).
# This case is static check only, not run.
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEXT = (ROOT / "src" / "runtime" / "rt_core.c").read_text(encoding="utf-8")
PARENT = (ROOT / "src").parent


def load(path):
    return (path / "a" / "b").read_text()


def ratio(x, y):
    return x / y
