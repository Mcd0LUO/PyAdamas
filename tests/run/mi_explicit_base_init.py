# BUG-1: explicit calls to two base __init__ under multiple inheritance must shift field block offsets.
# Before the fix: C's layout was [A prefix][B block][C's own fields], but B.__init__(self)
# wrote self.b using B's own layout (offset 0), overwriting A's a -- output was 2 0 3.
class A:
    a: int
    def __init__(self) -> None:
        self.a = 1
    def ga(self) -> int:
        return self.a * 10

class B:
    b: int
    def __init__(self) -> None:
        self.b = 2
    def gb(self) -> int:
        return self.b * 10

class C(A, B):
    c: int
    def __init__(self) -> None:
        A.__init__(self)
        B.__init__(self)
        self.c = 3

x = C()
print(x.a, x.b, x.c)
print(x.ga(), x.gb())

# The subclass layout prefix is unchanged; the same offsets keep holding
class D(C):
    d: int
    def __init__(self) -> None:
        C.__init__(self)
        self.d = 4

y = D()
print(y.a, y.b, y.c, y.d)
print(y.ga(), y.gb())

# Explicit calls inside a free function must shift the same way
def rebuild(o: C) -> None:
    A.__init__(o)
    B.__init__(o)

z = C()
rebuild(z)
print(z.a, z.b, z.c)

# Single inheritance is unaffected
class S(B):
    s: int
    def __init__(self) -> None:
        B.__init__(self)
        self.s = 7

u = S()
print(u.b, u.s)

# --- expect ---
# 1 2 3
# 10 20
# 1 2 3 4
# 10 20
# 1 2 3
# 2 7
