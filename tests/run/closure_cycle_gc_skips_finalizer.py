# P35-B: reference cycles of closures/instances are collected by the generational GC. Current contract (docs/reference/language.md
# __del__ section, docs/reference/compatibility.md memory reclamation row): GC cycle collection does not call __del__,
# but weak references are invalidated once the object is confirmed dead. CPython 3.13 follows PEP 442 and runs
# __del__ on cycle members first (so this case differs from CPython output; a declared difference).
# Use enough allocation pressure to trigger major GC; pressure objects have no __del__, only the target cycle does.
import weakref


class Box:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        print("box-finalizer")


class Node:
    def __init__(self) -> None:
        self.nxt = None


def make_cycle():
    box = Box("cyclic")

    def a():
        b()
        return box

    def b():
        a()

    return a, b, box


a, b, box = make_cycle()
ref = weakref.ref(box)
a = None
b = None
box = None

i = 0
while i < 400000:
    x = Node()
    y = Node()
    x.nxt = y
    y.nxt = x
    i += 1

print("weak-dead", ref() is None)
print("done")

# --- expect ---
# weak-dead True
# done
