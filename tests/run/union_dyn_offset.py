# 0.875 (M3): two members both have m with different field layouts -- dynamic dispatch picks the implementation by actual type,
# never reads statically using the first member's layout (old code rejected both; now it dispatches correctly at runtime).
class C:
    def __init__(self) -> None:
        self.v = 5

    def m(self) -> int:
        return self.v


class D:
    def __init__(self) -> None:
        self.pad = 1
        self.w = 7

    def m(self) -> int:
        return self.w


def f(x: C | D) -> int:
    return x.m()


print(f(C()))
print(f(D()))

# --- expect ---
# 5
# 7
