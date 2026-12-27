# pyadamas: vect
# General vectorization alias/dependence negative cases (PYADAMAS_VECT): cannot prove safe -> conservative scalar fallback,
# output must still be correct (== CPython). Covers: same-object aliasing, cross-iteration dependence, write-then-read, loop variable read outside.
def alias(a: list[float], out: list[float], n: int) -> None:
    for i in range(n):
        out[i] = a[i] * 2.0

def dep_shift(a: list[float], n: int) -> None:
    for i in range(n):
        a[i] = a[i + 1] + 1.0   # write off0 read off1 on the same array -> cross-iteration dependence -> skip

def wr_then_rd(a: list[float], out: list[float], n: int) -> float:
    s = 0.0
    for i in range(n):
        out[i] = a[i] * 3.0
        s += out[i]             # out write-then-read -> skip
    return s

def liveout(a: list[float], n: int) -> None:
    for i in range(n):
        a[i] = a[i] + 1.0
    print("last", i)            # loop variable copy slot read outside -> skip

def mk(n: int) -> list[float]:
    a = []
    for i in range(n):
        a.append(float(i))
    return a

# Alias: out and a are the same object (guard comparison fails -> scalar)
a = mk(6)
alias(a, a, 6)
print("alias", a)
# Dependence: shift left
b = mk(6)
dep_shift(b, 5)
print("dep", b)
# Write then read
c = mk(6)
o = mk(6)
print("wr", wr_then_rd(c, o, 6), o)
# Loop variable read outside
d = mk(4)
liveout(d, 4)
print("liveout", d)

# --- expect ---
# alias [0.0, 2.0, 4.0, 6.0, 8.0, 10.0]
# dep [2.0, 3.0, 4.0, 5.0, 6.0, 5.0]
# wr 45.0 [0.0, 3.0, 6.0, 9.0, 12.0, 15.0]
# last 3
# liveout [1.0, 2.0, 3.0, 4.0]
