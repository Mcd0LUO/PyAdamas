# Local heap value reclamation on exception paths (regression: inlined body slots were never freed after raise)
# Root cause: IR inlining moves callee local slots into the caller frame, but the caller's release_slots was
# generated at lowering time (before inlining) from the slot table at that time and cannot see slots added later; when the exception is caught in this frame
# frame unwinding is not triggered either (the current frame's slots are freed when the function exits). So the last value
# in an inlined body slot is never decremented. str/bytes are index leaves (not in the GC heap chain, not reached by
# exit sweep), so LSan reports Direct leak; containers are covered by exit sweep, so only leaves show up.
# Fix: release_inlined_slots_at_returns in src/opt/inline.cpp.
# Run with ASan:
#   build/pyadamas build --asan -O2 -o q x.py
#   ASAN_OPTIONS=detect_leaks=1 ./q      # exit code 0 and no leak report

def raises_with_local(n: int) -> int:
    s: str = "x" + str(n)
    if n >= 0:
        raise ValueError("boom" + s)
    return len(s)

def catches_in_same_frame() -> int:
    total = 0
    for i in range(4):
        try:
            raises_with_local(i)
        except ValueError:
            total += 1
    return total

print(catches_in_same_frame())

def local_then_return(n: int) -> str:
    s: str = "a" + str(n)
    return s

print(local_then_return(7))

# Exception objects/message strings/temporary stack must stay symmetric: values usable after throw, cause chain intact
def chain() -> int:
    try:
        raises_with_local(1)
    except ValueError as e:
        raise KeyError("wrapped:" + str(e)) from e
    return 0

try:
    chain()
except KeyError as e:
    print("caught", str(e))

# Container local (non-leaf) same path: exit sweep covers it, but semantics are pinned here too
def dict_local() -> int:
    d = {"k": 1}
    try:
        raise ValueError("d")
    except ValueError:
        return d["k"]
    finally:
        d["k"] = 0

print(dict_local())

# -- Second hardening: same path for non-str leaves (class instance / list+dict / bytes) --
# These objects have kinds OBJ/LIST/DICT and **are in the GC heap chain**: at the entry function exit,
# pa_gc_shutdown frees them regardless of rc, so "extra release" must happen before the shutdown
# sequence (otherwise dec hits already-swept objects: ASan heap-use-after-free / -O2 segfault).
class Node:
    def __init__(self, n: int):
        self.s = "v" + str(n)
        self.n = n

def raises_with_instance() -> int:
    nd = Node(7)
    raise ValueError("inst" + str(nd.n))

def raises_with_containers() -> int:
    xs = [1, 2, 3]
    d = {"k": 1}
    b: bytes = b"x" + b"y"
    raise ValueError("containers" + str(len(xs) + len(d) + len(b)))

def raises_in_generator() -> int:
    s: str = "a" + "b"
    yield 1
    raise ValueError("gen" + s)

def catch_all() -> int:
    n = 0
    try:
        raises_with_instance()
    except ValueError:
        n += 1
    try:
        raises_with_containers()
    except ValueError:
        n += 1
    it = raises_in_generator()
    next(it)
    try:
        next(it)
    except ValueError:
        n += 1
    return n

print(catch_all())

# --- expect ---
# 4
# a7
# caught wrapped:boomx1
# 1
# 3
