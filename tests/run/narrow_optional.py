# `T | None` narrowing: branch / early return / truthiness / assert / short-circuit / multi-union / assignment merge.
# Expect block comes from an actual CPython 3.14.4 run (this file is static-check only; runtime output is unrelated to narrowing).

def one(x: int | None) -> int:
    if x is not None:
        return x + 1
    return 0

def two(x: int | None) -> int:
    if x is None:
        return 0
    return x + 1

def three(x: str | None) -> int:
    if x is None:
        return -1
    else:
        return len(x)

def four(xs: list[int] | None) -> int:
    if xs:
        return xs[0] + len(xs)
    return 0

def five(x: int | None) -> int:
    assert x is not None
    return x * 2

class Box:
    v: int
    def __init__(self, v: int) -> None:
        self.v = v

def six(b: Box | None) -> int:
    if b is not None and b.v > 0:
        return b.v
    return 0

def eight(x: int | None) -> int:
    if x is None:
        x = 0
    return x + 1

def nine(x: int | None) -> int:
    if x is None:
        return 0
    y: int = x
    x = None
    return y + 1

print(one(1), one(None), two(2), two(None))
print(three("abc"), three(None))
print(four([1, 2]), four(None))
print(five(3), six(Box(4)), six(None))
print(eight(None), nine(9), nine(None))

# --- expect ---
# 2 0 3 0
# 3 -1
# 3 0
# 6 4 0
# 1 10 0
