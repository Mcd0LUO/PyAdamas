# Regression: inline slot remapping + O2 physical register reuse.
# Original counterexample (build/solo/arch/scalar_repro33.py) and variants.

def scalar(x: int) -> int:
    y: int = 2
    a: int = x + y
    return a + y


def loop(n: int) -> int:
    t: int = 0
    i: int = 0
    while i < n:
        x: int = (i * 37 + 11) % 1009
        t = (t + scalar(x)) % 1000003
        i = i + 1
    return t


def scalar_variant(x: int) -> int:
    y: int = 3
    a: int = x * y
    b: int = a + y
    return b - y


def loop_variant(n: int) -> int:
    t: int = 1
    i: int = 0
    while i < n:
        x: int = (i * 53 + 7) % 997
        t = (t + scalar_variant(x)) % 999983
        i = i + 1
    return t


def branch_step(flag: int, x: int) -> int:
    a: int = 1
    a = 2
    if 2 < 3:
        b: int = x + a
    else:
        b = x - a
    if flag > 0:
        c: int = b * 2
    else:
        c = b + 3
    d: int = c + c
    e: int = d + 1
    f: int = e + e
    return b + f


def branch_loop(n: int) -> int:
    total: int = 0
    i: int = 0
    while i < n:
        x: int = (i * 19 + 5) % 101
        flag: int = i % 2
        total = (total + branch_step(flag, x)) % 1000003
        i = i + 1
    return total


print(loop(100))
print(loop_variant(100))
print(branch_loop(100))

# --- expect ---
# 47426
# 143095
# 36619
