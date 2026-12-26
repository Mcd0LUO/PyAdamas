# Passing the last reference to B inside A's __del__ (B also has __del__).
# The current implementation uses a global "running __del__" reentrancy gate (runtime/rt_del.c's
# pa_in_user_del; rt_core.c's zero-refcount slow path checks it too), so B's user destructor is skipped,
# but B's fields/buffers are still reclaimed by the normal release path, with no leaked memory or double destruction.
# CPython 3.13 calls B.__del__ normally during A's destructor cascade; this is a declared difference
# (docs/reference/language.md "__del__", docs/reference/compatibility.md memory reclamation row).
class Inner:
    def __del__(self) -> None:
        print("inner-del")


class Outer:
    def __init__(self) -> None:
        self.inner = Inner()

    def __del__(self) -> None:
        print("outer-del")
        self.inner = None


o = Outer()
print("body")
o = None
print("end")

# --- expect ---
# body
# outer-del
# end
