from typing import Optional

class C:
    def __init__(self) -> None:
        self.v = 8
    def m(self) -> int:
        return self.v

# assert narrowing inside a loop body must not leak past the loop (especially when the body may not run).
# Previously while/for/try bodies had no restore point, so `return x.m()` dereferenced None as a class pointer.

def loop_zero(x: Optional[C], n: int) -> int:
    i = 0
    while i < n:
        assert x is not None
        i = i + 1
    if x is None:
        return 0
    return x.m()

def straight(x: Optional[C]) -> int:
    assert x is not None
    return x.m()

print(loop_zero(None, 0), loop_zero(C(), 2), straight(C()))
# --- expect ---
# 0 8 8
