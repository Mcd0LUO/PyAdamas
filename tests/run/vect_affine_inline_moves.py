# pyadamas: vect
# General loop vectorization regression (PYADAMAS_VECT): affine indices + cross-block mov chains after inlining.
# This shape triggers 'array base resolved through cross-block mov to the source vreg's home' -- the source's live range
# ended outside the loop (stack slot reused after the inlined RC move-from cleared it), so reading the source slot sees another value
# in the vector prologue (observed segfault). The base must use the mov's own home.
def fmix(a: list[float], out: list[float], n: int) -> None:
    for j in range(n):
        out[j] = a[2 * j] + 0.5
def mix(a: list[int], out: list[int], n: int) -> None:
    for j in range(n):
        out[j] = a[j] + a[2 * j]
def two_inv(a: list[int], out: list[int], n: int, p: int, q: int) -> None:
    for j in range(n):
        out[j] = a[p + j] + a[q + 2 * j]
def red_mix(a: list[float], n: int) -> float:
    s = 0.0
    for j in range(n):
        s += a[j] * 0.5 + a[3 * j]
    return s
def mk(n: int) -> list[int]:
    a: list[int] = []
    for i in range(n):
        a.append((i * 5 + 1) % 13)
    return a
def mkf(n: int) -> list[float]:
    a: list[float] = []
    for i in range(n):
        a.append(float(i) * 0.25)
    return a
def zero(n: int) -> list[int]:
    a: list[int] = []
    for i in range(n):
        a.append(0)
    return a
def zerof(n: int) -> list[float]:
    a: list[float] = []
    for i in range(n):
        a.append(0.0)
    return a
n = 4
f = mkf(2 * n + 4)
o = zerof(n)
fmix(f, o, n)
print("fmix", n, o)
a = mk(2 * n + 4)
oi = zero(n)
mix(a, oi, n)
print("mix", n, oi)
o2 = zero(n)
two_inv(a, o2, n, 3, 1)
print("two", n, o2)
print("redmix", n, red_mix(mkf(3 * n + 4), n))

# --- expect ---
# fmix 4 [0.5, 1.0, 1.5, 2.0]
# mix 4 [2, 17, 19, 8]
# two 4 [9, 11, 0, 15]
# redmix 4 5.25
