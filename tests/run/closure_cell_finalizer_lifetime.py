# Closure cells are shared by reference. When two closures f/g hold the same Box, clearing only f
# does not destroy it (g still holds it via the cell); after g is cleared too the cell releases and Box is destroyed exactly once.
# Reassigning a captured variable releases the old value at assignment time (del old before later prints).
class Box:
    def __init__(self, tag: str) -> None:
        self.tag = tag

    def __del__(self) -> None:
        print("box-del", self.tag)


def make() -> tuple:
    x = Box("shared")

    def f():
        return x

    def g():
        return x

    return f, g


f, g = make()
print("made")
f = None
print("after-f")
g = None
print("after-g")


def outer() -> None:
    x = Box("old")

    def get():
        return x

    print("before")
    x = Box("new")
    print("after-assign")


outer()
print("outer-returned")

# --- expect ---
# made
# after-f
# box-del shared
# after-g
# before
# box-del old
# after-assign
# box-del new
# outer-returned
