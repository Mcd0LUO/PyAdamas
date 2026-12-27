# pyadamas: lang-gaps
# contextlib common API comparison (same-shape CPython 3.14 script, byte-for-byte 0 diff)
# suppress needs PYADAMAS_LANG_GAPS=1 (exception classes as values), enabled by the file-header directive.
import contextlib

# suppress
with contextlib.suppress(ValueError):
    raise ValueError("expected")
print("suppress", 1)

# nullcontext
with contextlib.nullcontext(42) as v:
    print("null", v)

# closing (file)
p = "/tmp/sb6_closing.txt"
f = open(p, "w")
with contextlib.closing(f):
    f.write("x")
print("closed", f.closed)

# contextmanager
@contextlib.contextmanager
def cm() -> object:
    print("enter")
    yield 7
    print("exit")

with cm() as v:
    print("cm", v)

# --- expect ---
# suppress 1
# null 42
# closed True
# enter
# cm 7
# exit
