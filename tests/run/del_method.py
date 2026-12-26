# __del__: called once before dtor when RC hits zero; not called on GC cycle collection (difference from CPython).
#
# Semantics change (option C): **raising in __del__ = immediate abort** (matching C++
# std::terminate). The old "print one line and swallow" approach had a UAF: destruction could trigger during
# exception unwinding, and the C setjmp fallback touched the exception object being _Unwind.
#
# This case covers only **normal destruction** (no exception). For raising cases see
# tests/fail/del_raises_aborts.py (asserts exit code 134 and no silent wrong values).


class Plain:
    def __init__(self, x: int) -> None:
        self.x = x

    def __del__(self) -> None:
        print("plain del", self.x)


class Node:
    def __init__(self) -> None:
        self.peer: Node | None = None

    def __del__(self) -> None:
        print("node del")


a: Plain = Plain(1)
print("before")

# Cycle: GC collection does not call __del__ (documented difference), so there is no node del here.
n1: Node = Node()
n2: Node = Node()
n1.peer = n2
n2.peer = n1
print("cycle ok")

# --- expect ---
# before
# cycle ok
# plain del 1
