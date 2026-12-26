# 453: when a capturing nested function (heap closure) is called indirectly, float return values must follow
# the unified convention and be read from %rax. Previously the heap closure's +0 held the function body (real SysV ABI, floats in
# %xmm0), but indirect calls read %rax per the unified convention -- so the loop accumulator kept only the last item,
# and printing the return value directly gave 5e-323 (an integer interpreted as a float bit pattern).
# Note: non-capturing f uses a static closure (+0 is already a shim), g captures f and uses a heap closure --
# both paths must be covered; missing one makes this bug disappear.


def outer() -> None:
    def f(i: int, j: int) -> float:
        return 1.0 / (i + j + 1)

    def g(n: int) -> float:
        total = 0.0
        for j in range(n):
            total += f(0, j)
        return total

    # 1) loop accumulates item by item (only last item kept -> 0.25)
    print(format(g(4), ".12f"))
    # 2) return value must not be a bit-pattern garbage
    print(g(1) == 1.0)
    # 3) heap closure returns float, then used as a value
    def scaled(x: float) -> float:
        return x * 2.0

    print(scaled(g(2)))


outer()
# --- expect ---
# 2.083333333333
# True
# 3.0
