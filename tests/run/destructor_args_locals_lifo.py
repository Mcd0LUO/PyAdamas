# Function args and locals are released in reverse slot order (LIFO) when the frame is destroyed:
# of the two params y is released before x, and locals c/b/a follow. CPython 3.13 releases its frame locals array
# forward in param/local declaration order (observed x,y / a,b,c); destruction order of independent objects
# is not a Python language promise; this case pins PyAdamas's deterministic order to avoid
# accidentally relying on destruction order.
class D:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        print("del", self.tag)


def args_only(x: D, y: D) -> None:
    print("args-body")


def locals_only() -> None:
    a = D("a")
    b = D("b")
    c = D("c")
    print("locals-body")


args_only(D("x"), D("y"))
locals_only()

# --- expect ---
# args-body
# del y
# del x
# locals-body
# del c
# del b
# del a
