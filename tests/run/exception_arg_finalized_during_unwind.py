# P35-B: during exception unwinding, a callee's arguments are freed with the callee frame before entering the caller's
# except (del precedes caught). In CPython 3.13 the exception's traceback still holds the callee frame (and thus its
# arguments), so argument destruction is postponed until after except ends and the exception/traceback is cleared,
# so caught precedes del. PyAdamas currently keeps no exception traceback frames
# (docs/reference/compatibility.md exceptions/traceback limits), hence the deterministic early release;
# ordinary user code cannot reach the argument via the traceback, so no observable value difference is produced.
class D:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        print("del", self.tag)


def g(x: D) -> None:
    raise ValueError("boom")


try:
    g(D("arg"))
except ValueError:
    print("caught")
print("end")

# --- expect ---
# del arg
# caught
# end
