# pyadamas: vect
# 457: vectorization of hand-written while loops.
# `while i < n: ...; i += 1` lowers to cond/body blocks with the increment at the end of the body, unlike the for shape,
# so it was previously skipped entirely. Now both paths are equivalent: while and for vectorize identically.
# Coverage: reduction, map (in-place write), n=0/1/2/3/5 boundaries, negative values, non-vectorizable fallback
# (function call in the loop body -> conservative scalar, output must still be correct).


def reduce_while(n: int) -> float:
    a: list[float] = []
    i = 0
    while i < n:
        a.append(float(i) * 0.5 - 1.0)
        i = i + 1
    i = 0
    s = 0.0
    while i < n:
        s += a[i] * a[i] + 0.25
        i = i + 1
    return s


def map_while(n: int) -> None:
    a: list[float] = []
    out: list[float] = []
    i = 0
    while i < n:
        a.append(float(i))
        out.append(0.0)
        i = i + 1
    i = 0
    while i < n:
        out[i] = a[i] * 2.0 + 1.0
        i = i + 1
    print(format(out[0], ".1f"), format(out[n - 1], ".1f"))


def with_call(n: int) -> float:
    # function call in the loop body -> vectorization must conservatively skip to scalar
    def f(x: float) -> float:
        return x + 1.0

    a: list[float] = [2.0] * n
    i = 0
    s = 0.0
    while i < n:
        s += f(a[i])
        i = i + 1
    return s


for n in [0, 1, 2, 3, 5, 64]:
    print(n, format(reduce_while(n), ".4f"))
    if n > 0:
        map_while(n)
    print("call", format(with_call(n), ".1f"))

# Bit-for-bit alignment with the equivalent for form
def reduce_for(n: int) -> float:
    a: list[float] = []
    i = 0
    while i < n:
        a.append(float(i) * 0.5 - 1.0)
        i = i + 1
    s = 0.0
    for i in range(n):
        s += a[i] * a[i] + 0.25
    return s


for n in [0, 1, 7, 128, 1000]:
    print("eq", n, reduce_while(n) == reduce_for(n))
# --- expect ---
# 0 0.0000
# call 0.0
# 1 1.2500
# 1.0 1.0
# call 3.0
# 2 1.7500
# 1.0 3.0
# call 6.0
# 3 2.0000
# 1.0 5.0
# call 9.0
# 5 3.7500
# 1.0 9.0
# call 15.0
# 64 19400.0000
# 1.0 127.0
# call 192.0
# eq 0 True
# eq 1 True
# eq 7 True
# eq 128 True
# eq 1000 True
