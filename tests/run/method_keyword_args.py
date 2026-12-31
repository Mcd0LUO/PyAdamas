# Method keyword arguments are validated against the callee signature.
class C:
    def f(self, x: int, *, y: int = 2) -> int:
        return x + y

    @staticmethod
    def s(x: int, *, y: int = 3) -> int:
        return x + y

    @classmethod
    def c(cls, x: int, *, y: int = 4) -> int:
        return x + y


c = C()
print(c.f(1, y=5))
print(C.s(1, y=6))
print(C.c(1, y=7))
print(C().f(x=8, y=9))


class D:
    f: object = lambda self, x: x * 2


print(D().f(4))

# --- expect ---
# 6
# 7
# 8
# 17
# 8
