# Unannotated params of nested def must also be back-filled from call sites.
# Previously only module-level functions and methods registered in recheck table, defs inside functions
# got no arg types, params stayed unknown -- method call failed in lowering with "method 'x' is not supported".


class Box:
    def __init__(self, v: int) -> None:
        self.v: int = v

    def get(self) -> int:
        return self.v


def outer() -> None:
    # (1) param gets str, so .upper() can be called
    def shout(s) -> str:
        return s.upper()

    # (2) param gets class instance, so field read/method call works
    def unwrap(b) -> int:
        return b.get() + b.v

    # (3) param is container, so indexing/len works
    def head(xs) -> int:
        return xs[0] + len(xs)

    # (4) three levels of nesting, types back-filled all the way
    def level1(n) -> int:
        def level2(m) -> int:
            return m * 2

        return level2(n)

    word: str = "abc"
    print(shout(word))
    print(unwrap(Box(7)))
    nums: list[int] = [10, 20]
    print(head(nums))
    print(level1(21))


outer()
# --- expect ---
# ABC
# 14
# 12
# 42
