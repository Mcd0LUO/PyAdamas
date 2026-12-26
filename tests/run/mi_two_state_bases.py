# Multiple inheritance of two stateful bases: attribute access / direct call / virtual call / super() paths.
class A:
    x: int
    def get(self) -> int:
        return self.x


class B:
    y: int


class C(B, A):
    def __init__(self) -> None:
        self.y = 2
        self.x = 1


def f(a: A) -> int:
    return a.get()


class D(C):
    def get2(self) -> int:
        return super().get()


cb: C = C()
print(cb.x, cb.get())   # attribute access + direct call (call-site delta)
print(f(cb))            # virtual call (vtable thunk)
print(cb.y)
d: D = D()
print(d.get2())         # super() into non-layout base method (call-site delta + static direct call)
print(d.get())          # inherited implementation, still goes through thunk

# --- expect ---
# 1 1
# 1
# 2
# 1
# 1
